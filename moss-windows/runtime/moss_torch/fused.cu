// Inference only. Explicit rounding keeps each intermediate in BF16 as in eager PyTorch.
using BF = unsigned short;
__device__ __forceinline__ float f(BF v) { return __uint_as_float(unsigned(v) << 16); }
__device__ __forceinline__ BF bf(float v) {
    BF out;
    asm("cvt.rn.bf16.f32 %0, %1;" : "=h"(out) : "f"(v));
    return out;
}
__device__ __forceinline__ float r(float v) { return f(bf(v)); }

extern "C" __global__ void gated(const BF* hg, BF* y, int n) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    const int j = i + (i & ~8191);
    float a = f(hg[j]), b = f(hg[j + 8192]);
    float gate = r(4.f * r(tanhf(r(b * 0.25f))));
    float act = r(25.f * r(tanhf(r(a / 25.f))));
    float sig = r(1.f / (1.f + expf(-b)));
    y[i] = bf(r(gate * sig) * act);
}

extern "C" __global__ void rotate_pair(const BF* q, const BF* k, const BF* rope,
                                       BF* oq, BF* ok, int heads, int count) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= count) return;
    const int j = (i & 63) + (i >> 6) * 128;
    const int t = (i & 63) + (i / (heads*64)) * 128;
    const float s = f(rope[t]), c = f(rope[t+64]);
    const float q0 = f(q[j]), q1 = f(q[j+64]), k0 = f(k[j]), k1 = f(k[j+64]);
    oq[j] = bf(r(q0*c) - r(q1*s));
    oq[j+64] = bf(r(q1*c) + r(q0*s));
    ok[j] = bf(r(k0*c) - r(k1*s));
    ok[j+64] = bf(r(k1*c) + r(k0*s));
}


extern "C" __global__ void affine(const BF* x, const BF* mul, const BF* add, BF* out, int count) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < count) {
        const int j = i % 3072;
        out[i] = bf(r(f(x[i]) * r(1.f + f(mul[j]))) + f(add[j]));
    }
}

extern "C" __global__ void residual(const BF* x, const BF* mul, const BF* add, BF* out, int count) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < count) out[i] = bf(r(f(x[i]) * f(mul[i % 3072])) + f(add[i]));
}

// A single CUDA block processes a row of already-rotated activations.
// Use the same row scale, tie-to-even rounding and padding as the torch._int_mm path.
extern "C" __global__ void quantize(const float* x, signed char* dst, float* scales, int rows, int width) {
    const int row = blockIdx.x;
    const int base = row*width;
    const int t = threadIdx.x;
    if (row >= rows) {
        for(int i=t; i<width; i+=256) dst[base+i]=0;
        return;
    }
    __shared__ float s[8];
    float m = 1.e-12f;
    for (int i=t; i<width; i+=256) m = fmaxf(m, fabsf(x[base+i]));
    for (int k=16; k; k>>=1) m = fmaxf(m,__shfl_xor_sync(0xffffffff,m,k));
    if ((t&31)==0) s[t>>5] = m;
    __syncthreads();
    if (t<32) {
        m = s[t&7];
        for (int k=4; k; k>>=1) m = fmaxf(m,__shfl_xor_sync(0xffffffff,m,k));
        if (!t) scales[row] = m * (1.f/127.f);
    }
    __syncthreads();
    const float scale = scales[row];
    for (int i=t; i<width; i+=256)
        dst[base+i] = (signed char)max(-127,min(127,__float2int_rn(x[base+i]/scale)));
}

extern "C" __global__ void rescale(const int* x, const float* rows, const float* cols,
                                  BF* y, int n, int width) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) y[i] = bf((float(x[i])*rows[i/width])*cols[i%width]);
}


__device__ __forceinline__ void four(float &a, float &b, float &c, float &d) {
    float ab = a + b, cd = c + d, p = a - b, q = c - d;
    a = ab + q;
    b = ab - q;
    c = cd + p;
    d = cd - p;
}

extern "C" __global__ void pack_rot(const BF* x, signed char* y, float* scale, int rows, int width) {
    // 16 lanes cooperate on 256 consecutive features. Up to 8192 values in a row.
    int row=blockIdx.x, t=threadIdx.x;
    int base=row*width;
    if (row >= rows) {
        for(int i=t;i<width;i+=256) y[base+i]=0;
        return;
    }
    __shared__ float rotated[8192];
    __shared__ float s[8];
    float peak=1.e-12f;
    for(int group=(t>>4)*256;group<width;group+=4096) {
        float v[16];
        #pragma unroll
        for(int j=0;j<16;j++) v[j]=f(x[base+group+j*16+(t&15)]);
        #pragma unroll
        for(int j=0;j<16;j+=4) four(v[j],v[j+1],v[j+2],v[j+3]);
        #pragma unroll
        for(int j=0;j<4;j++) four(v[j],v[j+4],v[j+8],v[j+12]);
        #pragma unroll
        for(int j=0;j<16;j++) {
            float u=v[j];
            #pragma unroll
            for(int k=1;k<=4;k*=4) {
                u = (u+__shfl_xor_sync(0xffffffff,u,k)) +
                  (__shfl_xor_sync(0xffffffff,u,2*k)-__shfl_xor_sync(0xffffffff,u,3*k));
            }
            rotated[group+j*16+(t&15)]=u*(1.f/16.f);
            peak=fmaxf(peak,fabsf(u)*(1.f/16.f));
        }
    }
    for(int k=16;k;k>>=1) peak=fmaxf(peak,__shfl_xor_sync(0xffffffff,peak,k));
    if((t&31)==0) s[t>>5]=peak;
    __syncthreads();
    if(t<32) {
        peak=s[t&7];
        for(int k=4;k;k>>=1) peak=fmaxf(peak,__shfl_xor_sync(0xffffffff,peak,k));
        if(!t) scale[row]=peak*(1.f/127.f);
    }
    __syncthreads();
    const float d=scale[row];
    for(int j=t;j<width;j+=256)
        y[base+j]=(signed char)max(-127,min(127,__float2int_rn(rotated[j]/d)));
}

"""Optional CUDA inference kernels. Only compile fixed, bundled sources."""
import ctypes as ct
from functools import lru_cache
import os
from pathlib import Path
import warnings

import torch


def _compile(device):
    # No SDK headers: the portable PyTorch runtime already ships NVRTC.
    from torch.cuda._utils import _get_nvrtc_library, _cuda_load_module
    rtc = _get_nvrtc_library()
    code = Path(__file__).with_suffix('.cu').read_bytes()
    program = ct.c_void_p()
    def check(status):
        if status:
            raise RuntimeError(f'NVRTC error {status}')
    check(rtc.nvrtcCreateProgram(ct.byref(program),code,b'moss_ops.cu',0,None,None))
    try:
        major, minor = torch.cuda.get_device_capability(device)
        options = (ct.c_char_p * 2)(f'--gpu-architecture=sm_{major}{minor}'.encode(), b'--std=c++17')
        if rtc.nvrtcCompileProgram(program,len(options),options):
            size = ct.c_size_t()
            check(rtc.nvrtcGetProgramLogSize(program,ct.byref(size)))
            output = ct.create_string_buffer(size.value)
            check(rtc.nvrtcGetProgramLog(program,output))
            raise RuntimeError(output.value.decode(errors='replace'))
        size = ct.c_size_t()
        check(rtc.nvrtcGetCUBINSize(program,ct.byref(size)))
        binary = ct.create_string_buffer(size.value)
        check(rtc.nvrtcGetCUBIN(program,binary))
    finally:
        rtc.nvrtcDestroyProgram(ct.byref(program))
    return _cuda_load_module(binary.raw,['gated','rotate_pair','affine','residual','quantize','rescale','pack_rot'])


@lru_cache(maxsize=8)
def kernels(index):
    if os.getenv('MOSS_FUSION','auto') == '0' or not torch.version.cuda:
        return None
    try:
        with torch.cuda.device(index):
            if torch.cuda.get_device_capability(index)[0] < 8:
                return None
            return _compile(index)
    except (OSError, RuntimeError, ImportError, AttributeError, TypeError) as err:
        warnings.warn(f'MOSS CUDA fusion unavailable, using PyTorch: {err}',stacklevel=2)
        return None


def gated(x):
    if (not x.is_cuda or x.dtype != torch.bfloat16 or not x.is_contiguous()
            or x.shape[-1]!=16384 or not 0 < x.numel() < 2**31):
        return None
    ops = kernels(x.device.index)
    if ops is None:
        return None
    y = x.new_empty((*x.shape[:-1],8192))
    n = y.numel()
    ops['gated'](grid=((n+255)//256,1,1), block=(256,1,1), args=[x,y,n])
    return y


def rotate_pair(q,k,rope,heads):
    if (not q.is_cuda or q.ndim!=3 or q.shape[0]!=1 or q.shape[-1]!=heads*128
            or k.shape!=q.shape or rope.shape!=(1,q.shape[1],128)
            or not 0 < q.numel() < 2**31
            or not all(x.dtype==torch.bfloat16 and x.is_contiguous() and x.device==q.device
                       for x in (q,k,rope))):
        return None
    ops = kernels(q.device.index)
    if ops is None:
        return None
    oq,ok = torch.empty_like(q),torch.empty_like(k)
    n = q.numel()//2
    ops['rotate_pair'](grid=((n+255)//256,1,1), block=(256,1,1), args=[q,k,rope,oq,ok,heads,n])
    return oq,ok


def modulate(x, mul, add, *, residual=False):
    if (x.is_cuda and x.ndim==3 and x.shape[0]==1 and x.shape[-1]==3072
            and mul.shape==(1,3072) and add.shape==(x.shape if residual else mul.shape)
            and 0 < x.numel() < 2**31
            and all(t.device==x.device and t.is_contiguous() and t.dtype==torch.bfloat16
                    for t in (x,mul,add))):
        ops = kernels(x.device.index)
        if ops is not None:
            y = torch.empty_like(x)
            n = x.numel()
            ops['residual' if residual else 'affine'](
                grid=((n+255)//256,1,1), block=(256,1,1), args=[x,mul,add,y,n])
            return y
    return add+x*mul[:,None] if residual else x*(1+mul[:,None])+add[:,None]


def quantize(a):
    if (not a.is_cuda or a.ndim!=2 or a.dtype!=torch.float32 or not a.is_contiguous()
            or not 0 < a.numel() < 2**30 or a.size(1)>32768):
        return None
    ops = kernels(a.device.index)
    if ops is None:
        return None
    rows, width = a.shape
    padded = (rows+31)//32*32
    q = a.new_empty((padded,width),dtype=torch.int8)
    scale = a.new_empty((rows,1))
    ops['quantize'](grid=(padded,1,1), block=(256,1,1), args=[a,q,scale,rows,width])
    return q,scale


def rescale(product, row, col, dtype):
    if (product.is_cuda and product.ndim==2 and product.dtype==torch.int32
            and product.is_contiguous() and 0 < product.numel() < 2**31 and dtype==torch.bfloat16
            and all(t.is_contiguous() and t.device==product.device and t.dtype==torch.float32
                    and t.shape==(size,1) for t,size in ((row,product.size(0)),(col,product.size(1))))):
        ops = kernels(product.device.index)
        if ops is not None:
            out = torch.empty_like(product,dtype=dtype)
            n = out.numel()
            ops['rescale'](grid=((n+255)//256,1,1),block=(256,1,1),
                           args=[product,row,col,out,n,product.size(1)])
            return out
    return (product.float()*row*col.t()).to(dtype)

"""Offline tests for the CUDA fast path. No model files required."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
import torch
from moss_torch import dit, fused
from moss_torch.encoder import RowInt8, rotation_matrix


class Fallback(unittest.TestCase):
    def tearDown(self):
        fused.kernels.cache_clear()

    def test_cpu(self):
        x = torch.ones(1, 2, 3072)
        gain = torch.ones(1, 3072)
        self.assertIsNone(fused.gated(x))
        self.assertIsNone(fused.quantize(x[0]))
        self.assertTrue(torch.equal(fused.modulate(x, gain, gain), 3*x))
        self.assertTrue(torch.equal(fused.modulate(x, gain, x, residual=True), 2*x))

    def test_disabled(self):
        with patch.dict(os.environ, MOSS_FUSION='0'):
            fused.kernels.cache_clear()
            self.assertIsNone(fused.kernels(0))


@unittest.skipUnless(torch.cuda.is_available() and torch.cuda.is_bf16_supported(), 'CUDA BF16 required')
class Fused(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.manual_seed(2027)
        fused.kernels.cache_clear()
        if fused.kernels(torch.cuda.current_device()) is None:
            raise unittest.SkipTest('NVRTC unavailable or fusion disabled')

    def bf(self,*shape):
        return torch.randn(*shape,device='cuda',dtype=torch.bfloat16)

    def test_gate(self):
        for n in (1,73,2389):
            x = self.bf(1,n,16384)*5
            self.assertTrue(torch.equal(fused.gated(x),dit._situ(*x.chunk(2,-1))))
        self.assertIsNone(fused.gated(x[...,::2]))

    def test_rotation(self):
        q,k = self.bf(2,1,239,3072)
        rope = self.bf(1,239,128)
        pair = fused.rotate_pair(q,k,rope,24)
        for src,dst in zip((q,k),pair):
            expected = dit._rotate(src.unflatten(-1,(24,128)),rope).flatten(2)
            self.assertTrue(torch.equal(expected,dst))
        self.assertIsNone(fused.rotate_pair(q,k,rope[:,:15],24))

    def test_residual(self):
        x,y = self.bf(2,1,111,3072)
        a,b = self.bf(2,1,3072)
        self.assertTrue(torch.equal(fused.modulate(x,a,b),x*(1+a[:,None])+b[:,None]))
        self.assertTrue(torch.equal(fused.modulate(x,a,y,residual=True),y+x*a[:,None]))

    def test_int8(self):
        for n,w in [(1,4096),(32,3072),(87,12288),(257,8192),(2389,3072)]:
            a = torch.randn(n,w,device='cuda')
            a[0].zero_()
            q,s = fused.quantize(a)
            expect = a.abs().amax(dim=1,keepdim=True).clamp_min(1e-12)/127
            self.assertTrue(torch.equal(s,expect))
            self.assertTrue(torch.equal(q[:n],(a/expect).round().clamp_(-127,127).to(torch.int8)))
            self.assertFalse(q[n:].any())
            product = torch.randint(-300000,300000,(n,w),dtype=torch.int32,device='cuda')
            cols = torch.randn(w,1,device='cuda')
            y = fused.rescale(product,s,cols,torch.bfloat16)
            self.assertTrue(torch.equal(y,(product.float()*s*cols.t()).bfloat16()))

    def test_fallback_matches_projection(self):
        model = RowInt8(torch.randint(-127,127,(512,3072),device='cuda',dtype=torch.int8),
                        torch.randn(512,1,device='cuda'),False,rotation_matrix())
        x = self.bf(1,117,3072)
        y = model(x)
        with patch.object(fused,'kernels',return_value=None):
            self.assertTrue(torch.equal(model(x),y))


if __name__ == '__main__':
    unittest.main()

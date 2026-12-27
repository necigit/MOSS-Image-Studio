"""No checkpoint or Kitchen installation required."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from moss_torch import int8_dit as m
from moss_torch.encoder import RowInt8, rotation_matrix


class Routes(unittest.TestCase):
    def test_default(self):
        with patch.dict(os.environ, clear=True):
            self.assertEqual(m.resolve(),'native')
        with patch.dict(os.environ, MOSS_INT8='typo'):
            with self.assertRaises(ValueError):
                m.resolve()

    def test_no_kitchen(self):
        with patch.dict(sys.modules,{'comfy_kitchen':None}), patch.dict(os.environ,MOSS_INT8='kitchen'):
            with self.assertWarnsRegex(UserWarning,'using native'):
                self.assertEqual(m.resolve(),'native')

    def test_no_fusion(self):
        with patch.dict(os.environ,MOSS_INT8='fast'), patch.object(torch.cuda,'current_device',return_value=0):
            with patch.object(m.fused,'kernels',return_value=None), self.assertWarns(UserWarning):
                self.assertEqual(m.resolve(),'native')

    def test_attention(self):
        for mode in ('bf16','native'):
            self.assertEqual(m.attention_context(mode)[1],'default')
        with patch.dict(os.environ, MOSS_SDPA='default'):
            self.assertEqual(m.attention_context('kitchen')[1],'default')

    def test_seed_and_rotated_delta(self):
        h = 0.5-torch.eye(4).flip(1)
        h16 = torch.kron(h,h)
        h = torch.kron(h16,h16)
        seed = m.layer_seed('layers.2.proj.q.weight')
        self.assertNotEqual(seed,m.layer_seed('layers.2.proj.k.weight'))
        w = torch.randint(-127,128,(32,512),dtype=torch.int8)
        before = w.clone()
        scale = torch.rand(32,1)/50
        a,b = torch.randn(4,512),torch.randn(32,4)
        def rotate(x):
            return (x.reshape(-1,256) @ h).view_as(x)
        expected = rotate(rotate(w.float()*scale)-.3*(b@a))
        args = (w,scale,h,[(a,b,-.3)],seed)
        state = torch.get_rng_state()
        q,s = m.fold_rotated(*args)
        self.assertTrue(torch.equal(torch.get_rng_state(),state))
        self.assertTrue(torch.equal(w,before))
        self.assertTrue(torch.equal(q,m.fold_rotated(*args)[0]))
        self.assertTrue(((q*s-expected).abs() <= s+1e-5).all())

    def test_zero_row(self):
        weight = torch.zeros(32,256,dtype=torch.int8)
        q,s = m.fold_rotated(weight,torch.ones(32,1),torch.eye(256),[],8)
        self.assertFalse(q.any())
        self.assertTrue((s>0).all())


@unittest.skipUnless(torch.cuda.is_available() and torch.cuda.is_bf16_supported(), 'CUDA BF16 required')
class Accelerated(unittest.TestCase):
    def test_packed(self):
        if not m.fused.kernels(torch.cuda.current_device()):
            self.skipTest('no NVRTC')
        torch.manual_seed(1234)
        for width in (3072,8192,1024):
            h = rotation_matrix()
            w = torch.randint(-127,128,(64,width),device='cuda',dtype=torch.int8)
            scale = torch.ones(64,1,device='cuda')
            model = m.FastLinear(w,scale,False,h)
            ref = RowInt8(w,scale,False,h)
            for n in (1,32,99,2389):
                x = torch.randn((1,n,width),device='cuda',dtype=torch.bfloat16)
                x[0,0].zero_()
                q,s = model.pack(x)
                refq,refs = ref.pack(x)
                torch.testing.assert_close(s,refs,atol=1e-10,rtol=1e-5)
                self.assertLessEqual((q.short()-refq).abs().max().item(),1)
                self.assertFalse(q[n:].any())
                self.assertTrue(torch.equal(model(x,(q,s)),model(x)))

    def test_dispatch_restored(self):
        def switches():
            return tuple(getattr(torch.backends.cuda,k+'_sdp_enabled')()
                         for k in ('flash','math','mem_efficient','cudnn') if hasattr(torch.backends.cuda,k+'_sdp_enabled'))
        prev = switches()
        with self.assertRaisesRegex(RuntimeError,'stop'):
            with m.attention_context('fast')[0]:
                raise RuntimeError('stop')
        self.assertEqual(prev,switches())


if __name__ == '__main__':
    unittest.main()

"""Isolated unit tests for worker lifetime, conv boundaries, and recovery. No weights."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os, sys, unittest
from unittest.mock import patch, MagicMock
import torch
import torch.nn.functional as F
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'runtime'))
import torch_worker as w
from moss_torch.decoder import stripe_conv


class Safety(unittest.TestCase):
    def test_tokenizer_revision(self):
        with patch.object(w.encoder,'tokenizer',side_effect=[object(),object()]) as load:
            w.cached_tokenizer.cache_clear()
            first = w.cached_tokenizer('folder',('revision1',))
            self.assertIs(first,w.cached_tokenizer('folder',('revision1',)))
            self.assertIsNot(first,w.cached_tokenizer('folder',('revision2',)))
            self.assertEqual(load.call_count,2)
            w.cached_tokenizer.cache_clear()

    def test_stripes(self):
        torch.manual_seed(108)
        for h,width in ((3,5),(17,13),(32,49),(45,16),(80,61)):
            x = torch.randn(1,5,h,width)
            weight, bias = torch.randn(8,5,3,3), torch.randn(8)
            actual = stripe_conv(x, weight, bias)
            expected = F.conv2d(x, weight, bias, padding=1)
            torch.testing.assert_close(actual, expected, rtol=1e-5, atol=1e-5)

    def test_guard(self):
        with patch.dict(os.environ, MOSS_RETAIN_DIT='1'),patch.object(w,'enough_free',return_value=True) as m:
            self.assertTrue(w.can_keep_dit(True,'kitchen',2048**2))
            m.assert_called_once_with(7680)
            self.assertFalse(w.can_keep_dit(False,'kitchen',2048**2))
            self.assertFalse(w.can_keep_dit(True,'kitchen',1024**2))
            self.assertFalse(w.can_keep_dit(True,'bf16',2048**2))
            m.return_value = False
            self.assertFalse(w.can_keep_dit(True,'kitchen',2048**2))
        with patch.dict(os.environ,MOSS_RETAIN_DIT='0'):
            self.assertFalse(w.can_keep_dit(True,'kitchen',2048**2))

    def test_encode_release(self):
        cache={'model':object()}
        with patch.object(w,'enough_free',return_value=True) as f,patch.object(w,'encode') as encode:
            w.encode_once({},'file.pt',cache)
            f.assert_called_once_with(9216)
            self.assertIn('model',cache)
            self.assertIsNot(cache,encode.call_args.args[-1])
        with patch.object(w,'enough_free',return_value=False),patch.object(w,'encode'):
            w.encode_once({},'file.pt',cache)
            self.assertFalse(cache)

    def test_retry_encode_once(self):
        cache={'model':object()}
        with patch.object(w,'enough_free',return_value=True),patch.object(w,'encode',side_effect=[torch.cuda.OutOfMemoryError('simulated'), None]) as encode:
            w.encode_once({},'file.pt',cache)
            self.assertEqual(encode.call_count,2)
            self.assertFalse(cache)
        with patch.object(w,'encode',side_effect=torch.cuda.OutOfMemoryError('simulated')) as encode:
            with self.assertRaises(torch.cuda.OutOfMemoryError):
                w.encode_once({},'file.pt',cache)
            self.assertEqual(encode.call_count,1)

    def test_decode_retry_no_resampling(self):
        from contextlib import nullcontext
        with TemporaryDirectory() as temp:
            cond=Path(temp)/'test.pt'
            torch.save({'version':w.CONDITIONING_VERSION},cond)
            case=dict(models={'dit':__file__,'vae':__file__},width=1280,height=1024,steps=4)
            result=Image.new('RGB',(1280,1024),'red')
            result.paste('white',(1,1,900,600))
            net=MagicMock(int8_backend='kitchen')
            cache={}
            with patch.object(w.sampler,'load_dit',return_value=net), \
                 patch.object(w.sampler.int8_dit,'attention_context',return_value=(nullcontext(),'default')), \
                 patch.object(w.sampler,'sample',return_value=object()) as sample, \
                 patch.object(w.decoder,'load_vae',return_value={}), \
                 patch.object(w.decoder,'decode',side_effect=[torch.cuda.OutOfMemoryError('simulated'),result]) as decode, \
                 patch.object(w,'can_keep_dit',return_value=True), \
                 patch.object(w.torch.cuda,'max_memory_allocated',return_value=0):
                w.render(case,cond,Path(temp)/'ok.png',cache,True)
                self.assertTrue((Path(temp)/'ok.png').is_file())
                self.assertEqual(sample.call_count,1)
                self.assertEqual(decode.call_count,2)
                net.cpu.assert_called_once()
                net.cuda.assert_called_once()
                self.assertTrue(decode.call_args_list[0].kwargs['compact'])
                self.assertFalse(decode.call_args_list[1].kwargs.get('compact',False))

if __name__=='__main__':
    unittest.main()

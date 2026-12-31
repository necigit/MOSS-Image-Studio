"""CPU regression tests for backend routing and job integration."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
os.environ.update(MOSS_DATA=tmp.name, MOSS_INPUT=tmp.name+'/input', MOSS_OUTPUT=tmp.name+'/output')
import server
from server import moss_torch as mt
import resident


class Integration(unittest.TestCase):
    def setUp(self):
        e = patch.dict(os.environ, MOSS_ENGINE='auto', MOSS_CPU='')
        e.start()
        self.addCleanup(e.stop)
        self.case = dict(sampler='euler', scheduler='simple', cfg=1, steps=4, slg=False,
                         width=768,height=768,prompt='clock',negative='blur',
                         models={'te': __file__},accel=True,accel_sigmas=mt.SIGMAS)

    def test_reuse_gates(self):
        case = dict(self.case, dit_resident=True, te_gpu_encode=True)
        with patch.dict(os.environ, MOSS_REUSE='0'):
            self.assertFalse(server.share_encoder(case, 'torch'))
        with patch.dict(os.environ, MOSS_REUSE='1'):
            self.assertTrue(server.share_encoder(case,'torch'))
            self.assertFalse(server.share_encoder(case,'comfy'))
            for changes in (dict(album='one'),dict(te_cpu_resident=True),dict(te_gpu_encode=False),
                            dict(dit_resident=False)):
                self.assertFalse(server.share_encoder(dict(case,**changes),'torch'))
            with patch.dict(os.environ,MOSS_CPU='1'):
                self.assertFalse(server.share_encoder(case,'torch'))

    def test_routing(self):
        self.assertEqual(mt.select(dict(self.case, sampler='er_sde'))[0], 'comfy')
        self.assertEqual(mt.select(dict(self.case, scheduler='beta'))[0], 'comfy')
        self.assertEqual(mt.select(dict(self.case, te_cpu_resident=True))[1], 'CPU text encoder')
        self.assertEqual(mt.select(dict(self.case, te_gpu_encode=False))[0], 'comfy')
        self.assertEqual(mt.select(dict(self.case, denoise=.6))[0], 'comfy')
        self.assertEqual(mt.select(dict(self.case, accel_sigmas=[1,0]))[0], 'comfy')
        with patch.dict(os.environ, MOSS_ENGINE='torch'), self.assertRaises(ValueError):
            mt.select(dict(self.case,sampler='er_sde'))
        with patch.dict(os.environ, MOSS_ENGINE='comfy'), patch.object(mt, 'unsupported', side_effect=AssertionError):
            self.assertEqual(mt.select({}), ('comfy',''))

    def test_older_worker_falls_back(self):
        with patch.object(mt, 'unsupported', return_value=''), patch.object(mt, 'worker_available', return_value=False):
            backend, reason = mt.select(self.case)
            self.assertEqual(backend, 'comfy')
            self.assertIn('Qwen3.5', reason)
            with patch.dict(os.environ, MOSS_ENGINE='torch'), self.assertRaises(ValueError):
                mt.select(self.case)

    def test_lora_shape_and_sign(self):
        prefix='diffusion_model.layers.0.proj.q.'
        h={prefix+'lora_down.weight':{'shape':[16,3072]}, prefix+'lora_up.weight':{'shape':[3072,16]}}
        self.assertEqual(list(mt.adapter_spec(h,False)), ['layers.0.proj.q'])
        for other in [dict(h,bad={}),dict(h,**{prefix+'lora_up.weight':{'shape':[4096,16]}})]:
            with self.assertRaises(ValueError):
                mt.adapter_spec(other,False)
        with self.assertRaises(ValueError):
            mt.adapter_spec(h,True)
        self.assertEqual(list(mt.adapters({'loras':[('a',-4),('b',0),('c',4)]})),
                         [('a',-4,False),('c',4,False)])
        with self.assertRaises(ValueError):
            list(mt.adapters({'loras':[('a',4.01)]}))

    def test_cache_isolation_and_reuse(self):
        def key(**kwargs):
            _,cache = server.conditioning_paths({'id':'b'*32},dict(self.case,**kwargs))
            return cache
        with patch.object(mt,'select',return_value=('torch','')), patch.object(mt,'encoder_identity',return_value=['v1']):
            base = key()
            self.assertEqual(key(negative='ignored',album='a',seed=90),base)
            self.assertNotEqual(key(cfg=3),base)
            self.assertNotEqual(key(cfg=3,negative='A'),key(cfg=2,negative='B'))
            self.assertEqual(key(cfg=3),key(cfg=2))
            self.assertNotEqual(key(prompt='box'),base)
            with patch.object(mt,'encoder_identity',return_value=['v2']):
                self.assertNotEqual(key(),base)
        with patch.object(mt,'select',return_value=('comfy','')),patch.object(Path,'read_bytes',return_value=b'old'):
            self.assertNotEqual(key(),base)

    def test_no_untrusted_command(self):
        self.assertEqual(resident.worker_command(ROOT,'comfy','serve')[-2],str(ROOT/'runtime/worker.py'))
        self.assertIn('-I', resident.worker_command(ROOT,'torch','serve'))
        with self.assertRaises(ValueError):
            resident.worker_command(ROOT,'other','serve')

    def test_worker_change_evicts_previous_backend(self):
        class P:
            def __init__(self,*a,**kw):
                self.pid=1
                self.done=False
                self.stdin=self.stdout=None
            def poll(self):return 0 if self.done else None
            def terminate(self):self.done=True
            def wait(self,timeout=None):return 0
        renderer=resident.ResidentRenderer(ROOT)
        with patch.object(resident.subprocess,'Popen',P):
            first=renderer.start(backend='torch')
            self.assertIs(renderer.start(backend='torch'),first)
            self.assertIsNot(renderer.start(backend='comfy'),first)
            self.assertTrue(first.done)
            renderer.stop()

    def test_temporary_files_cleaned(self):
        cond = server.SYS / 'prefill' / 'condition.pt'
        def fail(job,action,path,current,out,warm=None):
            current.write_bytes(b'incomplete')
            raise ValueError('cancel')
        with patch.object(server,'run_worker',side_effect=fail), self.assertRaises(ValueError):
            server.encode_condition({},None,cond)
        self.assertFalse(cond.exists() or cond.with_suffix('.tmp').exists())

    def test_cache_limit(self):
        folder=server.SYS/'prefill'
        paths=[folder/f'{i:04}.pt' for i in range(201)]
        for i,p in enumerate(paths):
            p.touch()
            os.utime(p,(i+1,i+1))
        server.trim_prefill()
        self.assertEqual(set(folder.glob('*.pt')),set(paths[50:]))

    def test_lora_cart_and_trigger(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root=Path(tmpdir)
            asset=root/'lora'/'sample.safetensors'
            asset.parent.mkdir()
            asset.touch()
            asset.with_suffix('.txt').write_text('sample_trigger','utf8')
            models={k:{'path':str(asset),'exists':True} for k in ('dit','te','vae','accel_lora')}
            models['accel_lora']['path'] = str(root/'accelerator.safetensors')
            with patch.object(server,'MODELS',root),patch.object(server,'resolve',return_value=models),patch.object(server,'config',return_value={'accel':True}):
                job=server.parameters(dict(prompt='A tram.',terms={'items':[dict(kind='lora',key=asset.name,weight=-.6)]}))
                models['accel_lora']['path'] = str(asset)
                with self.assertRaisesRegex(ValueError, '重复挂载'):
                    server.parameters(dict(prompt='A tram.',terms={'items':[dict(kind='lora',key=asset.name,weight=-.6)]}))
            self.assertEqual(job['loras'],[(str(asset.resolve()),-.6)])
            self.assertEqual(job['prompt'],'sample_trigger, A tram.')
            self.assertEqual(job['steps'],4)


if __name__=='__main__':
    unittest.main()

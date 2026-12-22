import importlib.util
import os
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory(prefix='moss-sampling-check-') as folder:
    os.environ['MOSS_DATA'] = folder
    os.environ['MOSS_OUTPUT'] = folder
    spec = importlib.util.spec_from_file_location('moss_sampling_check', ROOT / 'server.py')
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    config = {'accel': False}
    models = {name: {'path': '/models/' + name, 'exists': True}
              for name in ('dit', 'te', 'vae', 'accel_lora')}
    request = {'prompt': 'A blue ceramic cup on a wooden table.', 'steps': 20, 'cfg': 3}

    def sampling(case):
        return tuple(case[key] for key in ('sampler', 'scheduler', 'steps', 'cfg'))

    with patch.object(server, 'config', return_value=config), patch.object(server, 'resolve', return_value=models):
        assert sampling(server.parameters(request)) == ('euler', 'sgm_uniform', 20, 3)
        models['dit']['path'] = '/models/dit/MOSSquid_bf16.safetensors'
        assert server.app.test_client().get('/api/health').json['sampling_profile'] == 'mossquid'
        assert sampling(server.parameters(request)) == ('er_sde', 'sgm_uniform', 25, 2.5)
        assert sampling(server.parameters({**request, 'steps': 30})) == ('er_sde', 'sgm_uniform', 30, 2.5)
        config['accel'] = True
        assert sampling(server.parameters(request)) == ('euler', 'simple', 4, 1)

    import sys
    sys.path.insert(0, str(ROOT / 'pipeline'))
    import bootstrap
    import comfy.model_sampling
    import comfy.samplers
    import torch

    assert 'er_sde' in comfy.samplers.KSAMPLER_NAMES
    assert 'sgm_uniform' in comfy.samplers.SCHEDULER_NAMES
    sampler = comfy.samplers.ksampler('er_sde')
    assert sampler.sampler_function.__name__ == 'sample_er_sde'

    denoise = Mock(side_effect=lambda noise, sigma, **kwargs: torch.zeros_like(noise))
    denoise.inner_model.model_patcher.get_model_object.return_value = comfy.model_sampling.CONST()
    output = sampler.sampler_function(denoise, torch.ones((1, 1, 4, 4)),
                                      torch.tensor([0.9, 0.5, 0.25, 0.0]), disable=True)
    assert output.shape == (1, 1, 4, 4)
    assert torch.isfinite(output).all()
    assert denoise.call_count == 3
    print('MOSSquid profile, alternate routes and native ER SDE finite-output smoke test passed')

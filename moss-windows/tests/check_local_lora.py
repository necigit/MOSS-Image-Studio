"""Exercise offline LoRA enrichment against temporary fixtures only."""
import importlib.util
import json
import os
import tempfile
from pathlib import Path

temp = tempfile.TemporaryDirectory()
base = Path(temp.name).resolve()
for key in ('DATA', 'OUTPUT', 'INPUT', 'MODELS'):
    os.environ['MOSS_' + key] = str(base / key)
os.environ['MOSS_CONFIG'] = str(base / 'config.json')
root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('local_lora_test', root / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
client = server.app.test_client()
folder = base / 'MODELS/lora'
key = 'styles/sample.safetensors'
model = folder / key
model.parent.mkdir(parents=True)
header = json.dumps({'__metadata__': {'modelspec.title': 'Example', 'modelspec.trigger_phrase': 'blue sky'}}).encode()
model.write_bytes(len(header).to_bytes(8, 'little') + header)
model.with_suffix('.coral.json').write_text(json.dumps({'title': 'Local title', 'base_model': 'MOSS Image'}))
(folder / 'other.safetensors').write_bytes(b'invalid!')
(folder / 'other.txt').write_text('custom')


def update(action, name=key):
    response = client.post('/api/lora/local', json={'action': action, 'key': name})
    assert response.status_code == 200, response.data
    return response.json


if __name__ == '__main__':
    before = model.read_bytes()
    assert client.get('/api/lora').json['info'] == {}
    listing = update('scan')
    assert listing['info'][key]['title'] == 'Local title'
    assert listing['info'][key]['source'] == '元数据'
    assert listing['info']['other.safetensors']['source'] == 'TXT'
    assert server.resolve_lora(key, -4) == (str(model), -4)
    assert server.lora_trigger_text(str(model)) == 'blue sky'
    server.resolve = lambda cfg=None: {key: {'path': 'mock', 'exists': True} for key in ('dit', 'te', 'vae')}
    case = server.parameters({'prompt': 'test', 'terms': {'items': [
        {'kind': 'lora', 'key': key, 'weight': -3.5}]}})
    assert case['loras'] == [(str(model), -3.5)]
    assert case['prompt'] == 'blue sky, test'
    model.with_suffix('.txt').write_text('hand edited')
    assert server.lora_trigger_text(str(model)) == 'hand edited'
    assert key not in update('remove')['items']
    assert server.resolve_lora('sample', 1) is None
    assert server.resolve_lora(key, 1) is None
    assert key in update('restore')['items']
    assert model.read_bytes() == before
    assert client.post('/api/lora/local', json={'action': 'remove', 'key': '../x'}).status_code == 400
    (folder / 'sample.safetensors').write_bytes(b'invalid!')
    try:
        server.resolve_lora('sample', 1)
    except ValueError as exc:
        assert '重复' in str(exc)
    else:
        raise AssertionError('Ambiguous short names must fail')
    assert server.resolve_lora(key, 1)
    print('Local LoRA checks passed')


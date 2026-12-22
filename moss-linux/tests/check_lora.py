import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
os.environ['MOSS_DATA'] = TEMP.name
os.environ['MOSS_OUTPUT'] = TEMP.name
spec = importlib.util.spec_from_file_location('lora_server', ROOT / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class LoraChecks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.models = Path(self.folder.name).resolve()
        self.root = self.models / 'loras/MOSS'
        (self.root / '画风类/嵌套').mkdir(parents=True)
        (self.root / '角色类').mkdir()
        self.name = '画风类/style.safetensors'
        for name in ('accel.safetensors', 'unused.safetensors', self.name,
                     '画风类/accel.safetensors', '画风类/嵌套/other.safetensors', '角色类/style.safetensors'):
            (self.root / name).touch()
        Image.new('RGB', (640, 480), 'blue').save((self.root / self.name).with_suffix('.jpg'))
        self.cfg = {'models': {'accel_lora': 'loras/MOSS/accel.safetensors'}}
        self.addCleanup(patch.stopall)
        patch.object(server, 'MODELS', self.models).start()
        patch.object(server, 'config', return_value=self.cfg).start()
        self.client = server.app.test_client()

    def test_subfolders_only_and_acceleration_excluded(self):
        result = self.client.get('/api/lora').json
        self.assertEqual(set(result['items']), {self.name, '画风类/嵌套/other.safetensors', '角色类/style.safetensors'})
        self.assertTrue(result['previews'][self.name].startswith('/api/lora/thumbnail?name='))
        self.assertIsNone(result['previews']['角色类/style.safetensors'])
        for name in ('accel.safetensors', '画风类/accel.safetensors', str(self.root / 'accel.safetensors'), '../unused', 'sty'):
            self.assertIsNone(server.resolve_lora(name, 1))
        self.assertEqual(server.resolve_lora(self.name, 0.65), (str(self.root / self.name), 0.65))
        with self.assertRaisesRegex(ValueError, '重复'):
            server.resolve_lora('style', 1)

    def test_jpg_preview_is_bounded_and_paths_are_checked(self):
        with self.client.get('/api/lora/thumbnail', query_string={'name': self.name}) as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, 'image/jpeg')
            self.assertEqual(Image.open(io.BytesIO(response.data)).size, (320, 240))
        for name in ('../outside.safetensors', str(self.root / self.name), '角色类/style.safetensors', 'accel.safetensors'):
            self.assertEqual(self.client.get('/api/lora/thumbnail', query_string={'name': name}).status_code, 400)

    def test_cart_labels_keep_preview_after_reload(self):
        result = self.client.post('/api/kb/preview', json={'terms': {'items': [
            {'kind': 'lora', 'key': self.name, 'weight': 0.65}]}}).json
        self.assertEqual(result['labels'][0]['name'], 'style')
        self.assertIn('/api/lora/thumbnail?', result['labels'][0]['thumb'])
        self.assertNotIn('style', result['prompt'])

    def test_acceleration_preset_never_joins_user_loras(self):
        self.cfg['accel'] = True
        paths = {key: {'path': str(self.root / ('accel.safetensors' if key == 'accel_lora' else key)), 'exists': True}
                 for key in ('dit', 'dit_accel', 'accel_lora', 'te', 'vae')}
        with patch.object(server, 'resolve', return_value=paths):
            case = server.parameters({'prompt': 'A blue cup', 'width': 1024, 'height': 1024})
            self.assertTrue(case['accel'])
            self.assertEqual(case['steps'], 4)
            self.assertEqual(case['loras'], [])
            (self.root / self.name).with_suffix('.txt').write_text('test style trigger', encoding='utf-8')
            case = server.parameters({'prompt': 'A blue cup', 'terms': {'items': [
                {'kind': 'lora', 'key': self.name, 'weight': 0.65}]}})
            self.assertEqual(case['loras'], [(str(self.root / self.name), 0.65)])
            self.assertEqual(case['steps'], 4)
            self.assertTrue(case['prompt'].startswith('test style trigger'))
            with self.assertRaisesRegex(ValueError, '不能重复挂载'):
                server.parameters({'prompt': 'A blue cup', 'terms': {'items': [
                    {'kind': 'lora', 'key': 'accel.safetensors', 'weight': 1}]}})


if __name__ == '__main__':
    unittest.main()

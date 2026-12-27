import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
os.environ['MOSS_DATA'] = TEMP.name
os.environ['MOSS_OUTPUT'] = TEMP.name
spec = importlib.util.spec_from_file_location('moss_server', ROOT / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class PipelineChecks(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()

    def test_installation_checks_only_required_weights(self):
        with tempfile.TemporaryDirectory() as root, patch.object(server, 'MODELS', Path(root)):
            settings = {'accel': False}
            def check(expected):
                health = self.client.get('/api/health').get_json()
                self.assertEqual(health['missing'], expected)
                self.assertEqual(health['ok'], not expected)
                if expected:
                    with self.assertRaisesRegex(ValueError, ', '.join(expected)):
                        server.parameters({'prompt': 'A small sailboat.'})
                else:
                    case = server.parameters({'prompt': 'A small sailboat.'})
                    self.assertEqual(bool(case.get('accel')), settings['accel'])

            with patch.object(server, 'config', return_value=settings):
                check(['dit', 'te', 'vae'])
                for key in ('dit', 'te', 'vae'):
                    path = Path(root) / key / 'model.safetensors'
                    path.parent.mkdir()
                    path.touch()
                check([])
                settings['accel'] = True
                check(['accel_lora'])
                folder = Path(root) / 'accel_lora'
                folder.mkdir()
                (folder / 'accelerator.safetensors').touch()
                check([])

    def test_api_and_conversation_isolation(self):
        for url in ('/', '/static/app.js'):
            with self.client.get(url) as response:
                self.assertEqual(response.status_code, 200)
        first = self.client.post('/api/conversations', json={'title': '测试'}).json
        second = self.client.post('/api/conversations', json={}).json
        self.client.patch('/api/conversations/' + first['id'], json={'prompt': '中文 "MOSS"'})
        self.assertEqual(self.client.get('/api/conversations/' + second['id']).json['prompt'], '')
        response = self.client.get('/api/config')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('api_key', response.json)
        self.assertIn('has_api_key', response.json)

    def test_official_caption_preserves_chinese(self):
        draft, prompt = server.prompts.parse_draft('{"caption":"A sign reading 你好\\nMOSS"}')
        self.assertEqual(prompt, 'A sign reading 你好\nMOSS')
        with self.assertRaises(ValueError):
            server.prompts.parse_draft('{"caption":"ok","unexpected":true}')

    def test_model_discovery_filters_pro_and_protects_key(self):
        cfg = {'base_url': 'https://api.deepseek.com/v1', 'model': 'deepseek-flash', 'api_key': 'test-secret'}
        upstream = Mock(ok=True)
        upstream.json.return_value = {'data': [{'id': 'deepseek-flash'}, {'id': 'deepseek-v4-pro'},
                                              {'id': 'DeepSeek-Pro-0813'}, {'id': 'deepseek-flash'}]}
        with patch.object(server, 'config', return_value=cfg), patch.object(server.requests, 'get', return_value=upstream) as mock:
            response = self.client.post('/api/models', json={})
            self.assertEqual(response.json, {'items': ['deepseek-flash']})
            self.assertEqual(mock.call_args.args[0], 'https://api.deepseek.com/v1/models')
            self.assertNotIn('test-secret', response.get_data(as_text=True))
            mock.reset_mock()
            response = self.client.post('/api/models', json={'base_url': 'https://other.test/v1'})
            self.assertEqual(response.status_code, 400)
            mock.assert_not_called()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'config.json'
            server.write(target, cfg)
            with patch.object(server, 'CONFIG', target):
                response = self.client.post('/api/config', json={'model': 'deepseek-v4-pro'})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(server.read(target), cfg)

    def test_deepseek_non_thinking_and_truncation(self):
        cfg = {'base_url': 'https://api.deepseek.com/v1', 'model': 'deepseek-flash', 'api_key': 'test-secret'}
        upstream = Mock(ok=True)
        upstream.json.return_value = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"caption":"A cat."}'}}]}
        with patch.object(server, 'config', return_value=cfg), patch.object(server.requests, 'post', return_value=upstream) as mock:
            server.llm([{'role': 'system', 'content': 'Output English JSON.'},
                        {'role': 'user', 'content': 'cat'},
                        {'role': 'system', 'content': 'Current draft: cat'}], True)
            self.assertEqual(mock.call_args.kwargs['json']['thinking'], {'type': 'disabled'})
            messages = mock.call_args.kwargs['json']['messages']
            self.assertEqual([item['role'] for item in messages], ['system', 'user'])
            self.assertIn('Output English JSON.', messages[0]['content'])
            self.assertIn('Current draft: cat', messages[0]['content'])
            upstream.json.return_value['choices'][0]['finish_reason'] = 'length'
            with self.assertRaisesRegex(ValueError, '截断'):
                server.llm([])
            cfg['model'] = 'deepseek-v4-pro'
            mock.reset_mock()
            with self.assertRaisesRegex(ValueError, 'Pro'):
                server.llm([])
            mock.assert_not_called()

    def test_empty_or_refused_caption_is_rejected(self):
        for caption in ('', 'I cannot help with that request.'):
            with self.assertRaises(ValueError):
                server.prompts.parse_draft(json.dumps({'caption': caption}))

    def test_parameters_use_one_settings_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('dit', 'te', 'vae'):
                (root / name).touch()
            settings = dict(anime_terms=True, anime_quality='ink', break_prompt='soft light', dit_resident=True)
            with patch.object(server, 'MODELS', root), patch.object(server, 'config', return_value=settings) as cfg:
                case = server.parameters({'prompt': 'A bridge'})
                cfg.assert_called_once_with()
                self.assertEqual(case['prompt'], 'ink, A bridge, soft light')
                self.assertTrue(case['dit_resident'])

    def test_invalid_dimensions_and_source_path(self):
        with self.assertRaises(ValueError):
            server.parameters({'prompt': 'hello', 'width': 1025})
        with self.assertRaises(ValueError):
            server.asset('../secret.png')
        with self.assertRaises(ValueError):
            server.valid_id('../config')

    def test_job_failure_releases_gpu(self):
        job = {'id': 'a' * 32}
        server.GPU.acquire()
        server.ACTIVE = job['id']
        with patch.object(server, 'run_worker', side_effect=RuntimeError('test failure')):
            server.execute(job, {'prompt': 'x', 'negative': '', 'models': {'te': str(ROOT / 'config.json')}})
        self.assertEqual(job['status'], 'failed')
        self.assertIsNone(server.ACTIVE)
        self.assertTrue(server.GPU.acquire(blocking=False))
        server.GPU.release()


if __name__ == '__main__':
    unittest.main()

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from unittest.mock import Mock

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

    def test_failed_expansion_keeps_draft(self):
        conv = self.client.post('/api/conversations', json={}).json
        self.client.patch('/api/conversations/' + conv['id'], json={'prompt': 'Original cat'})
        replies = ['{"subjects":["cat"]}', '{"caption":"I cannot help with that request."}']
        with patch.object(server, 'llm', side_effect=replies):
            response = self.client.post('/api/chat', json={'conversation_id': conv['id'], 'mode': 'expand', 'content': 'cat'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get('/api/conversations/' + conv['id']).json['prompt'], 'Original cat')
        with self.assertRaises(ValueError):
            server.prompts.parse_draft('{"caption":""}')

    def test_three_stage_expansion(self):
        conv = self.client.post('/api/conversations', json={}).json
        replies = ['{"subjects":["a cat"]}', '{"caption":"A cat on a chair."}', '{"caption":"A cat on a chair. A sign reads 你好."}']
        with patch.object(server, 'llm', side_effect=replies) as mock:
            response = self.client.post('/api/chat', json={'conversation_id': conv['id'], 'mode': 'expand', 'content': '一只猫，文字你好'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock.call_count, 3)
        data = self.client.get('/api/conversations/' + conv['id']).json
        self.assertIn('你好', data['prompt'])
        self.assertIn('blueprint', data)

    def test_rejects_stale_expansion(self):
        conv = self.client.post('/api/conversations', json={}).json
        def concurrent_edit(*args):
            self.client.patch('/api/conversations/' + conv['id'], json={'prompt': 'new draft'})
            return 'reply'
        with patch.object(server, 'llm', side_effect=concurrent_edit):
            response = self.client.post('/api/chat', json={'conversation_id': conv['id'], 'content': 'hello'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get('/api/conversations/' + conv['id']).json['prompt'], 'new draft')

    def test_artistic_completion_reaches_all_expansion_stages(self):
        conv = self.client.post('/api/conversations', json={}).json
        caption = 'One fully dressed adult violinist. Warm window light and cool reflected light reveal wool texture.'
        replies = ['{"locked":["one adult violinist"],"open":["lighting","materials"]}',
                   json.dumps({'caption': caption}), json.dumps({'caption': caption})]
        with patch.object(server, 'llm', side_effect=replies) as mock:
            response = self.client.post('/api/chat', json={'conversation_id': conv['id'], 'mode': 'expand',
                                                         'content': '一位成年小提琴手，衣着完整，补全美术细节'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['prompt'], caption)
        systems = [entry.args[0][0]['content'] for entry in mock.call_args_list]
        self.assertIn('Missing artistic choices', systems[0])
        self.assertIn(server.prompts.ART_DIRECTION, systems[1])
        self.assertIn('do not strip them', systems[2])
        self.assertIn('never sexualize an ordinary request', systems[1])
        self.assertIn('permitted adult', systems[1])
        self.assertIn('explicit minimalism', systems[1])
        self.assertIn('surface texture', server.prompts.REGION)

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

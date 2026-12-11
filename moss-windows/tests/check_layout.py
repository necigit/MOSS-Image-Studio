import copy
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
os.environ['MOSS_DATA'] = TEMP.name
os.environ['MOSS_OUTPUT'] = TEMP.name
spec = importlib.util.spec_from_file_location('layout_service', ROOT / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def example():
    draft = json.loads((ROOT / 'docs/layout-example.draft.json').read_text(encoding='utf-8'))
    return {'enabled': True, 'selected': 0, 'draft': draft,
            'cards': [{'name': str(index), 'enabled': True, 'locked': False} for index in range(len(draft['items']))]}


class LayoutChecks(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()

    def test_compiler_filters_metadata_and_disabled_regions(self):
        editor = example()
        editor['cards'][0]['enabled'] = False
        response = self.client.post('/api/layout/compile', json={'layout': editor, 'width': 1024, 'height': 1024})
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.json['prompt'])
        self.assertEqual(len(result['items']), 2)
        self.assertEqual(result['items'][0]['bbox'], [-128, 64, 320, 416])
        self.assertEqual(result['bbox_format'], 'yxyx')
        self.assertNotIn('cards', result)

    def test_dimensions_outside_boxes_and_empty_generation(self):
        editor = example()
        response = self.client.post('/api/layout/compile', json={'layout': editor, 'width': 1536, 'height': 1024})
        self.assertEqual(response.status_code, 400)
        editor['draft']['items'][0]['bbox'][0] = -1
        self.assertEqual(self.client.post('/api/layout/compile', json={'layout': editor}).status_code, 400)

    def test_decimal_coordinates_rejected(self):
        editor = example()
        editor['draft']['items'][0]['bbox'][0] = 80.5
        response = self.client.post('/api/layout/compile', json={'layout': editor})
        self.assertEqual(response.status_code, 400)
        self.assertIn('整数', response.json['error'])
        editor = example()
        for card in editor['cards']:
            card['enabled'] = False
        self.assertEqual(self.client.post('/api/layout/compile', json={'layout': editor}).status_code, 400)

    def test_incomplete_drafts_are_saved_but_not_generated(self):
        editor = example()
        editor['draft']['summary']['caption'] = ''
        editor['draft']['items'][0]['caption'] = ''
        conv = self.client.post('/api/conversations', json={}).json
        response = self.client.patch('/api/conversations/' + conv['id'], json={'layout': editor})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['layout'], editor)
        self.assertEqual(self.client.post('/api/layout/compile', json={'layout': editor}).status_code, 400)

    def test_generation_compiles_server_side(self):
        editor = example()
        models = {key: {'path': str(ROOT / 'config.json'), 'exists': True} for key in ('dit', 'te', 'vae')}
        with patch.object(server, 'resolve', return_value=models):
            case = server.parameters({'prompt': 'forged client prompt', 'layout': editor})
        self.assertEqual(json.loads(case['prompt'])['items'][2]['text'], 'MOSS TEST')
        self.assertEqual(case['layout'], editor)

    def test_region_expansion_keeps_geometry_and_text(self):
        editor = example()
        original = copy.deepcopy(editor)
        with patch.object(server, 'llm', return_value='{"caption":"Large crisp dark navy lettering."}') as mock:
            response = self.client.post('/api/layout/expand', json={'layout': editor, 'index': 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock.call_args.args[0][0]['content'], server.prompts.REGION)
        self.assertEqual(editor, original)
        self.assertEqual(set(response.json), {'caption'})

    def test_te_rejects_invalid_toggle_and_active_switch(self):
        cfg = {'api_key': '', 'base_url': 'https://example.com', 'model': 'test', 'te_cpu_resident': False}
        with patch.object(server, 'config', return_value=cfg):
            self.assertEqual(self.client.post('/api/config', json={'te_cpu_resident': 'yes'}).status_code, 400)
            with patch.object(server, 'ACTIVE', 'a' * 32):
                self.assertEqual(self.client.post('/api/config', json={'te_cpu_resident': True}).status_code, 409)
                self.assertEqual(self.client.post('/api/te/release', json={}).status_code, 409)


if __name__ == '__main__':
    unittest.main()

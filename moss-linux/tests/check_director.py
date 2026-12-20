"""Offline regression checks for the director and its knowledge-base boundary."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
os.environ.update(MOSS_DATA=TEMP.name, MOSS_LIBRARY=str(ROOT / 'library'),
                  MOSS_MODELS=TEMP.name, MOSS_INPUT=TEMP.name)
sys.path.insert(0, str(ROOT))
import server
import story_compose


class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()
        self.story = '雨后的旧车站，故人已经离去，站台空无一人。'
        self.cid = self.client.post('/api/conversations', json={}).json['id']
        self.url = '/api/conversations/' + self.cid
        self.client.patch(self.url, json={'prompt': self.story})
        self.plan = dict(people=0, moment='after', empty_requested=True,
                         explicit_scale='auto', locks=['旧车站'])
        self.caption = 'An empty station platform shines in the rain.'
        self.calls = []
        self.cfg = dict(model='test', break_prompt='TEST_TAIL')
        for mock in (patch.object(server, 'config', return_value=self.cfg),
                     patch.object(server, 'api_credentials', return_value=('https://example.invalid/v1', 'mock')),
                     patch.object(server, 'llm', side_effect=self.reply),
                     patch.object(server.requests, 'post', side_effect=AssertionError('Offline only'))):
            mock.start()
            self.addCleanup(mock.stop)

    def reply(self, messages, as_json, **kwargs):
        self.calls.append(messages)
        if as_json:
            return json.dumps(self.plan)
        if isinstance(messages[-1]['content'], list):
            return 'A white feather.'
        return self.caption

    def expand(self, **options):
        body = dict(mode='story', conversation_id=self.cid, draft=self.story)
        body.update(options)
        response = self.client.post('/api/expand_stream', json=body, buffered=True)
        if response.is_json:
            return response.json
        events = [json.loads(line[6:]) for line in response.get_data(as_text=True).splitlines()
                  if line.startswith('data: ')]
        return events[-1]

    def test_commit_only_full_reply_at_same_revision(self):
        result = self.expand()
        self.assertEqual(result['route'], '事后空景')
        self.assertEqual(len(self.calls), 2)
        self.assertIn('光影建议', result['thought'])
        self.assertEqual(self.client.get(self.url).json['prompt'], self.story)
        update = dict(prompt=result['prompt'], story_revision=result['story_revision'])
        saved = self.client.patch(self.url, json=update).json
        self.assertEqual(saved['draft']['story'], self.story)
        self.assertTrue(server.is_final_caption(saved['prompt'], saved))
        self.assertEqual(self.client.patch(self.url, json=update).status_code, 409)

    def test_cast_before_scrubbing_and_local_only_terms(self):
        terms = dict(items=[dict(kind='character', key='hatsune_miku', slot=1),
                            dict(kind='lora', key='local-only.safetensors'),
                            dict(kind='artist', key='local-artist')], full_tags=True)
        with patch.object(server, 'resolve_lora', return_value=None):
            result = self.expand(draft='@01 在车站等车', instruction='保留一根羽毛', terms=terms)
        self.assertEqual(result['route'], '通用叙事')
        self.assertIn('hatsune miku', str(self.calls[0]))
        self.assertIn('保留一根羽毛', str(self.calls[0]))
        self.assertNotIn('local-only', str(self.calls))
        self.assertNotIn('local-artist', str(self.calls))
        data = json.loads(self.calls[-1][-1]['content'])
        self.assertIn('vocaloid', data['selected'][0]['details'])
        self.assertIn('aqua hair', data['selected'][0]['details'])
        self.assertTrue(self.calls[-1][0]['content'].endswith('TEST_TAIL'))

    def test_unknown_cast_and_missing_lettering(self):
        self.assertIn('error', self.expand(draft='@02 走过站台'))
        self.assertFalse(self.calls)
        self.plan['text'] = ['星河']
        self.assertIn('error', self.expand(draft='招牌上写着星河'))
        self.assertEqual(self.client.get(self.url).json['prompt'], self.story)

    def test_references_are_sequential(self):
        images = [dict(note='palette', b64='AA=='), dict(note='pose', b64='AQ==')]
        with patch.object(server, '_normalize_ref_images', return_value=images):
            result = self.expand(ref_images=images, web_search=True)
        self.assertEqual(result['vision_count'], 2)
        self.assertTrue(result['web_unavailable'])
        self.assertEqual(len(self.calls), 4)
        for call in self.calls[:2]:
            self.assertEqual(sum(x['type'] == 'image_url' for x in call[-1]['content']), 1)
        self.assertNotIn('image_url', str(self.calls[2:]))

    def test_scale_and_invalid_output(self):
        for scale, (_, prefix, _) in story_compose._SHOTS.items():
            self.plan['explicit_scale'] = scale
            self.plan['framing_fixed'] = True
            self.assertTrue(self.expand()['prompt'].startswith(prefix))
        self.caption = 'https://example.invalid/'
        self.assertIn('error', self.expand())
        self.assertNotIn('draft', self.client.get(self.url).json)

    def test_bundled_portrait_coverage(self):
        root = ROOT / 'library'
        rows = json.loads((root / 'characters_index.json').read_bytes())
        self.assertEqual(len(rows), 3757)
        self.assertEqual(len({r['thumb'] for r in rows}), len(rows))
        for row in rows:
            self.assertTrue(row['thumb'] and (root / row['thumb']).is_file())


if __name__ == '__main__':
    unittest.main()

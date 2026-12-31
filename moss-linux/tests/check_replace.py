"""Local edits should never enter the paid expansion path."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base))
temp = tempfile.TemporaryDirectory()
os.environ.update(MOSS_DATA=temp.name, MOSS_OUTPUT=temp.name+'/output',
                  MOSS_INPUT=temp.name+'/input', MOSS_LIBRARY=temp.name+'/library',
                  MOSS_MODELS=temp.name+'/models', MOSS_CONFIG=temp.name+'/cfg.json')
import server


class LocalEdit(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()
        self.cid = self.client.post('/api/conversations', json={'temporary': True}).json['id']
        self.url = '/api/conversations/' + self.cid
        block = patch.object(server.requests.sessions.Session, 'request', side_effect=AssertionError('network'))
        block.start()
        self.addCleanup(block.stop)

    def test_draft_and_conflicts(self):
        r = self.client.patch(self.url, json={'local_revision': 0, 'prompt': 'A red door.'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(server.is_final_caption('A red door.', r.json))
        for revision, prompt, status in [(0, 'A blue door.', 409), (1, ' ', 400), (1, 'x'*20001, 400)]:
            failed = self.client.patch(self.url, json={'local_revision': revision, 'prompt': prompt})
            self.assertEqual(failed.status_code, status)
        self.assertEqual(self.client.get(self.url).json, r.json)

    def test_old_album(self):
        path, work = server.conversation(self.cid)
        work.update(prompt='Blue.', draft={'caption': 'Blue.', 'story': 'Original.'})
        server.write(path, work)
        result = self.client.patch(self.url, json={'local_revision': 0, 'prompt': 'Green.',
            'terms': {'items': [dict(kind='character', key='second', slot=3, weight=1.2)]}})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json['draft'], {'caption':'Green.', 'story':'Original.'})
        item = result.json['terms']['items'][0]
        self.assertEqual((item['slot'], item['weight']), (3, 1.2))

    def test_removed_mode(self):
        for mode in ('story', 'replace'):
            r = self.client.post('/api/expand_stream', json={'mode':mode, 'conversation_id':self.cid})
            self.assertEqual(r.status_code, 400)
        r = self.client.patch(self.url, json={'story_revision':0, 'prompt':'Outdated.'})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.get(self.url).json['revision'], 0)

    def test_names_match(self):
        record = dict(kind='character', key='alice', trigger='Alice_Snow, blue_hat',
                      copyright='Cold_Night', slug='alice', name_zh='艾丽丝')
        with patch.dict(server.knowledge.index('character'), alice=record):
            card = self.client.get('/api/kb/browse?kind=character&q=alice').json['items'][0]
            terms = {'items':[dict(kind='character', key='alice')]}
            label = self.client.post('/api/kb/preview', json={'terms':terms}).json['labels'][0]
            self.assertEqual(card['identity'], dict(text='Alice Snow', work='Cold Night'))
            self.assertEqual(label['identity'], card['identity'])


if __name__ == '__main__':
    unittest.main()

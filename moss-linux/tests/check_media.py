import importlib.util
import io
import json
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
spec = importlib.util.spec_from_file_location('media_service', ROOT / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class MediaChecks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.data = Path(self.folder.name)
        for name in ('renders', 'conversations', 'jobs', 'prefill'):
            (self.data / name).mkdir()
        self.addCleanup(patch.stopall)
        patch.object(server, 'DATA', self.data).start()
        self.client = server.app.test_client()
        self.first = self.client.post('/api/conversations', json={'title': 'First'}).json['id']
        self.second = self.client.post('/api/conversations', json={'title': 'Second'}).json['id']
        for number in range(25):
            jid = f'{number:032x}'
            Image.new('RGB', (640, 480), 'blue').save(self.data / 'renders' / (jid + '.png'))
            os.utime(self.data / 'renders' / (jid + '.png'), (number + 1, number + 1))
            server.write(self.data / 'renders' / (jid + '.json'), {'job': jid,
                'conversation_id': self.first if number < 13 else self.second,
                'case': {'prompt': 'A blue cup', 'seed': number, 'width': 640, 'height': 480}, 'conditioning': 'shared'})
        (self.data / 'prefill/shared.pt').write_bytes(b'shared conditioning')

    def test_pagination_is_fixed_at_twelve_and_lightweight(self):
        pages = [self.client.get(f'/api/gallery?page={page}').json for page in (1, 2, 3)]
        self.assertEqual([len(page['items']) for page in pages], [12, 12, 1])
        self.assertEqual(pages[0]['total'], 25)
        self.assertEqual(pages[0]['page_size'], 12)
        self.assertNotIn('case', pages[0]['items'][0])
        self.assertEqual(len({item['id'] for page in pages for item in page['items']}), 25)
        self.assertEqual(self.client.get('/api/gallery?page=0').status_code, 400)
        self.assertEqual(self.client.get('/api/gallery?page=99').json['page'], 3)

    def test_scope_and_detail_and_thumbnail(self):
        page = self.client.get('/api/gallery?conversation_id=' + self.first).json
        self.assertEqual(page['total'], 13)
        item = page['items'][0]
        detail = self.client.get('/api/gallery/' + item['id']).json
        self.assertEqual(detail['case']['prompt'], 'A blue cup')
        with self.client.get('/api/gallery/' + item['id'] + '/thumbnail') as response:
            self.assertEqual(response.mimetype, 'image/webp')
            image = Image.open(io.BytesIO(response.data))
            self.assertEqual(image.size, (320, 240))

    def test_image_trash_restore_keeps_references_and_shared_conditioning(self):
        jid = '0' * 32
        self.assertEqual(self.client.delete('/api/gallery/' + jid).status_code, 200)
        self.assertEqual(self.client.get('/api/gallery').json['total'], 24)
        self.assertEqual(self.client.get('/api/gallery?trash=1').json['total'], 1)
        with self.client.get('/api/images/renders/' + jid + '.png') as response:
            self.assertEqual(response.status_code, 200)
        self.assertTrue((self.data / 'prefill/shared.pt').is_file())
        self.client.patch('/api/gallery/' + jid, json={'restore': True})
        self.assertEqual(self.client.get('/api/gallery').json['total'], 25)

    def test_work_trash_and_restore_preserve_individual_trash(self):
        self.client.delete('/api/gallery/' + '0' * 32)
        works = self.client.get('/api/works').json
        self.assertEqual(len(works['items']), 2)
        self.client.delete('/api/works/' + self.first)
        self.assertEqual(self.client.get('/api/gallery').json['total'], 12)
        self.assertEqual(self.client.get('/api/works').json['total'], 1)
        self.assertEqual(self.client.get('/api/works?trash=1').json['total'], 1)
        self.assertEqual(self.client.get('/api/conversations/' + self.first).status_code, 400)
        self.assertEqual(self.client.patch('/api/gallery/' + '0' * 32, json={'restore': True}).status_code, 409)
        self.client.patch('/api/works/' + self.first, json={'restore': True})
        self.assertEqual(self.client.get('/api/gallery').json['total'], 24)
        self.client.patch('/api/works/' + self.first, json={'title': 'Renamed'})
        self.assertEqual(self.client.get('/api/conversations/' + self.first).json['title'], 'Renamed')

    def test_work_pagination_and_running_guard(self):
        for index in range(12):
            self.client.post('/api/conversations', json={'title': str(index)})
        self.assertEqual(len(self.client.get('/api/works').json['items']), 12)
        jid = 'f' * 32
        server.write(self.data / 'jobs' / (jid + '.json'), {'conversation_id': self.first})
        with patch.object(server, 'ACTIVE', jid):
            self.assertEqual(self.client.delete('/api/works/' + self.first).status_code, 409)

    def test_empty_trash_requires_confirmation_and_idle(self):
        self.client.delete('/api/works/' + self.first)
        endpoint = '/api/works/trash/empty'
        self.assertEqual(self.client.post(endpoint, json={}).status_code, 400)
        self.assertEqual(self.client.post(endpoint, json={'confirm': 'true'}).status_code, 400)
        with patch.object(server, 'ACTIVE', 'f' * 32):
            self.assertEqual(self.client.post(endpoint, json={'confirm': True}).status_code, 409)
        self.assertTrue((self.data / 'conversations' / (self.first + '.json')).exists())

    def test_empty_trash_removes_files_but_preserves_shared_and_live_data(self):
        jid = '0' * 32
        self.client.get('/api/gallery/' + jid + '/thumbnail').close()
        server.write(self.data / 'jobs' / (jid + '.json'), {'conversation_id': self.first})
        for suffix in ('.case.json', '.log'):
            (self.data / 'jobs' / (jid + suffix)).write_text('{}', encoding='utf-8')
        self.client.delete('/api/works/' + self.first)
        response = self.client.post('/api/works/trash/empty', json={'confirm': True})
        self.assertEqual(response.json, {'ok': True, 'works': 1, 'images': 13})
        self.assertFalse((self.data / 'conversations' / (self.first + '.json')).exists())
        self.assertFalse((self.data / 'renders' / (jid + '.png')).exists())
        self.assertFalse((self.data / 'thumbnails' / (jid + '.webp')).exists())
        self.assertEqual(list((self.data / 'jobs').iterdir()), [])
        self.assertTrue((self.data / 'prefill/shared.pt').exists())
        self.assertEqual(self.client.get('/api/gallery').json['total'], 12)
        self.assertEqual(self.client.get('/api/works?trash=1').json['total'], 0)
        self.assertEqual(self.client.patch('/api/works/' + self.first, json={'restore': True}).status_code, 400)
        self.assertEqual(self.client.post('/api/works/trash/empty', json={'confirm': True}).json['works'], 0)

    def test_empty_trash_protects_referenced_images_before_deleting_anything(self):
        jid = '0' * 32
        self.client.delete('/api/works/' + self.first)
        self.client.patch('/api/conversations/' + self.second,
                          json={'reference': {'folder': 'renders', 'name': jid + '.png'}})
        endpoint = '/api/works/trash/empty'
        self.assertEqual(self.client.post(endpoint, json={'confirm': True}).status_code, 400)
        self.assertTrue((self.data / 'renders' / (jid + '.png')).exists())
        self.client.patch('/api/conversations/' + self.second, json={'reference': None})
        target = self.data / 'renders' / (f'{24:032x}' + '.json')
        metadata = server.read(target)
        metadata['case']['source'] = '/data/renders/' + jid + '.png'
        server.write(target, metadata)
        self.assertEqual(self.client.post(endpoint, json={'confirm': True}).status_code, 400)
        self.assertTrue((self.data / 'conversations' / (self.first + '.json')).exists())

    def test_empty_trash_covers_all_pages(self):
        self.client.delete('/api/works/' + self.first)
        for index in range(13):
            cid = self.client.post('/api/conversations', json={'title': str(index)}).json['id']
            self.client.delete('/api/works/' + cid)
        self.assertEqual(self.client.get('/api/works?trash=1').json['pages'], 2)
        self.assertEqual(self.client.post('/api/works/trash/empty', json={'confirm': True}).json['works'], 14)
        self.assertEqual(self.client.get('/api/works').json['total'], 1)

    def test_empty_trash_preflights_invalid_ids(self):
        self.client.delete('/api/works/' + self.first)
        server.write(self.data / 'conversations/invalid.json', {'trashed_at': 1})
        self.assertEqual(self.client.post('/api/works/trash/empty', json={'confirm': True}).status_code, 400)
        self.assertTrue((self.data / 'conversations' / (self.first + '.json')).exists())
        self.assertEqual(len(list((self.data / 'renders').glob('*.png'))), 25)


if __name__ == '__main__':
    unittest.main()

import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
os.environ['MOSS_DATA'] = TEMP.name
os.environ['MOSS_OUTPUT'] = TEMP.name
spec = importlib.util.spec_from_file_location('media_service', ROOT / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class MediaChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = server.app.test_client()
        cls.first = cls.client.post('/api/conversations', json={'title': 'First'}).json['id']
        cls.second = cls.client.post('/api/conversations', json={'title': 'Second'}).json['id']
        for number in range(25):
            jid = f'{number:032x}'
            Image.new('RGB', (640, 480), 'blue').save(server.OUTPUT / 'renders' / (jid + '.png'))
            os.utime(server.OUTPUT / 'renders' / (jid + '.png'), (number + 1, number + 1))
            server.write(server.OUTPUT / 'renders' / (jid + '.json'), {'job': jid,
                'conversation_id': cls.first if number < 13 else cls.second,
                'case': {'prompt': 'A blue cup', 'seed': number, 'width': 640, 'height': 480}, 'conditioning': 'shared'})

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

    def test_work_pagination_and_rename(self):
        for index in range(12):
            self.client.post('/api/conversations', json={'title': str(index)})
        self.assertEqual(len(self.client.get('/api/works').json['items']), 12)
        self.assertEqual(len(self.client.get('/api/works?page=2').json['items']), 2)
        self.client.patch('/api/works/' + self.first, json={'title': 'Renamed'})
        self.assertEqual(self.client.get('/api/conversations/' + self.first).json['title'], 'Renamed')


if __name__ == '__main__':
    unittest.main()

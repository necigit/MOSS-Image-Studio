import importlib.util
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
spec = importlib.util.spec_from_file_location('knowledge_server', ROOT / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
knowledge = server.knowledge


class KnowledgeChecks(unittest.TestCase):
    def test_versions_preserve_lookup(self):
        parent = 'anby_demara'
        variant = parent+'_(silver_soldier)'
        records = {k:dict(key=k,slug=k,kind='character',copyright='zzz',count=i)
                   for i,k in enumerate((parent,variant))}
        with patch.object(knowledge,'index',return_value=records):
            page = knowledge.browse('character')
            self.assertEqual(page['total'],1)
            self.assertEqual(page['items'][0]['versions'][0]['key'],variant)
            self.assertEqual(knowledge.browse('character',variant)['items'][0]['key'],variant)
            self.assertNotIn('versions',records[parent])

    def setUp(self):
        self.library = tempfile.TemporaryDirectory()
        self.root = Path(self.library.name)
        self.location = patch.object(knowledge, 'ROOT', self.root)
        self.location.start()
        characters = [{'slug': f'hero_{number:02}', 'trigger': f'hero {number}', 'name_zh': f'角色{number}',
                       'copyright': 'test_series', 'tags': ['1girl', 'solo', 'blue hair', 'green eyes'],
                       'gender': 'female', 'count': number} for number in range(25)]
        for filename, value in [('characters_index.json', characters),
                                ('artists_index.json', [{'slug': 'foo_(bar)', 'trigger': 'foo (bar)'}]),
                                ('artists_index_legacy.json', [{'slug': 'foo_(bar)', 'trigger': 'outdated'}, {'slug': 'legacy'}]),
                                ('visual_styles_index.json', [{'tag': 'cel_shading', 'name_zh': '赛璐璐'}])]:
            (self.root / filename).write_text(json.dumps(value), encoding='utf-8')
        knowledge.index.cache_clear()
        self.client = server.app.test_client()

    def tearDown(self):
        knowledge.index.cache_clear()
        self.location.stop()
        self.library.cleanup()

    def test_paged_browse_and_search(self):
        first = self.client.get('/api/kb/browse?kind=character').json
        self.assertEqual(first['total'], 25)
        self.assertEqual(first['page_size'], 12)
        self.assertEqual(len(first['items']), 12)
        self.assertEqual(len(self.client.get('/api/kb/browse?kind=character&page=3').json['items']), 1)
        self.assertEqual(self.client.get('/api/kb/browse?kind=character&q=角色24').json['total'], 1)
        self.assertEqual(self.client.get('/api/kb/browse?kind=character&gender=male').json['total'], 0)
        self.assertEqual(self.client.get('/api/kb/browse?kind=lora').status_code, 400)
        self.assertEqual(len(knowledge.index('artist')), 2)
        self.assertEqual(knowledge.index('artist')['foo_(bar)']['trigger'], 'foo (bar)')

    def test_character_filters_preserve_series_and_search(self):
        path = self.root / 'characters_index.json'
        rows = json.loads(path.read_text(encoding='utf-8'))
        rows[0].update(gender='male', family='other_series')
        rows[1].update(gender='male')
        rows[2].update(family='other_series')
        path.write_text(json.dumps(rows), encoding='utf-8')
        url = '/api/kb/browse'
        filters = dict(kind='character', gender='male', series_exact='test_series', q='hero')
        result = self.client.get(url, query_string=filters).json
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['key'], 'hero_01')
        filters.update(gender='female', series_exact='other_series')
        self.assertEqual(self.client.get(url, query_string=filters).json['items'][0]['key'], 'hero_02')
        filters['q'] = 'not a match'
        self.assertEqual(self.client.get(url, query_string=filters).json['total'], 0)

    def test_semantic_priority_not_fake_token_weights(self):
        state = {'items': [{'kind': 'artist', 'key': 'foo_(bar)', 'weight': 1.8},
                           {'kind': 'character', 'key': 'hero_24', 'weight': 0.4},
                           {'kind': 'term', 'key': 'watercolor', 'weight': 0}]}
        prompt = knowledge.compose('A peaceful portrait.', state)
        self.assertIn('@foo (bar)', prompt)
        self.assertIn('Strong visual emphasis', prompt)
        self.assertIn('Subtle visual presence', prompt)
        self.assertNotIn('blue hair', prompt)
        self.assertIn('test series', prompt)
        self.assertNotIn('watercolor', prompt)
        self.assertNotIn(':1.8)', prompt)
        self.assertNotIn('1.8::', prompt)
        self.assertNotIn('1girl', prompt)
        self.assertEqual(knowledge.compose('Original', dict(state, enabled=False)), 'Original')
        self.assertIn('NOT token multipliers', knowledge.context(state))
        self.assertIn('test series', knowledge.compose('Portrait', dict(state, include_work=False)))
        full = knowledge.compose('Portrait', dict(state, full_tags=True))
        self.assertIn('test series, 1girl, blue hair, green eyes', full)
        self.assertNotIn('solo', full)

    def test_bundled_portraits(self):
        library = ROOT / 'library'
        rows = json.loads((library / 'characters_index.json').read_bytes())
        self.assertEqual(len(rows), len({r['slug'] for r in rows}))
        for row in rows:
            self.assertTrue(row['copyright'])
            self.assertNotIn('solo', [t.strip().casefold() for t in row['tags']])
            if not row.get('thumb'):
                continue
            thumb = (library / row['thumb']).resolve()
            self.assertTrue(thumb.is_relative_to(library.resolve()) and thumb.is_file())
            with Image.open(thumb) as im:
                self.assertEqual(im.format, 'WEBP')
                self.assertFalse(im.getexif())

    def test_invalid_state_and_thumbnail_traversal(self):
        for value in ({'items': 'wrong'}, {'items': [{'kind': 'lora', 'key': 'wrong', 'weight': -4.1}]},
                      {'items': [{'kind': 'term', 'key': 'bad', 'weight': float('nan')}]},
                      {'items': [{'kind': 'term', 'key': 'bad', 'weight': 3}]}):
            with self.assertRaises(ValueError):
                knowledge.validate(value)
        Image.new('RGB', (32, 32)).save(self.root / 'valid.webp')
        with self.client.get('/api/kb/thumb?p=valid.webp') as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/api/kb/thumb?p=../private.webp').status_code, 400)
        self.assertEqual(self.client.get('/api/kb/thumb?p=characters_index.json').status_code, 400)

    def test_restore_only_active_characters(self):
        terms = dict(items=[dict(kind='character', key='hero_01', slot=3),
                            dict(kind='character', key='hero_02', weight=0),
                            dict(kind='artist', key='foo_(bar)')], full_tags=True)
        refs = knowledge.describe(terms)
        original = 'A sign reads "Hero 1". Hero 10 waves.'
        caption = knowledge.keep_identities(original, refs)
        self.assertEqual(caption, original + ' Featuring hero 1 from test series.')
        self.assertEqual(knowledge.keep_identities(caption, refs), caption)
        self.assertEqual(knowledge.keep_identities(original, knowledge.describe(dict(terms, enabled=False))), original)
        self.assertEqual(knowledge.keep_identities('  ', refs), '  ')
        self.assertEqual(server.local_caption('Hero 1 waves.', terms),
                         '@foo (bar)\n\nHero 1 (test series) waves.')
        self.assertEqual(server.local_caption(server.topic_albums.MARKER, terms),
                         '@foo (bar)\n\n' + server.topic_albums.MARKER)

    def test_series_and_namesakes(self):
        refs = [dict(kind='character', text='Alex (East)', work='East'),
                dict(kind='character', text='Alex', work='West')]
        caption = knowledge.keep_identities('Two travelers.', refs)
        self.assertEqual(caption, 'Two travelers. Featuring Alex from East, Alex from West.')
        self.assertEqual(knowledge.keep_identities(caption, refs), caption)
        named = 'Alex (East) greets Alex from West.'
        self.assertEqual(knowledge.keep_identities(named, refs), named)
        self.assertEqual(knowledge.keep_identities('Alex from EAST waves.', refs[:1]), 'Alex from EAST waves.')

    def test_state_saved_and_used_in_expansion(self):
        conv = self.client.post('/api/conversations', json={}).json
        terms = {'items': [{'kind': 'character', 'key': 'hero_24', 'weight': 1.8}], 'full_tags': True}
        response = self.client.patch('/api/conversations/' + conv['id'], json={'terms': terms})
        self.assertEqual(response.status_code, 200)
        with patch.object(server, 'config', return_value={'model': 'deepseek-flash'}), \
                patch.object(server, 'api_credentials', return_value=('https://example.com', 'test')), \
                patch.object(server.requests, 'post') as model:
            model.return_value.__enter__.return_value = model.return_value
            model.return_value.ok = True
            model.return_value.iter_lines.return_value = [
                b'data: {"choices":[{"delta":{"content":"A hero."},"finish_reason":"stop"}]}',
                b'data: [DONE]']
            response = self.client.post('/api/expand_stream', json={
                'conversation_id': conv['id'], 'draft': '@01挥手'}, buffered=True)
        self.assertEqual(response.status_code, 200)
        material = str(model.call_args.kwargs['json']['messages'])
        self.assertIn('hero 24', material)
        self.assertIn('blue hair', material)
        self.assertIn('strong', material)
        self.assertIn('hero 24挥手', material)
        self.assertIn(server._CAST_RULE, model.call_args.kwargs['json']['messages'][0]['content'])
        event = json.loads(response.get_data(as_text=True).strip().splitlines()[-1][5:])
        self.assertEqual(event['prompt'], 'A hero. Featuring hero 24 from test series.')
        work = self.client.get('/api/conversations/' + conv['id']).json
        self.assertEqual(work['draft']['caption'], event['prompt'])
        preview = self.client.post('/api/kb/preview', json=dict(
            conversation_id=conv['id'], terms=terms, prompt=event['prompt'])).json
        self.assertEqual(preview['prompt'], event['prompt'])
        paths = {key: {'exists': True, 'path': 'test'} for key in ('te', 'dit', 'vae')}
        with patch.object(server, 'resolve', return_value=paths):
            case = server.parameters(dict(prompt=event['prompt'], terms=terms), work)
        self.assertEqual(case['prompt'], event['prompt'])

    def test_edit_slots_and_name_rule(self):
        terms = dict(items=[dict(kind='character', key='hero_08', slot=5)])
        with patch.object(server, 'config', return_value=dict(model='deepseek-flash')), \
                patch.object(server, 'api_credentials', return_value=('https://example.invalid', 'mock')), \
                patch.object(server.requests, 'post') as model:
            model.return_value.__enter__.return_value = model.return_value
            model.return_value.ok = True
            model.return_value.iter_lines.return_value = [
                b'data: {"choices":[{"delta":{"content":"Hero 8 waves."},"finish_reason":"stop"}]}',
                b'data: [DONE]']
            response = self.client.post('/api/expand_stream', json=dict(
                mode='edit', draft='A station.', instruction='@05挥手', terms=terms), buffered=True)
        messages = model.call_args.kwargs['json']['messages']
        self.assertIn('hero 8挥手', messages[-1]['content'])
        final = json.loads(response.get_data(as_text=True).strip().splitlines()[-1][5:])
        self.assertEqual(final['prompt'], 'Hero 8 (test series) waves.')
        unselected = server._stream_expand_messages('custom', 'A rider.', '', [], '')
        self.assertNotIn(server._CAST_RULE, unselected[0]['content'])

    def test_generation_composition_and_reload_metadata(self):
        terms = {'items': [{'kind': 'artist', 'key': 'foo_(bar)', 'weight': 1.6}]}
        paths = {key: {'exists': True, 'path': 'test'} for key in ('te', 'dit', 'vae')}
        with patch.object(server, 'resolve', return_value=paths):
            case = server.parameters({'prompt': 'Portrait', 'terms': terms})
        self.assertEqual(case['base_prompt'], 'Portrait')
        self.assertIn('@foo (bar)', case['prompt'])
        self.assertEqual(case['terms']['items'], terms['items'])
        response = self.client.post('/api/kb/preview', json={'prompt': 'Portrait', 'terms': terms})
        self.assertEqual(response.json['prompt'], case['prompt'])


if __name__ == '__main__':
    unittest.main()

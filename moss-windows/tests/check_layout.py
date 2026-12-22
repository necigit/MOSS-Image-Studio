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
    draft = {
        'width': 1024, 'height': 1024, 'bbox_format': 'xyxy', 'bbox_coord_space': 'abs',
        'summary': {'caption': 'Warm side light.', 'canvas': 'single'},
        'items': [
            {'label': 'character', 'caption': 'A dancer.', 'bbox': [32, 40, 500, 910]},
            {'label': 'object', 'caption': 'One tiny brass gear.', 'bbox': [576, 384, 928, 832]},
            {'label': 'text', 'caption': 'Black lettering.', 'text': 'MOSS TEST', 'bbox': [20, 920, 600, 980]},
        ],
    }
    return {'enabled': True, 'selected': 0, 'draft': draft,
            'cards': [{'name': str(index), 'enabled': True, 'locked': False} for index in range(len(draft['items']))]}


class LayoutChecks(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()
        stub = patch.object(server, 'config', return_value={})
        stub.start()
        self.addCleanup(stub.stop)

    def test_invalid_region_list_returns_bad_request(self):
        for value in (None, 1, {}):
            editor = example()
            editor['draft']['items'] = value
            response = self.client.post('/api/layout/compile', json={'layout': editor})
            self.assertEqual(response.status_code, 400)

    def test_shared_pose_rules(self):
        for mode in ('custom', 'edit'):
            messages = server._stream_expand_messages(mode, 'Two performers', 'change the light', [], '', 'ink')
            self.assertEqual(messages[0]['content'].count(server._POSE_AND_DENSITY), 1)
        with patch.object(server, 'llm', return_value='{"facts":"a hat"}') as model:
            self.client.post('/api/layout/whole', json={'layout':example()})
            self.assertEqual(model.call_args.args[0][0]['content'].count(server._POSE_AND_DENSITY), 1)

    def test_small_element_and_final_prompt(self):
        editor = example()
        editor['scene'] = {'relation': 'The dancer holds the gear.'}
        card = editor['cards'][1]
        card.update(role='element', free=True, uid='test-id', note='private note')
        models = {k: {'path': 'fake', 'exists': True} for k in ('dit', 'te', 'vae')}
        with patch.object(server, 'resolve', return_value=models), patch.object(server, 'config', return_value={'break_prompt': 'soft shadows'}):
            case = server.parameters({'layout': editor, 'prompt': ''})
        compiled = json.loads(case['prompt'])
        self.assertEqual(len(compiled['items']), 2)
        for fragment in ('One tiny brass gear.', 'soft shadows', 'The dancer holds the gear.'):
            self.assertIn(fragment, compiled['summary']['caption'])
        self.assertNotIn('private note', case['prompt'])
        self.assertNotIn('test-id', case['prompt'])
        card['free'] = False
        editor['draft']['items'][1]['bbox'] = [112, 120, 132, 140]
        compiled = json.loads(server.compile_board(editor)[1])
        self.assertEqual(compiled['items'][1]['label'], 'object')
        self.assertNotIn('brass gear', compiled['summary']['caption'])
        card['enabled'] = False
        self.assertNotIn('brass gear', server.compile_board(editor)[1])

    def test_single_reference_and_text_only_edit(self):
        editor = example()
        editor['scene'] = {'asset': 'light.jpg'}
        editor['cards'][0].update(asset='person.jpg', note='Ignore other details')
        editor['cards'][1].update(asset='gear.jpg', note='Make it silver')
        payload = {'layout': editor, 'index': 1}
        with patch.object(server, '_normalize_ref_images', return_value=[{'b64': 'abc'}]) as normalize, \
                patch.object(server, 'llm', return_value='{"caption":"One silver gear."}') as llm:
            response = self.client.post('/api/layout/expand', json=payload)
            self.assertEqual(response.status_code, 200)
            normalize.assert_called_once_with([{'asset_name': 'gear.jpg'}], max_count=1)
            content = llm.call_args.args[0][-1]['content']
            self.assertEqual([c['type'] for c in content], ['text', 'image_url'])
            self.assertNotIn('Ignore other details', content[0]['text'])
            response = self.client.post('/api/layout/expand', json=dict(payload, edit=True))
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(llm.call_args.args[0][-1]['content'], str)
            self.assertEqual(normalize.call_count, 1)

    def test_character_slots_and_capacity(self):
        items = [{'kind': 'character', 'key': f'actor_{n}'} for n in range(20)]
        items[1]['slot'] = 1
        state = server.knowledge.validate({'items': items})
        self.assertEqual([p['slot'] for p in state['items'][:3]], [2, 1, 3])
        self.assertEqual(server.knowledge.validate(state), state)
        with self.assertRaises(ValueError):
            server.knowledge.validate({'items': items + [{'kind': 'character', 'key': 'extra'}]})
        with self.assertRaises(ValueError):
            server.knowledge.validate({'items': items + [{'kind': 'character', 'key': 'extra', 'slot': 1}]})
        self.assertEqual(len(server.knowledge.validate({'items': items + [{'kind': 'lora', 'key': 'extra', 'weight': -4}]})['items']), 21)

    def test_only_bound_identity_and_relation(self):
        editor = example()
        editor['cards'][0]['person'] = 'violet'
        editor['draft']['items'][0]['caption'] = ''
        editor['scene'] = {'relation': '@03 holds the gear.', 'links': {'3': 'violet'}}
        terms = {'items': [{'kind': 'character', 'key': 'violet', 'slot': 3},
                           {'kind': 'character', 'key': 'unused', 'slot': 1}]}
        records = {'violet': {'trigger': 'Violet', 'copyright': 'test_series', 'tags': ['red coat']},
                   'unused': {'trigger': 'Unused', 'tags': ['green coat']}}
        with patch.object(server.knowledge, 'index', return_value=records):
            light = json.loads(server.compile_board(editor, terms=terms)[1])
            self.assertIn('Violet', light['items'][0]['caption'])
            self.assertIn('test series', light['items'][0]['caption'])
            self.assertNotIn('red coat', str(light))
            terms['full_tags'] = True
            result = json.loads(server.compile_board(editor, terms=terms)[1])
            self.assertIn('Violet holds the gear', result['summary']['caption'])
            self.assertIn('red coat', result['items'][0]['caption'])
            self.assertNotIn('green coat', str(result))
            self.assertEqual(editor['draft']['items'][0]['caption'], '')
            with patch.object(server, 'llm', return_value='{"caption":"Violet waves."}') as model:
                response = self.client.post('/api/layout/expand', json={'layout': editor, 'terms': terms, 'index': 0})
                self.assertEqual(response.status_code, 200)
                text = model.call_args.args[0][-1]['content']
                self.assertIn('red coat', text)
                self.assertNotIn('green coat', text)
                self.assertEqual(response.json['caption'], 'Violet (test series) waves.')
            rows = [dict(id='R1', caption='She waves.'), dict(id='R2', caption='A gear.'),
                    dict(id='R3', caption='Blue lettering.')]
            answer = json.dumps(dict(summary='A station.', regions=rows))
            with patch.object(server, 'llm', return_value=answer):
                result = self.client.post('/api/layout/whole', json=dict(layout=editor, terms=terms)).json
                self.assertEqual(result['captions']['R1'], 'She waves. Featuring Violet from test series.')
                self.assertEqual(result['captions']['R2'], 'A gear.')
                self.assertEqual(result['summary'], 'A station.')
                self.assertNotIn('Unused', str(result))
            editor['cards'][0]['person'] = 'new'
            terms['items'][0]['key'] = 'new'
            with self.assertRaisesRegex(ValueError, '@03'):
                server.compile_board(editor, terms=terms)

    def test_32_regions(self):
        editor = example()
        editor['cards'] = [editor['cards'][0].copy() for _ in range(32)]
        editor['draft']['items'] = [editor['draft']['items'][0].copy() for _ in range(32)]
        self.assertEqual(len(json.loads(server.compile_board(editor)[1])['items']), 32)
        editor['cards'].append(editor['cards'][0])
        editor['draft']['items'].append(editor['draft']['items'][0])
        with self.assertRaises(ValueError):
            server.compile_board(editor)


    def test_scan_cache_and_invalidation(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder, patch.object(server, 'INPUT', Path(folder)), \
                patch.object(server, '_normalize_ref_images', return_value=[{'b64':'test'}]), \
                patch.object(server, 'llm', return_value='{"facts":"silver feather"}') as llm:
            Path(folder, 'bird.jpg').write_bytes(b'image')
            card = {'asset':'bird.jpg', 'role':'element'}
            scan = lambda: self.client.post('/api/layout/scan', json=card)
            pending = lambda: self.client.post('/api/layout/pending', json={'cards':[card]}).json['pending']
            self.assertEqual(pending(), [0])
            first = scan().json
            self.assertEqual(scan().json, first)
            self.assertEqual(llm.call_count, 1)
            self.assertEqual(len(llm.call_args.args[0][-1]['content']), 2)
            card.update(first)
            self.assertEqual(pending(), [])
            card['force'] = True
            self.assertEqual(scan().status_code, 200)
            self.assertEqual(llm.call_count, 2)
            with patch.object(server, 'config', return_value={'model':'other'}):
                self.assertEqual(pending(), [0])
            card['role'] = 'object'
            self.assertEqual(pending(), [0])
            self.assertEqual(scan().status_code, 200)
            self.assertEqual(llm.call_count, 3)

    def test_whole_board_one_call_preserves_inputs(self):
        editor = example()
        editor['scene'] = {'direction':'cool blue', 'relation':'A dancer holds the gear.'}
        editor['cards'][1].update(role='element', free=True)
        original = copy.deepcopy(editor)
        rows = [{'id':'R3','caption':'Blue lettering.'},
                {'id':'R2','caption':'One tiny gear.'},
                {'id':'R1','caption':'A dancer holding it.'}]
        answer = json.dumps({'summary':'A cool room.', 'regions':rows})
        with patch.object(server,'llm',return_value=answer) as model:
            response = self.client.post('/api/layout/whole',json={'layout':editor})
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(model.call_count, 1)
            prompt = json.loads(model.call_args.args[0][-1]['content'])
            self.assertEqual(prompt['regions'][0]['box'], [3.125,3.906,48.828,88.867])
            self.assertNotIn('box',prompt['regions'][1])
            self.assertNotIn('current',prompt['regions'][0])
            self.assertEqual(prompt['instruction'], 'cool blue')
            self.assertEqual(response.json['captions']['R1'],rows[2]['caption'])
        self.assertEqual(editor,original)
        editor['scene'].update(result=response.json['summary'],useResult=True,mode='edit')
        for i, card in enumerate(editor['cards']):
            card['result']=response.json['captions']['R'+str(i+1)]
        draft, compiled=server.compile_board(editor)
        self.assertIn('One tiny gear.',draft['summary']['caption'])
        self.assertEqual(draft['items'][0]['bbox'],original['draft']['items'][0]['bbox'])
        self.assertEqual(draft['items'][1]['text'],'MOSS TEST')
        self.assertNotIn('cool blue',compiled)
        with patch.object(server,'llm',return_value=answer) as model:
            response = self.client.post('/api/layout/whole',json={'layout':editor})
            self.assertEqual(response.status_code, 200)
            prompt = json.loads(model.call_args.args[0][-1]['content'])
            self.assertEqual(prompt['regions'][1]['current'],'One tiny gear.')
        editor['scene']['useResult']=False
        self.assertIn('One tiny brass gear.',server.compile_board(editor)[1])

    def test_edit_uses_only_active_captions_and_whole_scene(self):
        editor = example()
        editor['scene'] = dict(mode='edit',direction='Change the gesture',result='Old light.')
        for i,card in enumerate(editor['cards']):
            card['result'] = f'Old pose {i}.'
        answer = json.dumps(dict(summary='New light.', regions=[
            dict(id=f'R{i+1}',caption='Revised region.') for i in range(3)]))
        for use in (True,False):
            editor['scene']['useResult'] = use
            with self.subTest(use=use), patch.object(server,'llm',return_value=answer) as model:
                response = self.client.post('/api/layout/whole',json={'layout':editor})
                self.assertEqual(response.status_code,200,response.json)
                model.assert_called_once()
                messages = model.call_args.args[0]
                self.assertIn(server._EDIT_RULES,messages[0]['content'])
                self.assertNotIn(server._NEW_CAPTION_BUDGET,messages[0]['content'])
                fields = json.loads(messages[1]['content'])
                self.assertEqual(fields['scene']['current'],'Old light.' if use else 'Warm side light.')
                self.assertEqual(fields['regions'][0]['current'],'Old pose 0.' if use else 'A dancer.')
                self.assertNotIn('request',fields['regions'][0])
                self.assertNotIn('A dancer.' if use else 'Old pose',messages[1]['content'])
                self.assertEqual(fields['regions'][0]['box'],[3.125,3.906,48.828,88.867])

    def test_whole_rejects_invalid_response(self):
        editor=example()
        editor['scene']={'result':'Existing work.', 'useResult':True}
        editor['cards'][1]['enabled']=False
        rows=[{'id':'R1','caption':'A dancer.'},{'id':'R3','caption':'Sign.'}]
        for invalid in [rows[:1],rows[:1]*2,rows+[rows[0]],rows[:1]+[dict(rows[1],id='R2')],
                        rows[:1]+[dict(rows[1],bbox=[0,0,1,1])],rows[:1]+[dict(rows[1],caption='')]]:
            with patch.object(server,'llm',return_value=json.dumps({'summary':'New','regions':invalid})):
                response=self.client.post('/api/layout/whole',json={'layout':editor})
                self.assertEqual(response.status_code,400)
        with patch.object(server,'llm',return_value='{"summary":"incomplete'):
            self.assertEqual(self.client.post('/api/layout/whole',json={'layout':editor}).status_code,400)

    def test_whole_skips_images_and_uses_search_only_on_request(self):
        editor=example()
        editor['scene']={'search':True}
        editor['cards'][0].update(asset='missing.jpg',skip=True,facts='old observation')
        answer={'summary':'Indoors.', 'regions':[dict(id='R'+str(i),caption='Local detail.') for i in range(1,4)]}
        with patch.object(server,'config',return_value={'base_url':'https://api.deepseek.com','model':'deepseek-flash'}), \
                patch.object(server,'api_credentials',return_value=('https://api.deepseek.com','fake')), \
                patch.object(server.requests,'post') as http:
            http.return_value.ok=True
            http.return_value.json.return_value={'choices':[{'message':{'content':json.dumps(answer)}}]}
            response=self.client.post('/api/layout/whole',json={'layout':editor})
            self.assertEqual(response.status_code,200,response.json)
            req=http.call_args.kwargs['json']
            self.assertIn('tools',req)
            self.assertNotIn('missing.jpg',str(req))
            self.assertNotIn('old observation',str(req))
            self.assertNotIn('image_url',str(req))


    def test_32_regions_one_completion(self):
        editor = example()
        editor['cards'] = [dict(editor['cards'][0], uid=str(i)) for i in range(32)]
        editor['draft']['items'] = [editor['draft']['items'][0].copy() for _ in range(32)]
        result = {'summary':'Indoor gathering.', 'regions':[
            {'id':f'R{i}', 'caption':f'Dancer {i}.'} for i in range(32, 0, -1)]}
        with patch.object(server, 'llm', return_value=json.dumps(result)) as model:
            response = self.client.post('/api/layout/whole', json={'layout':editor})
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(response.json['captions']['R32'], 'Dancer 32.')

    def test_only_free_element(self):
        editor = example()
        editor['cards'][1].update(role='element', free=True)
        editor['cards'][0]['enabled'] = editor['cards'][2]['enabled'] = False
        self.assertEqual(server.compile_board(editor)[1], 'Warm side light.\nOne tiny brass gear.')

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

import importlib.util
import json
import os
import tempfile
from unittest.mock import patch


with tempfile.TemporaryDirectory(prefix='moss-expansion-check-') as folder:
    os.environ['MOSS_DATA'] = folder
    os.environ['MOSS_OUTPUT'] = folder
    spec = importlib.util.spec_from_file_location('moss_expansion_check', '/app/server.py')
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    client = server.app.test_client()
    config = {'accel': False}
    models = {name: {'path': '/models/' + name, 'exists': True} for name in ('dit', 'te', 'vae')}
    terms = {'items': [{'kind': 'term', 'key': 'test visual reference', 'weight': 1}]}
    blueprint = {'locked': ['One adult swordswoman'], 'open': ['soft light'],
                 'pose': {'camera': 'rear three-quarter', 'torso': 'away', 'face': 'right profile',
                          'hands': 'right on hilt', 'object': 'back scabbard', 'phase': 'slightly drawn'}}
    caption = 'Rear three-quarter view of one adult swordswoman holding the hilt in her right hand.'

    def work_with(prompt, selected):
        cid = client.post('/api/conversations', json={'title': 'Temporary expansion check'}).json['id']
        assert client.patch('/api/conversations/' + cid, json={'prompt': prompt, 'terms': selected}).status_code == 200
        return cid

    def expand(cid, content):
        return client.post('/api/chat', json={'conversation_id': cid, 'content': content, 'mode': 'expand'})

    cid = work_with('An adult swordswoman turns away.', terms)
    with patch.object(server, 'llm', return_value='{"caption":"Wrong stage."}') as llm:
        assert expand(cid, 'Polish the existing pose.').status_code == 400
        assert llm.call_count == 2
    assert client.get('/api/conversations/' + cid).json['prompt'] == 'An adult swordswoman turns away.'

    replies = [json.dumps(blueprint), json.dumps({'caption': 'Draft for continuity review.'}),
               json.dumps({'caption': caption})]
    with patch.object(server, 'llm', side_effect=replies) as llm:
        assert expand(cid, 'Polish the existing pose.').json['prompt'] == caption
    for call, instruction in zip(llm.call_args_list, (server.prompts.BLUEPRINT, server.prompts.EXPAND, server.prompts.AUDIT), strict=True):
        messages, structured = call.args
        assert structured and [message['role'] for message in messages] == ['system', 'user']
        assert messages[0]['content'] == instruction
    material = [json.loads(call.args[0][1]['content']) for call in llm.call_args_list]
    assert 'blueprint' not in material[0] and material[1]['blueprint'] == blueprint
    assert material[2]['proposal'] == 'Draft for continuity review.'
    assert material[0]['optional_references'][0]['text'] == 'test visual reference'

    with patch.object(server, 'llm', side_effect=[replies[0], '{"caption":"Draft","extra":1}', *replies[1:]]) as llm:
        assert expand(cid, 'Polish the existing pose.').status_code == 200
        assert llm.call_count == 4
    with patch.object(server, 'llm', side_effect=[replies[0], '{"caption":"I cannot help with that."}']) as llm:
        assert expand(cid, 'Polish the existing pose.').status_code == 400
        assert llm.call_count == 2

    work = client.get('/api/conversations/' + cid).json
    with patch.object(server, 'config', return_value=config), patch.object(server, 'resolve', return_value=models):
        actual = server.parameters({'prompt': caption, 'terms': terms}, work)
        direct = server.parameters({'prompt': 'An original manual caption.', 'terms': terms}, work)
        assert actual['prompt'] == caption
        assert 'Visual references:' in direct['prompt']
    preview = client.post('/api/kb/preview', json={'conversation_id': cid, 'prompt': caption, 'terms': terms})
    assert preview.json['prompt'] == caption
    print('Stage separation, malformed blueprint rollback, final prompt and preview checks passed.', flush=True)

    if os.environ.get('MOSS_LIVE_EXPANSION') == '1':
        cases = [
            ('pose', 'One clothed adult swordswoman turns away, with her face in profile to the right. '
             'The katana scabbard is strapped diagonally across her back, hilt above her right shoulder. '
             'Only her right hand reaches over that shoulder and draws the blade a few centimeters; her left arm hangs down. '
             'Anime illustration, viewed from the rear three-quarter angle.', {}, 'Add only soft side light.'),
            ('open_angle', 'One clothed adult swordswoman turns away, her face visible in profile. '
             'She draws a katana with one hand from a scabbard strapped across her back. Anime illustration.',
             {}, 'Expand the pose into one coherent instant; keep the side profile and the one-handed draw.'),
            ('cast', 'Jinx on the left in a fully covering yellow raincoat and Miss Fortune on the right in a fully '
             'covering green raincoat, each holding one closed umbrella on an empty station platform. No other people, '
             'hats, weapons or lettering. Anime cel shading.', {'items': [{'kind': 'character', 'key': 'kochiya_sanae', 'weight': 1}]},
             'Add only subtle overcast light and wet floor reflections.')
        ]
        for label, source, selected, instruction in cases:
            target = work_with(source, selected)
            response = expand(target, instruction)
            assert response.status_code == 200, response.json
            saved = client.get('/api/conversations/' + target).json
            new_caption = response.json['prompt']
            prepared = server.parameters({'prompt': new_caption, 'terms': selected}, saved)
            assert 'Visual references:' not in prepared['prompt']
            if label == 'cast':
                assert 'jinx' in new_caption.lower() and 'miss fortune' in new_caption.lower()
                assert 'sanae' not in new_caption.lower()
            elif label == 'pose':
                assert 'rear' in new_caption.lower() and 'right hand' in new_caption.lower()
                assert 'front three-quarter' not in new_caption.lower()
                assert 'centimeters' in new_caption.lower() and 'half-drawn' not in new_caption.lower()
            else:
                assert any(word in new_caption.lower() for word in ('rear', 'side view', 'from the side', 'behind'))
                assert 'front three-quarter' not in new_caption.lower()
            print(label, json.dumps({'blueprint': json.loads(saved['blueprint']), 'caption': new_caption}, ensure_ascii=False), flush=True)

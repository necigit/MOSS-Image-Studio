import importlib.util
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch


with tempfile.TemporaryDirectory(prefix='moss-expansion-check-') as folder:
    os.environ['MOSS_DATA'] = folder
    os.environ['MOSS_OUTPUT'] = folder
    spec = importlib.util.spec_from_file_location('moss_expansion_check', Path(__file__).resolve().parents[1] / 'server.py')
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    client = server.app.test_client()
    config = {'accel': False}
    models = {name: {'path': '/models/' + name, 'exists': True} for name in ('dit', 'te', 'vae')}
    terms = {'items': [{'kind': 'term', 'key': 'test visual reference', 'weight': 1}]}
    caption = 'An adult swordswoman turns away.'
    cid = client.post('/api/conversations', json={}).json['id']
    def expand(target, draft, selected, instruction=''):
        response = client.post('/api/expand_stream', json=dict(conversation_id=target, terms=selected,
                               draft=draft, instruction=instruction, mode='edit' if instruction else 'custom'))
        events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
        assert events[-1].get('done'), events
        return events[-1]['prompt']

    upstream = patch.object(server.requests, 'post')
    config.update(model='deepseek-flash', base_url='https://example.invalid/v1', api_key='dummy')
    with patch.object(server, 'config', return_value=config), upstream as post:
        stream = post.return_value
        stream.ok = True
        message = {'delta': {'content': '<prompt>' + caption + '</prompt>'}, 'finish_reason': 'stop'}
        stream.iter_lines.return_value = [('data: ' + json.dumps({'choices': [message]})).encode(), b'data: [DONE]']
        assert expand(cid, 'Swordswoman', terms) == caption
        assert post.call_count == 1 and 'test visual reference' not in str(post.call_args.kwargs['json'])

    work = client.get('/api/conversations/' + cid).json
    with patch.object(server, 'config', return_value=config), patch.object(server, 'resolve', return_value=models):
        actual = server.parameters({'prompt': caption, 'terms': terms}, work)
        direct = server.parameters({'prompt': 'An original manual caption.', 'terms': terms}, work)
        assert actual['prompt'] == caption
        assert 'Visual references:' in direct['prompt']
    preview = client.post('/api/kb/preview', json={'conversation_id': cid, 'prompt': caption, 'terms': terms})
    assert preview.json['prompt'] == caption
    print('Streaming expansion, final prompt and preview checks passed.', flush=True)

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
            target = client.post('/api/conversations', json={}).json['id']
            new_caption = expand(target, source, selected, instruction)
            saved = client.get('/api/conversations/' + target).json
            assert saved['prompt'] == new_caption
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
            print(label, json.dumps({'caption': new_caption}, ensure_ascii=False), flush=True)

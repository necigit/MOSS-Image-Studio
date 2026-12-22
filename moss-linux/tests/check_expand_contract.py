"""Offline checks. Run in a fresh process with the server dependencies installed."""
import json
import os
import importlib.util
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as data:
    os.environ['MOSS_DATA'] = data
    spec = importlib.util.spec_from_file_location('moss_contract', root / 'server.py')
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)

    app.config = lambda: dict(model='deepseek-flash', break_prompt='TAIL', custom_thinking_prompt='DIRECTION')
    app.knowledge.describe = lambda _: []
    app.knowledge.validate = lambda _: {}
    app.upstream_prompt_scope = lambda _: ({}, lambda value: value)
    app._normalize_ref_images = lambda _: [dict(b64='YWJj', note='palette')]
    client = app.app.test_client()

    def call(host='api.deepseek.com', reject=False, finish='stop', interrupted=False, concurrent=False, **fields):
        app.api_credentials = lambda _: ('https://' + host, 'dummy')
        calls = []

        def post(url, json, **kwargs):
            calls.append(json.copy())
            response = MagicMock()
            response.ok = not (reject and len(calls) == 1)
            response.text = 'private upstream diagnostic'
            response.status_code = 415 if not response.ok else 200
            response.__enter__.return_value = response
            caption = 'A blue poster.'
            if fields.get('mode') != 'edit':
                caption = '<thought>Blue</thought><prompt>' + caption + '</prompt>'
            response.iter_lines.return_value = [(
                'data: {"choices":[{"delta":{"content":"' + caption +
                '"},"finish_reason":"' + finish + '"}]}').encode(), b'data: [DONE]']
            if interrupted:
                response.iter_lines.return_value = [b'data: {"choices":[{"delta":{"content":"half a sentence"}}]}']
            if concurrent:
                client.patch('/api/conversations/'+fields['conversation_id'],json={'prompt':'Manual edit.'})
            return response

        app.requests.post = post
        result = client.post('/api/expand_stream', json=dict(web_search=True, **fields))
        assert result.status_code == 200, result.data
        events = [json.loads(x[5:]) for x in result.get_data(as_text=True).splitlines() if x.startswith('data:')]
        return calls, events[-1]

    # Check the actual outgoing request even when custom direction replaces the defaults.
    for mode in ('custom','edit'):
        calls,done = call(mode=mode, draft='Two dancers.', instruction='Change the supporting leg.')
        assert len(calls)==1 and done['done']
        system = calls[0]['messages'][0]['content']
        assert system.count(app._VISUAL_BRIEF)==1
        assert system.count(app._POSE_AND_DENSITY)==1
        for cue in ('anatomical left/right','hip through knee','whose weight','crossing limbs'):
            assert cue in system, (mode,cue)
        assert (app._EDIT_RULES in system)==(mode=='edit')
        assert (app._NEW_CAPTION_BUDGET in system)==(mode=='custom')

    for draft in ('女子的长发全部披到身后', 'Long hair tucked behind both shoulders'):
        calls, done = call(draft=draft, vision_enabled=False)
        assert app._HAIR_BEHIND in calls[0]['messages'][0]['content']
    assert app._HAIR_BEHIND not in app.pose_rules('扎马尾扎到一半', '')
    calls, done = call(draft='poster', reject=True)
    assert done['prompt'] == 'A blue poster.' and done['vision_fallback'], done
    assert len(calls) == 2 and len(calls[0]['tools']) == 2
    assert 'palette' in str(calls[0]['messages'])
    assert 'attached_reference_images' not in str(calls[1]['messages'])
    for request in calls:
        system = request['messages'][0]['content']
        assert system.count(app._VISUAL_BRIEF)==1
        assert system.count(app._POSE_AND_DENSITY)==1
        assert 'DIRECTION' in system and system.endswith('TAIL')
    calls, done = call('example.org', mode='edit', draft='海报', instruction='去掉制服')
    assert done['web_unavailable'] and done['prompt'] == 'A blue poster.', done
    system = calls[0]['messages'][0]['content']
    assert 'tools' not in calls[0] and 'WEB SEARCH ENABLED' not in system
    assert 'DIRECTION' not in system and system.endswith('TAIL')
    calls, done = call(draft='portrait', reject=True, vision_enabled=False)
    assert '415' in done['error'] and 'private upstream diagnostic' not in done['error']
    calls, done = call(reject=True)
    assert len(calls) == 1 and 'error' in done
    calls, done = call(draft='poster', finish='length', vision_enabled=False)
    assert 'error' in done and 'image_url' not in str(calls)
    cid = client.post('/api/conversations',json={}).json['id']
    path = '/api/conversations/'+cid
    params = dict(mode='edit',conversation_id=cid,draft='Two dancers.',instruction='Change the support.')
    calls,done = call(**params)
    assert len(calls)==1 and done['done'] and done['prompt']=='A blue poster.'
    system = calls[0]['messages'][0]['content']
    assert system.count(app._EDIT_RULES)==1 and app._NEW_CAPTION_BUDGET not in system
    assert 'WEB SEARCH ENABLED' in system and 'palette' in str(calls[0]['messages'])
    params.update(draft=done['prompt'],instruction='Make it red.')
    for extra in (dict(interrupted=True),dict(finish='length'),dict(finish='content_filter')):
        calls,failed = call(**params,**extra)
        assert 'error' in failed and len(calls)==1
        assert client.get(path).json['prompt']=='A blue poster.'
        payload = json.loads(calls[0]['messages'][1]['content'][0]['text'])
        assert payload['current_prompt']==params['draft'] and payload['edit_instruction']=='Make it red.'
    _,failed = call(**params,concurrent=True)
    assert 'error' in failed and client.get(path).json['prompt']=='Manual edit.'
    print('Expansion contracts passed')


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

    def call(host='api.deepseek.com', reject=False, finish='stop', **fields):
        app.api_credentials = lambda _: ('https://' + host, 'dummy')
        calls = []

        def post(url, json, **kwargs):
            calls.append(json.copy())
            response = MagicMock()
            response.ok = not (reject and len(calls) == 1)
            response.status_code = 415 if not response.ok else 200
            response.__enter__.return_value = response
            caption = 'A blue poster.'
            if fields.get('mode') != 'edit':
                caption = '<thought>Blue</thought><prompt>' + caption + '</prompt>'
            response.iter_lines.return_value = [(
                'data: {"choices":[{"delta":{"content":"' + caption +
                '"},"finish_reason":"' + finish + '"}]}').encode(), b'data: [DONE]']
            return response

        app.requests.post = post
        result = client.post('/api/expand_stream', json=dict(web_search=True, **fields))
        assert result.status_code == 200, result.data
        events = [json.loads(x[5:]) for x in result.get_data(as_text=True).splitlines() if x.startswith('data:')]
        return calls, events[-1]

    calls, done = call(draft='poster', reject=True)
    assert done['prompt'] == 'A blue poster.' and done['vision_fallback'], done
    assert len(calls) == 2 and len(calls[0]['tools']) == 2
    assert 'palette' in str(calls[0]['messages'])
    assert 'attached_reference_images' not in str(calls[1]['messages'])
    for request in calls:
        system = request['messages'][0]['content']
        assert 'DIRECTION' in system and system.endswith('TAIL')
    calls, done = call('example.org', mode='edit', draft='海报', instruction='去掉制服')
    assert done['web_unavailable'] and done['prompt'] == 'A blue poster.', done
    system = calls[0]['messages'][0]['content']
    assert 'tools' not in calls[0] and 'WEB SEARCH ENABLED' not in system
    assert 'DIRECTION' not in system and system.endswith('TAIL')
    calls, done = call(reject=True)
    assert len(calls) == 1 and 'error' in done
    calls, done = call(draft='poster', finish='length', vision_enabled=False)
    assert 'error' in done and 'image_url' not in str(calls)
    print('Expansion contracts passed')


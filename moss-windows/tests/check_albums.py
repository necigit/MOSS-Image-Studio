"""Offline theme tests. No model downloads, API calls or GPU use."""
import importlib.util
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
for location in ('DATA','OUTPUT','INPUT','MODELS','CONFIG'):
    os.environ['MOSS_'+location] = str(Path(TEMP.name)/location)
spec = importlib.util.spec_from_file_location('album_server', ROOT/'server.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


class Albums(unittest.TestCase):
    def setUp(self):
        self.calls, self.cases = [], []
        self.fail = False
        self.phases=[]

        self.cfg = dict(model='deepseek-flash',base_url='https://example.com',api_key=os.urandom(12).hex())
        self.models = {k:dict(path=k,exists=True) for k in ('dit','vae','te')}
        self.models['te']['path']=str(ROOT/'server.py')
        self.client = s.app.test_client()
        self.theme = dict(name='Coast',fixed='Two friends',vary='pose',optional='bird',pixels='2',ratio='auto',
                          settings={'steps':22,'negative':'haze','terms':{'items':[]}})
        self.aid = self.client.post('/api/albums',json=self.theme).json['id']
        self.url = '/api/albums/'+self.aid
        for p in [patch.object(s,'config',side_effect=lambda:self.cfg.copy()),
                  patch.object(s,'resolve',side_effect=lambda cfg=None: self.models.copy()),
                  patch.object(s.requests,'post',side_effect=self.upstream),
                  patch.object(s,'run_worker',side_effect=self.run_worker)]:
            p.start()
            self.addCleanup(p.stop)

    def upstream(self,url,**kwargs):
        messages=kwargs['json']['messages']
        self.calls.append(messages)
        info=json.loads(messages[-1]['content'])
        if 'count' in info:
            shots=[dict(idea=f'walking {self.aid} {len(info["recent"])} {i}',ratio=info['ratios'][i%len(info['ratios'])])
                   for i in range(info['count'])]
        else:
            shots=[dict(id=row['id'],prompt='At the coast '+row['idea']) for row in reversed(info['shots'])]
        class Reply:
            ok=True
            def json(self):
                return {'choices':[{'message':{'content':json.dumps({'shots':shots})}}],
                        'usage':{'prompt_cache_hit_tokens':100,'prompt_cache_miss_tokens':50}}
        return Reply()

    def run_worker(self,job,action,path,cond,output,warm=None):
        self.phases.append(action)
        if action=='encode':
            cond.write_bytes(b'encoded')
            return
        self.render(job,s.read(path))
        output.write_bytes(b'placeholder')

    def render(self,job,case):
        self.cases.append(case)
        if self.fail:
            self.fail=False
            raise ValueError('simulated failure')

    def test_cast_references_and_three_weights(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(s, 'loras_root', return_value=Path(tmp)):
            weights = [-0.6, 0.75, 1.25]
            names = [f'unit-test-{k}.safetensors' for k in range(3)]
            for name in names:
                (Path(tmp)/name).touch()
            terms = [{'kind':'lora','key':name,'weight':w} for name,w in zip(names,weights)]
            terms += [{'kind':'character','key':'violet','slot':2},
                      {'kind':'character','key':'amber','slot':1}]
            self.theme['settings']['terms']['items']=terms
            self.theme.update(fixed='@01 gives a flower to @02',note='@02 waves to @01')
            self.action('plan',2)
            preview=self.done()
            self.assertEqual(preview['batch']['status'],'ready',preview)
            self.assertEqual([i['slot'] for i in preview['settings']['terms']['items'][:3]],[1,2,3])
            self.action('resume')
            self.assertEqual(self.done()['count'],2)
            for messages in self.calls:
                self.assertIn('amber gives a flower to violet',messages[0]['content'])
                self.assertIn('violet waves to amber',messages[-1]['content'])
                self.assertNotIn('unit-test-',str(messages))
            for case in self.cases:
                self.assertEqual([w for _,w in case['loras']],weights)
                self.assertEqual(case['prompt'].count('amber'), 1)
                self.assertEqual(case['prompt'].count('violet'), 1)
            terms[-1]['key']='new_character'
            response=self.client.post(self.url,json=dict(self.theme,op='start',count=1))
            self.assertEqual(response.status_code,400)
            self.assertIn('@01',response.json['error'])
            self.assertEqual(len(self.calls),2)

    def test_unknown_person_stops_before_api(self):
        response=self.client.post(self.url,json=dict(self.theme,op='start',note='@04 waves',count=1))
        self.assertEqual(response.status_code,400)
        self.assertIn('@04',response.json['error'])
        self.assertFalse(self.calls)


    def test_slot_limit(self):
        def save(keys):
            return self.client.post(self.url,json=dict(self.theme,op='save',settings={'terms':{
                'items':[dict(key=k,kind='lora',weight=1) for k in keys]}}))
        self.assertEqual(save('abcdefghij').status_code,200)
        self.assertEqual(save('abcdefghijk').status_code,400)
        self.assertEqual(save('aa').status_code,400)
        self.assertEqual(save([]).status_code,200)

    def action(self, op, count=5):
        payload={**self.theme,'op':op,'count':count}
        res=self.client.post(self.url,json=payload)
        self.assertEqual(res.status_code,200,res.json)
        return res.json

    def done(self):
        for _ in range(500):
            if s.ALBUMS.running is None:
                return self.client.get(self.url).json
            time.sleep(.01)
        self.fail_wait()

    def fail_wait(self):
        raise AssertionError('queue timeout')

    def test_local_single(self):
        import te_lab
        self.cfg.update(break_prompt='warm rim light')
        body = dict(id='1'*32, text='A tram.', focus='Change blue to green.')
        result = dict(stage='expanded', result=dict(prompt='A green tram.', warnings=[]))
        with patch.object(s.te_lab_busy.resident, 'start'), patch.object(te_lab, 'exchange', return_value=result) as call:
            try:
                for mode in ('custom', 'edit'):
                    response = self.client.post('/api/te-lab/expand', json=dict(body, mode=mode))
                    self.assertEqual(response.status_code, 200, response.json)
                    payload = call.call_args.args[1]
                    self.assertEqual(payload['rule'].count('warm rim light'), 1)
                    self.assertNotIn(self.cfg['api_key'], str(payload))
                self.assertEqual(self.client.post('/api/te-lab/expand', json=dict(body, rule='override')).status_code, 400)
                self.assertEqual(call.call_count, 2)
                self.assertFalse(self.calls)
            finally:
                s.te_lab_busy.stop()
        self.assertFalse(te_lab.check_result('A tram. The label reads 冰红茶.', [], True))
        self.assertTrue(te_lab.check_result('A 红色 tram.', [], True))
        self.assertTrue(te_lab.check_result('A tram.', ['冰红茶'], True))
        case = s.parameters(dict(prompt='A tram.', expand_engine='te'))
        self.assertEqual(case['prompt'], 'A tram., warm rim light')

    def test_local_plan_freeze_and_phases(self):
        self.cfg.update(api_key='', break_prompt='warm rim light')
        self.theme.update(engine='te')
        plans, captions = [], []

        def local(path, payload):
            self.assertTrue(s.GPU.locked())
            self.assertEqual(payload['rule'].count('warm rim light'), 1)
            if payload['planning']:
                start = 5 * len(plans)
                plans.append(payload)
                value = '\n'.join(f'3:4|Beach view {start + i}' for i in range(5))
            else:
                captions.append(payload)
                value = f'Two friends walk along the coast, view {len(captions)}.'
            return dict(prompt=value, tokens=10, te_reused=True)

        with patch.object(s, 'album_local_call', side_effect=local):
            self.action('plan', 20)
            batch = self.done()['batch']
            self.assertEqual((batch['engine'], batch['status'],len(plans)), ('te', 'ready', 4))
            self.assertFalse(self.phases or captions)
            self.cfg.update(break_prompt='changed after preview')
            self.theme.update(engine='api')
            self.action('resume')
            result = self.done()
        self.assertEqual(result['count'], 20, result['batch']['message'])
        self.assertEqual(result['batch']['usage']['local_calls'], 24)
        self.assertFalse(self.calls)
        self.assertTrue(all(c['prompt'].endswith(', warm rim light') for c in self.cases))
        self.assertEqual(self.phases, ['encode']*20 + ['render']*20)
        self.assertFalse(s.GPU.locked() or s.te_lab_busy())

    def test_local_failure_pauses_without_online_fallback(self):
        self.theme.update(engine='te')
        with patch.object(s, 'album_local_call', return_value={'error':'local timeout'}):
            self.action('start')
            batch = self.done()['batch']
        self.assertEqual((batch['status'],batch['message']), ('paused','local timeout'))
        self.assertFalse(self.calls or self.phases or s.GPU.locked())

    def test_plan_freeze_reuse_and_cache(self):
        self.action('plan',20)
        preview=self.done()
        self.assertEqual(preview['batch']['status'],'ready')
        self.assertEqual(len(self.calls),1)
        self.assertFalse(self.cases)
        self.models['dit']['path']='changed'
        self.cfg['break_prompt']='changed'
        self.action('resume')
        result=self.done()
        self.assertEqual(result['count'],20,result['batch'])
        self.assertEqual(len(self.calls),5)
        self.assertEqual(self.phases,['encode']*20+['render']*20)
        for messages in self.calls:
            self.assertEqual(messages[0]['content'].count(s._POSE_AND_DENSITY), 1)
        self.assertEqual(len({m[0]['content'] for m in self.calls}),1)
        self.assertEqual(result['batch']['usage']['prompt_cache_hit_tokens'],500)
        self.assertEqual(len({c['seed'] for c in self.cases}),20)
        self.assertEqual(len({c['width'] for c in self.cases}),5)
        for c in self.cases:
            self.assertEqual(c['models']['dit'],'dit')
            self.assertNotIn('changed',c['prompt'])
            self.assertNotIn(s.topic_albums.MARKER,c['prompt'])
            self.assertLessEqual(c['width']*c['height'],2097152)
        self.assertNotIn(self.cfg['api_key'],(s.ALBUMS.folder/(self.aid+'.json')).read_text())
        self.action('start',1)
        self.done()
        self.assertEqual(len(json.loads(self.calls[-2][-1]['content'])['recent']),20)

    def test_failure_and_retry(self):
        self.fail=True
        self.action('start',3)
        state=self.done()
        self.assertEqual(state['count'],2)
        self.assertEqual(state['batch']['failed'],1)
        self.action('retry')
        state=self.done()
        self.assertEqual(state['count'],3)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.cases[0]['seed'],self.cases[-1]['seed'])
        jid=state['pictures'][0]
        for op in ('star','remove','add'):
            res=self.client.post(self.url,json=dict(op=op,job=jid))
            self.assertEqual(res.status_code,200)
            self.assertTrue(s._jid_file(jid,'.png').is_file())
            self.assertEqual(res.json['count'],2 if op=='remove' else 3)

    def test_pause_waiting_and_cancel(self):
        self.assertTrue(s.GPU.acquire(False))
        try:
            self.action('start')
            self.action('pause')
            self.assertEqual(self.done()['batch']['status'],'paused')
        finally:
            s.GPU.release()
        self.action('cancel')
        self.assertEqual(self.done()['batch']['status'],'cancelled')
        self.assertFalse(self.cases)

    def test_stop_after_current(self):
        original=self.render
        def stop(job,case):
            if not self.cases:
                self.client.post(self.url,json={'op':'pause'})
            original(job,case)
        with patch.object(self,'render',side_effect=stop):
            self.action('start',3)
            state=self.done()
        self.assertEqual(state['count'],1)
        self.assertEqual(state['batch']['status'],'paused')
        self.action('resume')
        self.assertEqual(self.done()['count'],3)

    def test_resume_after_restart(self):
        self.action('plan',1)
        self.done()
        obj=s.ALBUMS.load(self.aid)
        obj['batch'].update(status='rendering',preview=False)
        obj['batch']['rows'][0].update(status='rendering',job='a'*32)
        s.ALBUMS.save(obj)
        self.assertEqual(self.done()['batch']['status'],'paused')
        self.action('resume')
        self.assertEqual(self.done()['count'],1)

    def test_invalid_plan_and_bounds(self):
        for count in (0,21,True):
            self.assertEqual(self.client.post(self.url,json=dict(self.theme,op='start',count=count)).status_code,400)
        with patch.object(s,'llm',return_value='{"shots":[]}'):
            self.action('start',2)
            self.assertEqual(self.done()['batch']['status'],'paused')
        self.assertFalse(self.cases)
        self.action('resume')
        self.assertEqual(self.done()['count'],2)


if __name__=='__main__':
    unittest.main()

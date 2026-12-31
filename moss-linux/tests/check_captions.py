from pathlib import Path
import unittest,tempfile,os,sys,json
from unittest.mock import patch,MagicMock
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base))
tmp=tempfile.TemporaryDirectory()
os.environ.update(MOSS_DATA=tmp.name,MOSS_OUTPUT=tmp.name+'/output',MOSS_INPUT=tmp.name+'/input',MOSS_LIBRARY=str(base/'library'),MOSS_MODELS=tmp.name+'/models')
import server as s
c=s.captions_api
class Contract(unittest.TestCase):
    def setUp(self):
        self.client=s.app.test_client()
        for p in [patch.object(s,'config',return_value=dict(model='deepseek-flash')),
                  patch.object(s,'api_credentials',return_value=('https://example.invalid','demo')),
                  patch.object(s.requests,'post')]:
            self.mock=p.start()
            self.addCleanup(p.stop)
        self.cid=self.client.post('/api/conversations',json={'temporary':True}).json['id']
        self.url='/api/conversations/'+self.cid
        self.client.patch(self.url,json=dict(prompt='initial'))
    def request(self,text,mode='custom',finish=True,**kw):
        m=MagicMock(ok=True)
        m.__enter__.return_value=m
        m.iter_lines.return_value=[b'data: '+json.dumps(dict(choices=[dict(delta=dict(content=text),finish_reason='stop' if finish else None)])).encode()]
        self.mock.return_value=m
        r=self.client.post('/api/expand_stream',json=dict(mode=mode,conversation_id=self.cid,**kw),buffered=True)
        ev=[json.loads(l[5:]) for l in r.get_data(as_text=True).splitlines() if l.startswith('data:')]
        self.assertFalse(any('chunk' in x for x in ev))
        return ev[-1]

    def test_visible(self):
        for lit in ('汉字','雨の駅','再见\n朋友','مرحبا بالعالم','창문','Добрый день','Café № 5','A  B [1] TEXT','ॐ नमः','sale 20% ♥'):
            src='门牌写着「'+lit+'」'
            v='A white sign reads “'+lit+'”.'
            self.assertEqual(c.normalize(v,src,required=c.required_text(src),search=True),v)
        self.assertEqual(c.required_text('灯笼上写着开门大吉，桥下有船。'),['开门大吉'])
        self.assertEqual(c.required_text('车身写着“夜风”。','把车换成蓝色，保留文字。'),['夜风'])
        self.assertEqual(c.required_text('车身写着“夜风”。','文字改成“清风”。'),['清风'])

    def test_first_sentence_and_labels(self):
        for value in ('A quiet street. The sign says 冰红茶.', 'A bottle labeled “冰红茶”.',
                      'A bottle labelled “冰红茶”.'):
            self.assertEqual(c.normalize(value, '冰红茶'), value)

    def test_reject(self):
        for v in ['A woman with 红发.', '## Lighting\nA red sky.', 'A 1.5 米 sign.','A sign reads "中文废话".','日本語','A cup. <reason>data</reason>','A view.\n- Something','<think>scratch</think>','Sorry, I cannot help.']:
            with self.subTest(v=v),self.assertRaises(ValueError): c.normalize(v,'海边')
        for v in ['A blue sign.', 'A sign reads “A B”.']:
            with self.assertRaises(ValueError):c.normalize(v,'title',required=['A  B'])

    def test_unpack(self):
        for v in ['<caption>A cup.</caption>', '<prompt>A cup.</prompt>', '{"caption":"A cup."}',chr(96)*3+'text\nA cup.\n'+chr(96)*3]:
            self.assertEqual(c.unpack(v),'A cup.')
        for v in ['<prompt>broken','<prompt>a</prompt><prompt>b</prompt>']:
            with self.assertRaises(ValueError):c.unpack(v)

    def test_once(self):
        with patch.object(s,'llm',return_value=json.dumps({'caption':'A cat carrying a fish.'})) as ask:
            event=self.request('一只猫叼着鱼',draft='猫')
            self.assertEqual(event['prompt'],'A cat carrying a fish.')
            self.assertEqual(ask.call_count,1)
            self.assertNotIn(s.DEFAULT_CUSTOM_THINKING,str(ask.call_args))

    def test_failed_preserves(self):
        with patch.object(s,'llm',return_value='{"caption":"错误"}') as ask:
            self.assertIn('error',self.request('一只猫',draft='猫'))
            self.assertEqual(ask.call_count,1)
            self.assertIn('error',self.request('A cat',draft='猫',finish=False))
        self.assertEqual(self.client.get(self.url).json['prompt'],'initial')

    def test_save(self):
        r=self.request('<prompt>A cat.</prompt>',draft='猫',defer_commit=True)
        self.assertEqual(self.client.get(self.url).json['prompt'],'initial')
        self.client.patch(self.url,json={'prompt':'newer'})
        self.assertEqual(self.client.patch(self.url,json={'caption_revision':r['caption_revision'],'prompt':r['prompt']}).status_code,409)
        self.assertEqual(self.client.get(self.url).json['prompt'],'newer')

    def test_multi(self):
        with patch.object(s,'llm',return_value='{"R2":"A feather."}') as ask:
            self.assertEqual(s.checked_captions({'R1':'A key.','R2':'羽毛'},''),{'R1':'A key.','R2':'A feather.'})
            self.assertEqual(ask.call_count,1)
            self.assertNotIn('A key.',str(ask.call_args))


if __name__ == "__main__":
    unittest.main()

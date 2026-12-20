"""Exercise album ownership and cache eviction with isolated synthetic files only."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
import uuid

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.TemporaryDirectory()
for location in ('DATA','OUTPUT','INPUT','MODELS','CONFIG'):
    os.environ['MOSS_'+location] = str(Path(TEMP.name)/location)
spec = importlib.util.spec_from_file_location('gallery_server', ROOT/'server.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


class Gallery(unittest.TestCase):
    def setUp(self):
        self.api = s.app.test_client()
        self.aid = self.new()
        self.url = '/api/albums/'+self.aid

    def new(self, temporary=False):
        return self.api.post('/api/conversations',json=dict(title='wave',temporary=temporary)).json['id']

    def add(self, aid, locked=False, legacy=False, h='a'*64):
        job = uuid.uuid4().hex
        folder = s.ALBUMS.output/('keeps' if locked else 'renders')
        folder.mkdir(exist_ok=True)
        Image.new('RGB',(16,16),'blue').save(folder/(job+'.png'))
        s.write(folder/(job+'.json'),dict(job=job,conversation_id=None if legacy else aid,
                                           case={'album':aid} if legacy else {}, conditioning=h))
        (s.SYS/'prefill'/(h+'.pt')).touch()
        return job

    def op(self, op, **kw):
        return self.api.post(self.url,json=dict(op=op,**kw))

    def test_purge_protects_locks_and_references(self):
        other = self.new()
        own = self.add(self.aid)
        locked = self.add(self.aid,True)
        ref = self.add(other)
        self.op('add',job=ref)
        self.api.post('/api/albums/'+other,json=dict(op='add',job=own))
        for suffix in ('.case.json','.log','.json'):
            (s.SYS/'jobs'/(own+suffix)).touch()
        with self.api.get('/api/gallery/'+own+'/thumbnail') as response:
            self.assertEqual(response.status_code,200)
        info = self.op('impact').json
        self.assertEqual([info[k] for k in ('purge','locked','linked','shared')],[1,1,1,1])
        self.assertEqual(self.op('delete',token=info['token'],policy='purge').json['deleted'],[own])
        self.assertIsNone(s._jid_file(own,'.png'))
        self.assertFalse(list((s.SYS/'jobs').glob(own+'.*')))
        self.assertFalse(list((s.SYS/'thumbnails').glob(own+'.*')))
        self.assertEqual(self.api.get('/api/albums/'+other).json['pictures'],[ref])
        self.assertIsNone(self.api.get('/api/gallery/'+locked).json['conversation_id'])
        self.assertTrue((s.SYS/'prefill'/('a'*64+'.pt')).is_file())
        self.assertEqual(self.api.delete('/api/gallery/'+locked).status_code,409)

    def test_migration_move_and_keep(self):
        a = self.api.post('/api/albums',json=dict(name='old',fixed='wave')).json
        draft = s.ALBUMS.draft(a['id'])
        draft.unlink()
        jid = self.add(a['id'],legacy=True)
        for _ in range(2):
            s.ALBUMS.bind_gallery(s.ALBUMS.output,s.LOCK,lambda:s.ACTIVE is not None,s.write)
        self.assertEqual(s.read(draft)['title'],'old')
        url = '/api/gallery/'+jid
        self.assertEqual(self.api.get(url).json['conversation_id'],a['id'])
        self.assertEqual(self.api.post(url+'/move',json=dict(owner=a['id'],target=self.aid)).status_code,200)
        self.assertEqual(self.api.get('/api/albums/'+a['id']).json['count'],0)
        self.op('star',job=jid)
        self.assertEqual(self.op('delete',token=self.op('impact').json['token'],policy='keep').status_code,200)
        self.assertTrue(self.api.get(url).json['favorite'])
        self.assertIsNone(self.api.get(url).json['conversation_id'])
        self.assertTrue(s._jid_file(jid,'.png'))

    def test_no_stale_delete_and_no_old_shortcut(self):
        jid = self.add(self.aid)
        info = self.op('impact').json
        self.assertEqual(self.api.delete('/api/works/'+self.aid).status_code,409)
        self.add(self.aid)
        self.assertEqual(self.op('delete',token=info['token'],policy='purge').status_code,400)
        try:
            s.ACTIVE = jid
            self.assertEqual(self.op('impact').status_code,400)
        finally:
            s.ACTIVE = None
        self.assertTrue(s._jid_file(jid,'.png'))

    def test_temporary_isolation(self):
        temp = self.new(True)
        jid = self.add(temp,True)
        s.write(s._jid_file(jid,'.json'),dict(job=jid,case={},conversation_id=temp,favorite=True))
        for url in ('/api/albums','/api/works','/api/conversations'):
            self.assertNotIn(temp,self.api.get(url).text)
        for mode in ('all','stars','locked'):
            self.assertNotIn(jid,self.api.get('/api/gallery?filter='+mode).text)
        self.assertIsNone(self.api.get('/api/albums/'+temp).json['cover'])
        self.assertIn(temp,self.api.get('/api/albums?temporary=1').text)
        self.assertEqual(self.op('add',job=jid).status_code,400)

    def test_clone_and_cover_and_single_delete(self):
        jid = self.add(self.aid,h='e'*64)
        self.assertEqual(self.op('cover',job=jid).json['cover'],jid)
        self.op('rename',name='Coast')
        self.assertEqual(self.api.get('/api/conversations/'+self.aid).json['title'],'Coast')
        self.assertEqual(self.op('clone').json['count'],0)
        self.assertEqual(self.api.delete('/api/gallery/'+jid).status_code,200)
        self.assertIsNone(self.api.get(self.url).json['cover'])
        self.assertFalse((s.SYS/'prefill'/('e'*64+'.pt')).exists())

    def test_bulk_during_generation(self):
        active, source, first, second = [self.add(self.aid) for _ in range(4)]
        target = self.new()
        other = self.new()
        def bulk(op, ids, owner=None, **extra):
            return self.api.post('/api/gallery/bulk', json=dict(
                op=op, items=[dict(id=j, owner=owner or self.aid) for j in ids], **extra))
        pair = [first, second]
        s.write(s.SYS/'jobs'/(active+'.json'), dict(conversation_id=self.aid, parent=source))
        s.ACTIVE = active
        try:
            self.assertEqual(self.op('impact').status_code, 400)
            self.assertEqual(self.api.post('/api/albums/'+target, json=dict(op='impact')).status_code, 200)
            for jid in (source, active):
                self.assertEqual(bulk('lock', [first,jid]).status_code, 400)
                self.assertEqual(self.api.post('/api/gallery/'+jid+'/lock', json={'lock':True}).status_code, 400)
            self.assertFalse(self.api.get('/api/gallery/'+first).json['locked'])
            for op in ('lock','unlock','star','unstar'):
                self.assertEqual(bulk(op, pair).json['count'], 2)
            self.assertEqual(bulk('move', pair, target=target).status_code, 200)
            self.assertEqual(bulk('move', pair, target=other).status_code, 400)
            self.assertEqual(bulk('link', pair, target, target=other).status_code, 200)
            def remove():
                return bulk('delete', pair, target, confirm=sorted(pair))
            self.assertEqual(remove().status_code, 400)
            self.assertEqual(bulk('unlink', pair, target, target=other).status_code, 200)
            self.assertEqual(bulk('delete', pair, target).status_code, 400)
            bulk('lock', [second], target)
            self.assertEqual(remove().status_code, 400)
            self.assertIsNotNone(s._jid_file(first,'.png'))
            bulk('unlock', [second], target)
            self.assertEqual(remove().json['count'], 2)
            self.assertIsNotNone(s._jid_file(source,'.png'))
        finally:
            s.ACTIVE = None

    def test_prefill_watermark(self):
        folder = s.SYS/'prefill'
        for path in folder.glob('*.pt'):
            path.unlink()
        (folder/'keep.tmp').touch()
        for n in range(251):
            p = folder/(str(n)+'.pt')
            p.touch()
            os.utime(p,(1000+n,1000+n))
            if n in (199,200,249,250):
                s.trim_prefill()
                first = {199:0,200:50,249:50,250:100}[n]
                self.assertEqual({int(p.stem) for p in folder.glob('*.pt')}, set(range(first,n+1)))
        self.assertTrue((folder/'keep.tmp').exists())


if __name__=='__main__':
    unittest.main()


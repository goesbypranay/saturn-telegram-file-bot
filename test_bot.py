import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from bot import Store, FileBot, APIError, expire_due

class FakeAPI:
    def __init__(self):
        self.calls=[]; self.mid=100; self.fail={}
    def call(self,method,**data):
        self.calls.append((method,data))
        if method in self.fail: raise self.fail[method]
        self.mid+=1
        return {'message_id':self.mid} if method in ('copyMessage','sendMessage','sendAnimation') else True

def update(uid,text=None,kind=None,unique='u1',size=1024,chat_type='private',mid=9):
    msg={'chat':{'id':uid,'type':chat_type},'from':{'id':uid,'first_name':'Test','username':'example'},'message_id':mid}
    if text is not None: msg['text']=text
    if kind:
        m={'file_name':'test.mp4','file_unique_id':unique,'file_id':'file-id','file_size':size}
        msg[kind]=[m] if kind=='photo' else m
    return {'message':msg}

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=str(Path(self.tmp.name)/'db.sqlite3')
        self.store=Store(self.path,-100123); self.api=FakeAPI(); self.bot=FileBot(self.api,self.store,11,-100123,'ExampleBot')
    def tearDown(self): self.store.db.close(); self.tmp.cleanup()
    def do(self,uid,text=None,kind=None,**kw):
        # Simulate separate user interactions outside transient rate windows.
        self.bot.recent_requests.clear(); return self.bot.handle(update(uid,text,kind,**kw))
    def records(self): return self.store.db.execute('SELECT * FROM files ORDER BY rowid').fetchall()
    def copies(self): return [d for m,d in self.api.calls if m=='copyMessage']
    def cb(self,uid,data,chat=-100123):
        return self.bot.handle({'callback_query':{'id':'cb','from':{'id':uid},'data':data,'message':{'chat':{'id':chat},'message_id':100}}})
    def agree(self,uid=22): self.do(uid,'/agree')
    def submit(self,uid=22,unique='u1'):
        self.agree(uid); self.do(uid,kind='video',unique=unique); return self.records()[-1]['token']
    def test_owner_upload_delivery(self):
        self.do(11,kind='video'); t=self.records()[0]['token']; self.assertEqual(len(t),32)
        self.do(22,'/start '+t); self.assertEqual(self.store.stats(),(1,1,1)); self.assertEqual(self.copies()[-1]['chat_id'],22)
    def test_expiry_targets_delivery_not_storage(self):
        self.do(11,kind='photo'); r=self.records()[0]; self.do(22,'/start '+r['token']); q=self.store.db.execute('SELECT * FROM expiry').fetchone()
        self.assertEqual(q['chat'],22); self.assertNotEqual(q['mid'],r['message_id']); self.assertAlmostEqual(q['due']-q['created'],20)
        expire_due(self.api,self.store,q['due']-1); self.assertFalse(any(m=='deleteMessage' for m,d in self.api.calls))
        expire_due(self.api,self.store,q['due']+1); self.assertIn(('deleteMessage',{'chat_id':22,'message_id':q['mid']}),self.api.calls); self.assertIsNotNone(self.store.get(r['token']))
    def test_expiry_persists_and_retry(self):
        self.store.schedule(22,55,15); other=Store(self.path,-100123)
        q=other.db.execute('SELECT * FROM expiry').fetchone(); self.api.fail['deleteMessage']=APIError(429,10)
        expire_due(self.api,other,q['due']+1); retry=other.db.execute('SELECT * FROM expiry').fetchone(); self.assertEqual(retry['attempts'],1); self.assertGreaterEqual(retry['due'],q['due']+11)
        self.api.fail.clear(); expire_due(self.api,other,retry['due']+1); self.assertEqual(other.db.execute('SELECT COUNT(*) FROM expiry').fetchone()[0],0); other.db.close()
    def test_expiry_disabled(self):
        self.store.set('expiry',0); t=self.store.add(42,'x'); self.do(22,'/start '+t); self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM expiry').fetchone()[0],0)
    def test_expiry_rejects_channel(self):
        with self.assertRaises(ValueError): self.store.schedule(-100123,42,20)
    def test_public_consent(self):
        self.do(22,kind='video'); self.assertFalse(self.records()); self.assertFalse(self.copies())
    def test_private_mode(self):
        self.store.set('mode','private'); self.agree(); self.do(22,kind='video'); self.assertFalse(self.records()); self.do(11,kind='video'); self.assertEqual(len(self.records()),1)
    def test_moderation_approval(self):
        t=self.submit(); self.assertIsNone(self.store.get(t)); self.assertEqual(self.records()[0]['status'],'pending'); self.assertTrue(any(d.get('chat_id')==-100123 and 'reply_markup' in d for m,d in self.api.calls if m=='sendMessage'))
        self.cb(11,'approve:'+t); self.assertIsNotNone(self.store.get(t)); self.do(33,'/start '+t); self.assertEqual(self.store.stats(),(1,1,1))
    def test_untrusted_callback(self):
        t=self.submit(); self.cb(22,'approve:'+t); self.cb(11,'approve:'+t,chat=-100999); self.assertIsNone(self.store.get(t)); self.cb(11,'approve:'+t); self.assertIsNotNone(self.store.get(t))
    def test_reject_and_revoke(self):
        t=self.submit(); self.cb(11,'reject:'+t); self.assertIsNone(self.store.get(t)); self.cb(11,'approve:'+t); self.assertIsNone(self.store.get(t))
    def test_public_mode(self):
        self.store.set('mode','public'); t=self.submit(); self.assertIsNotNone(self.store.get(t)); self.assertEqual(self.copies()[0]['chat_id'],-100123)
    def test_bans(self):
        self.store.set('mode','public'); t=self.submit(); self.cb(11,'askban:'+t); self.assertEqual(self.store.db.execute('SELECT ban FROM users WHERE uid=22').fetchone()[0],'none'); self.cb(11,'banfile:'+t)
        self.do(22,kind='video',unique='u2'); self.assertEqual(len(self.records()),1); self.do(22,'/start '+t); self.assertEqual(self.store.stats()[2],1)
        self.do(11,'/ban 22 full'); self.do(22,'/start '+t); self.assertEqual(self.store.stats()[2],1); self.do(11,'/unban 22'); self.do(22,kind='video',unique='u2'); self.assertEqual(len(self.records()),2)
    def test_nonowner_admin_commands(self):
        t=self.store.add(42,'x'); self.do(22,'/set mode public'); self.do(22,'/revoke '+t); self.do(22,'/stats'); self.assertEqual(self.store.setting('mode'),'approval'); self.assertIsNotNone(self.store.get(t)); self.assertIn('Administrator only',self.api.calls[-1][1]['text'])
    def test_fixed_channel_and_nonprivate(self):
        self.bot.handle(update(11,kind='video',chat_type='group')); self.bot.handle({'channel_post':{'chat':{'id':-100999},'video':{'file_id':'x'}}}); self.assertFalse(self.api.calls)
        with self.assertRaises(ValueError): Store(self.path,-100999)
    def test_duplicate_isolation(self):
        self.store.set('mode','public'); t=self.submit(); self.do(22,kind='video'); self.assertEqual(len(self.records()),1); self.submit(33); self.assertEqual(len(self.records()),2); self.assertNotEqual(t,self.records()[1]['token'])
    def test_quota_and_size(self):
        self.store.set('mode','public'); self.store.set('quota',1); self.store.set('max_mb',1); self.agree(); self.do(22,kind='video',size=2*1048576); self.assertFalse(self.records()); self.do(22,kind='video'); self.do(22,kind='video',unique='u2'); self.assertEqual(len(self.records()),1)
    def test_global_quota(self):
        self.store.set('global_quota',1); self.submit(); self.agree(33); self.do(33,kind='video'); self.assertEqual(len(self.records()),1)
    def test_expired_link(self):
        t=self.store.add(42,'x',expires=int(time.time())-1); self.do(22,'/start '+t); self.assertFalse(self.copies())
    def test_batch_and_revoke(self):
        self.store.set('mode','public'); a=self.submit(); b=self.submit(unique='u2'); self.do(22,'/batch '+a+' '+b); batch=self.store.db.execute('SELECT token FROM batches').fetchone()[0]; self.do(33,'/start '+batch); self.assertEqual(self.store.stats()[2],2); self.store.revoke(a); self.do(33,'/start '+batch); self.assertEqual(self.store.stats()[2],2)
    def test_batch_cannot_use_others(self):
        a=self.submit(); b=self.submit(33); self.cb(11,'approve:'+a); self.cb(11,'approve:'+b); self.do(22,'/batch '+a+' '+b); self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM batches').fetchone()[0],0)
    def test_report_and_resolve(self):
        t=self.store.add(42,'x'); self.do(22,'/report '+t+' unsafe content'); self.do(22,'/report '+t+' again'); rows=self.store.db.execute('SELECT * FROM reports').fetchall(); self.assertEqual(len(rows),1); self.cb(11,'resolve:'+str(rows[0]['id'])); self.assertEqual(self.store.db.execute('SELECT resolved FROM reports').fetchone()[0],1)
    def test_search_and_history(self):
        self.store.add(42,'mine',22); self.store.add(43,'other',33); self.do(22,'/myfiles'); text=self.api.calls[-1][1]['text']; self.assertIn('mine',text); self.assertNotIn('other',text); self.do(22,'/search other'); self.assertIn('No matching',self.api.calls[-1][1]['text'])
    def test_gif_config(self):
        self.do(11,'/welcome_gif'); self.do(11,kind='animation'); self.assertEqual(self.store.setting('welcome_gif'),'file-id'); self.do(22,'/start'); self.assertEqual(self.api.calls[-1][0],'sendAnimation'); self.do(11,'/gifoff'); self.do(22,'/start'); self.assertEqual(self.api.calls[-1][0],'sendMessage')
    def test_settings_validation(self):
        self.do(11,'/set expiry 15'); self.assertEqual(self.store.number('expiry'),15); self.do(11,'/set expiry -1'); self.assertEqual(self.store.number('expiry'),15); self.cb(11,'mode:private',chat=11); self.assertEqual(self.store.setting('mode'),'private')
    def test_failed_delivery(self):
        t=self.store.add(42,'x'); self.api.fail['copyMessage']=APIError(400); self.do(22,'/start '+t); self.assertEqual(self.store.stats()[2],0); self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM expiry').fetchone()[0],0)
    def test_backup(self):
        t=self.store.add(42,'x'); name=self.store.backup(); p=Path(self.path).parent/'backups'/name; conn=sqlite3.connect(p); self.assertEqual(conn.execute('SELECT token FROM files').fetchone()[0],t); self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok'); conn.close()
    def test_real_legacy_schema_migration(self):
        path=str(Path(self.tmp.name)/'legacy.sqlite3'); conn=sqlite3.connect(path); t='a'*32
        conn.executescript('CREATE TABLE config(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE files(token TEXT PRIMARY KEY,message_id INTEGER NOT NULL,name TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,deliveries INTEGER NOT NULL DEFAULT 0,created INTEGER NOT NULL);')
        conn.executemany('INSERT INTO config VALUES (?,?)',[('channel','-100123'),('offset','123')]); conn.execute('INSERT INTO files VALUES (?,?,?,?,?,?)',(t,99,'legacy',1,3,100)); conn.execute('INSERT INTO files VALUES (?,?,?,?,?,?)',('b'*32,100,'revoked',0,1,100)); conn.commit(); conn.close(); migrated=Store(path,-100123)
        self.assertEqual(migrated.get(t),99); self.assertEqual(migrated.offset(),123); self.assertEqual(migrated.stats(),(2,1,4)); self.assertIsNone(migrated.get('b'*32)); migrated.db.close()
    def test_rate_limit(self):
        t=self.store.add(42,'x'); self.bot.handle(update(22,'/start '+t)); self.bot.handle(update(22,'/start '+t)); self.assertEqual(self.store.stats()[2],1)
    def test_bulk_revocation(self):
        self.store.set('mode','public'); t=self.submit(); self.do(11,'/revokeuser 22'); self.assertIsNone(self.store.get(t))
    def test_invalid_token(self):
        self.do(22,'/start get-42'); self.assertFalse(self.copies())

    def test_public_notice_failure_fails_closed(self):
        self.store.set('mode','public'); self.agree()
        original=self.api.call
        def call(method,**data):
            if method=='sendMessage' and data.get('chat_id')==-100123: raise APIError(403)
            return original(method,**data)
        self.api.call=call; self.do(22,kind='video'); r=self.records()[0]; self.assertEqual(r['status'],'pending'); self.assertIsNone(self.store.get(r['token']))
    def test_approval_respects_banned_uploader(self):
        t=self.submit(); self.store.ban(22,'upload'); self.cb(11,'approve:'+t); self.assertIsNone(self.store.get(t))
    def test_report_batch(self):
        a=self.store.add(42,'a',11); b=self.store.add(43,'b',11); batch=self.store.batch(11,[a,b],0); self.do(22,'/report '+batch+' reason'); self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM reports').fetchone()[0],2)

if __name__=='__main__': unittest.main()

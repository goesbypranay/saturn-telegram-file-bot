"""Saturn File Bot, inspired by CodeXBotz File-Sharing-Bot (GPL-3.0)."""
import hashlib
import sys
import threading
from pathlib import Path
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

LOG = logging.getLogger('saturn')
TOKEN_PATTERN = re.compile(r'[A-Za-z0-9_-]{32}')
MEDIA = ('document', 'video', 'audio', 'photo', 'animation', 'voice', 'video_note')

class APIError(Exception):
    def __init__(self, code=0, retry_after=0):
        self.code = code
        self.retry_after = retry_after
        super().__init__(f'Telegram API error {code}')

class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
            raise ValueError('Set a valid BOT_TOKEN in .env')
        self.base = 'https://api.telegram.org/bot' + token + '/'

    def call(self, method, **data):
        req = Request(self.base + method, json.dumps(data).encode(),
                      {'Content-Type': 'application/json'})
        try:
            with urlopen(req, timeout=45) as response:
                result = json.load(response)
        except HTTPError as exc:
            try:
                error = json.load(exc)
                retry = int(error.get('parameters', {}).get('retry_after', 0))
            except (ValueError, TypeError, OSError):
                retry = 0
            raise APIError(exc.code, retry) from None
        except (URLError, OSError, ValueError):
            raise APIError() from None
        if not result.get('ok'):
            raise APIError(result.get('error_code', 0), result.get('parameters', {}).get('retry_after', 0))
        return result['result']


DEFAULTS = {'mode':'approval', 'expiry':'20', 'quota':'10', 'global_quota':'100',
            'max_mb':'512', 'welcome_gif':'', 'link_days':'0'}
PUBLIC = [('start','Welcome or open a file link'),('help','How Saturn works'),('myfiles','Your files'),
          ('search','Search your files'),('batch','Share multiple files'),('id','Your Telegram ID'),
          ('report','Report a shared file'),('privacy','Privacy and upload rules'),('agree','Accept upload rules')]
ADMIN = [('admin','Administrator panel'),('settings','Configure Saturn'),('stats','Usage statistics'),
         ('files','Manage files'),('pending','Review submissions'),('reports','Review reports'),
         ('users','Manage uploaders'),('ban','Ban a user'),('unban','Unban a user'),
         ('revoke','Revoke a sharing link'),('backup','Create local database backup'),
         ('welcome_gif','Set the welcome animation'),('set','Change a setting'),('revokeuser','Revoke uploader links'),('approve','Approve a submission'),('reject','Reject a submission'),('gifoff','Disable welcome animation')]

class Store:
    def __init__(self, path, channel):
        self.path = str(path)
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA busy_timeout=10000')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS files (token TEXT PRIMARY KEY, message_id INTEGER NOT NULL, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, deliveries INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL)')
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO config VALUES ('channel', ?)",(str(channel),))
        if self.setting('channel') != str(channel):
            self.db.close()
            raise ValueError('Storage channel differs from database; do not change it.')
        # Additive migration: existing opaque tokens and message IDs remain untouched.
        cols = {r['name'] for r in self.db.execute('PRAGMA table_info(files)')}
        with self.db:
            for name, spec in {'uploader':'INTEGER NOT NULL DEFAULT 0','status':"TEXT NOT NULL DEFAULT 'approved'",'unique_key':"TEXT NOT NULL DEFAULT ''",'size':'INTEGER NOT NULL DEFAULT 0','expires':'INTEGER NOT NULL DEFAULT 0','notice_id':'INTEGER NOT NULL DEFAULT 0'}.items():
                if name not in cols:
                    self.db.execute(f'ALTER TABLE files ADD COLUMN {name} {spec}')
            self.db.execute("UPDATE files SET status='revoked' WHERE active=0 AND status='approved'")
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS users(uid INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL, seen INTEGER NOT NULL, consent INTEGER NOT NULL DEFAULT 0, ban TEXT NOT NULL DEFAULT 'none');
        CREATE TABLE IF NOT EXISTS expiry(chat INTEGER NOT NULL, mid INTEGER NOT NULL, due REAL NOT NULL, created REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(chat,mid));
        CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, reporter INTEGER NOT NULL, token TEXT NOT NULL REFERENCES files(token), reason TEXT NOT NULL, created INTEGER NOT NULL, resolved INTEGER NOT NULL DEFAULT 0, UNIQUE(reporter,token));
        CREATE TABLE IF NOT EXISTS batches(token TEXT PRIMARY KEY, uploader INTEGER NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS batch_items(batch TEXT NOT NULL REFERENCES batches(token), position INTEGER NOT NULL, file TEXT NOT NULL REFERENCES files(token), PRIMARY KEY(batch,position));
        CREATE TABLE IF NOT EXISTS upload_events(uid INTEGER NOT NULL, created INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS events_time ON upload_events(created,uid);
        CREATE INDEX IF NOT EXISTS files_owner ON files(uploader,created);
        CREATE INDEX IF NOT EXISTS files_unique ON files(uploader,unique_key);
        CREATE INDEX IF NOT EXISTS expiry_due ON expiry(due);
        ''')
        with self.db:
            self.db.executemany('INSERT OR IGNORE INTO config VALUES (?,?)', DEFAULTS.items())
            self.db.execute('PRAGMA user_version=2')

    def setting(self,key):
        row=self.db.execute('SELECT value FROM config WHERE key=?',(key,)).fetchone()
        return row[0] if row else DEFAULTS.get(key)
    def set(self,key,value):
        with self.db:
            self.db.execute('INSERT INTO config VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,str(value)))
    def number(self,key): return int(self.setting(key))
    def user(self, sender):
        uid=sender['id']; name=' '.join(' '.join(str(sender.get(k,'')).split()) for k in ('first_name','last_name')).strip()[:120]
        with self.db:
            self.db.execute('INSERT INTO users(uid,name,username,seen) VALUES (?,?,?,?) ON CONFLICT(uid) DO UPDATE SET name=excluded.name, username=excluded.username,seen=excluded.seen',(uid,name,str(sender.get('username',''))[:80],int(time.time())))
        return self.db.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone()
    def ban(self,uid,kind):
        with self.db:
            self.db.execute("INSERT INTO users(uid,name,username,seen,ban) VALUES (?,'','',?,?) ON CONFLICT(uid) DO UPDATE SET ban=excluded.ban",(uid,int(time.time()),kind))
    def consent(self,uid):
        with self.db: self.db.execute('UPDATE users SET consent=1 WHERE uid=?',(uid,))
    def add(self,message_id,name,uploader=0,status='approved',unique_key='',size=0,expires=0):
        token=secrets.token_urlsafe(24)
        with self.db:
            self.db.execute('INSERT INTO files(token,message_id,name,created,active,uploader,status,unique_key,size,expires) VALUES (?,?,?,?,?,?,?,?,?,?)',(token,message_id,name,int(time.time()),int(status=='approved'),uploader,status,unique_key,size,expires))
        return token
    def record(self,token):
        if not TOKEN_PATTERN.fullmatch(token): return None
        return self.db.execute('SELECT * FROM files WHERE token=?',(token,)).fetchone()
    def get(self,token):
        r=self.record(token)
        return r['message_id'] if r and r['active'] and r['status']=='approved' and (not r['expires'] or r['expires']>time.time()) else None
    def transition(self,token,old,new):
        with self.db:
            return self.db.execute('UPDATE files SET status=?,active=? WHERE token=? AND status=?',(new,int(new=='approved'),token,old)).rowcount==1
    def revoke(self,token):
        with self.db:
            n=self.db.execute("UPDATE files SET active=0,status='revoked' WHERE token=? AND status IN ('approved','pending')",(token,)).rowcount
            n+=self.db.execute('UPDATE batches SET active=0 WHERE token=? AND active=1',(token,)).rowcount
            return bool(n)
    def revoke_user(self,uid):
        with self.db:
            n=self.db.execute("UPDATE files SET active=0,status='revoked' WHERE uploader=? AND status IN ('approved','pending')",(uid,)).rowcount
            self.db.execute('UPDATE batches SET active=0 WHERE uploader=?',(uid,))
        return n
    def delivered(self,token):
        with self.db: self.db.execute('UPDATE files SET deliveries=deliveries+1 WHERE token=?',(token,))
    def stats(self):
        return tuple(self.db.execute('SELECT COUNT(*),COALESCE(SUM(CASE WHEN active=1 AND (expires=0 OR expires>?) THEN 1 ELSE 0 END),0),COALESCE(SUM(deliveries),0) FROM files',(int(time.time()),)).fetchone())
    def offset(self):
        val=self.setting('offset'); return int(val) if val is not None else None
    def save_offset(self,offset): self.set('offset',offset)
    def duplicate(self,uid,key):
        if not key: return None
        return self.db.execute("SELECT * FROM files WHERE uploader=? AND unique_key=? AND (status='pending' OR (status='approved' AND active=1 AND (expires=0 OR expires>?))) ORDER BY created DESC LIMIT 1",(uid,key,int(time.time()))).fetchone()
    def reserve_upload(self,uid):
        now=int(time.time())
        with self.db:
            self.db.execute('DELETE FROM upload_events WHERE created<?',(now-86400,))
            total, own=self.db.execute('SELECT COUNT(*),COALESCE(SUM(uid=?),0) FROM upload_events',(uid,)).fetchone()
            pending=self.db.execute("SELECT COUNT(*) FROM files WHERE status='pending'").fetchone()[0]
            g, q = self.number('global_quota'), self.number('quota')
            if (g and total>=g) or (q and own>=q) or pending>=200: return False
            self.db.execute('INSERT INTO upload_events VALUES (?,?)',(uid,now))
        return True
    def list_files(self,uid=None,query='',page=1,status=None):
        clauses=['1=1']; args=[]
        if uid is not None: clauses.append('uploader=?'); args.append(uid)
        if query: clauses.append('instr(lower(name),lower(?))>0'); args.append(query[:100])
        if status: clauses.append('status=?'); args.append(status)
        return self.db.execute('SELECT * FROM files WHERE '+' AND '.join(clauses)+' ORDER BY rowid DESC LIMIT 8 OFFSET ?',(*args,(page-1)*8)).fetchall()
    def recent(self):
        return self.db.execute('SELECT token,name,deliveries FROM files WHERE active=1 ORDER BY rowid DESC LIMIT 10').fetchall()
    def batch(self,uid,tokens,expires):
        token=secrets.token_urlsafe(24)
        with self.db:
            self.db.execute('INSERT INTO batches VALUES (?,?,?,?,1)',(token,uid,int(time.time()),expires))
            self.db.executemany('INSERT INTO batch_items VALUES (?,?,?)',[(token,i,t) for i,t in enumerate(tokens)])
        return token
    def batch_items(self,token):
        if not TOKEN_PATTERN.fullmatch(token): return None
        row=self.db.execute('SELECT * FROM batches WHERE token=? AND active=1 AND (expires=0 OR expires>?)',(token,int(time.time()))).fetchone()
        if not row: return None
        return [r[0] for r in self.db.execute('SELECT file FROM batch_items WHERE batch=? ORDER BY position',(token,))]
    def schedule(self,chat,mid,delay):
        if chat<=0 or mid<=0 or not 0<delay<=86400: raise ValueError('Invalid private delivery deletion target')
        now=time.time()
        with self.db: self.db.execute('INSERT OR REPLACE INTO expiry(chat,mid,due,created,attempts) VALUES (?,?,?,?,0)',(chat,mid,now+delay,now))
    def report(self,uid,token,reason):
        with self.db:
            cur=self.db.execute('INSERT OR IGNORE INTO reports(reporter,token,reason,created) VALUES (?,?,?,?)',(uid,token,reason[:500],int(time.time())))
            return cur.lastrowid if cur.rowcount else None
    def backup(self):
        folder=Path(self.path).parent/'backups'; folder.mkdir(mode=0o700,exist_ok=True)
        path=folder/(time.strftime('saturn-%Y%m%d-%H%M%S',time.gmtime())+'-'+secrets.token_hex(3)+'.sqlite3')
        tmp=path.with_suffix('.tmp')
        dest=sqlite3.connect(tmp)
        try: self.db.backup(dest)
        finally: dest.close()
        os.chmod(tmp,0o600); os.replace(tmp,path)
        for old in sorted(folder.glob('saturn-*.sqlite3'),reverse=True)[14:]: old.unlink()
        return path.name


def expire_due(api,store,now=None):
    now=time.time() if now is None else now
    rows=store.db.execute('SELECT * FROM expiry WHERE due<=? ORDER BY due LIMIT 30',(now,)).fetchall()
    for r in rows:
        key=(r['chat'],r['mid'])
        # Only bot-sent private chat copies are entered into this queue.
        if r['chat']<=0 or r['mid']<=0 or now-r['created']>=47*3600:
            LOG.warning('Delivery deletion window exceeded')
        else:
            try:
                api.call('deleteMessage',chat_id=key[0],message_id=key[1])
            except APIError as exc:
                if exc.code not in (400,403):
                    with store.db: store.db.execute('UPDATE expiry SET due=?,attempts=attempts+1 WHERE chat=? AND mid=?',(now+max(exc.retry_after,min(300,2**min(r['attempts']+1,8))),*key))
                    continue
                LOG.warning('Delivery deletion unavailable: %s',exc.code)
        with store.db: store.db.execute('DELETE FROM expiry WHERE chat=? AND mid=?',key)


def maintenance(api,path,channel,stop):
    store=Store(path,channel)
    next_backup_attempt=0
    try:
        while not stop.is_set():
            try:
                expire_due(api,store)
                if time.time()>=next_backup_attempt and int(store.setting('last_backup') or 0)<time.time()-86400:
                    next_backup_attempt=time.time()+3600
                    store.backup(); store.set('last_backup',int(time.time()))
            except Exception as exc: LOG.warning('Maintenance failed: %s',type(exc).__name__)
            stop.wait(1)
    finally: store.db.close()


def keyboard(*rows):
    return {'inline_keyboard':[[{'text':label,'callback_data':data} for label,data in row] for row in rows]}

RULES=('Upload only files you own or are authorized to share. No illegal, abusive, or prohibited content. '
       'The operator can review your media, Telegram ID, display name and username in the private storage channel. '
       'Anyone holding an approved link can receive the file. Reporting and revocation do not recall copies already saved. '
       'Use /agree to accept these rules before uploading.')

class FileBot:
    def __init__(self,api,store,owner,channel,username):
        self.api,self.store=api,store; self.owner,self.channel,self.username=owner,channel,username
        self.recent_requests={}; self.gif_until=0
    def link(self,token): return f'https://t.me/{self.username}?start={token}'
    def token(self,value): return value.removeprefix(f'https://t.me/{self.username}?start=')
    def send(self,chat,text,**kwargs):
        return self.api.call('sendMessage',chat_id=chat,text=text[:4000],link_preview_options={'is_disabled':True},**kwargs)
    def notify(self,chat,text,**kwargs):
        try: return self.send(chat,text,**kwargs)
        except APIError as exc: LOG.warning('Notification failed: %s',exc.code); return None
    def limit(self,uid,kind,seconds=2):
        now=time.monotonic(); key=(uid,kind)
        if now-self.recent_requests.get(key,-100)<seconds: return False
        if len(self.recent_requests)>=8192:
            self.recent_requests={k:v for k,v in self.recent_requests.items() if now-v<60}
            if len(self.recent_requests)>=8192: return False
        self.recent_requests[key]=now; return True
    def welcome(self,uid):
        mode=self.store.setting('mode')
        text='🪐 Welcome to Saturn!\nOpen a sharing link to receive a file.\n'
        if uid==self.owner: text+='Send media to create a link. Use /admin for controls.'
        elif mode=='private': text+='Public uploads are currently disabled. Use /help for more.'
        else: text+='You can submit files for sharing. Read /privacy and use /agree first. /help explains the process.'
        gif=self.store.setting('welcome_gif')
        if gif:
            try: return self.api.call('sendAnimation',chat_id=uid,animation=gif,caption=text)
            except APIError as exc: LOG.warning('Welcome animation failed: %s',exc.code)
        return self.send(uid,text)
    def deliver(self,uid,token):
        if not self.limit(uid,'delivery'): return
        items=self.store.batch_items(token) or [token]
        if not all(self.store.get(t) is not None for t in items): return self.send(uid,'This link is invalid, expired, revoked or awaiting approval. Check the original post for a valid link.')
        delay=self.store.number('expiry'); done=0
        if delay:
            self.send(uid,f'Delivered messages are scheduled for removal from this chat after {delay} seconds. This does not erase downloaded copies or the original. Save only files you are authorized to retain.')
        for t in items:
            mid=self.store.get(t)
            if mid is None: break
            try: result=self.api.call('copyMessage',chat_id=uid,from_chat_id=self.channel,message_id=mid)
            except APIError as exc:
                self.notify(uid,f'Delivered {done} of {len(items)} files. Telegram could not deliver the rest. Try again later.'); return
            if delay: self.store.schedule(uid,result['message_id'],delay)
            self.store.delivered(t); done+=1
        return done
    def moderation_notice(self,token):
        r=self.store.record(token); u=self.store.db.execute('SELECT * FROM users WHERE uid=?',(r['uploader'],)).fetchone()
        if not u: return
        text=f"Public submission • {r['status']}\nSender: {u['name']}\nUsername: @{u['username'] or '(none)'}\nTelegram ID: {u['uid']}\nFile: {r['name'][:150]} ({r['size']/1048576:.1f} MiB)\nStorage message: {r['message_id']}\nReference: {token}"
        keys=keyboard([('Approve','approve:'+token),('Reject / revoke','reject:'+token)],[('Ban uploads','askban:'+token),('User details','user:'+token)])
        result=self.notify(self.channel,text,reply_markup=keys,disable_notification=True,reply_parameters={'message_id':r['message_id'],'allow_sending_without_reply':True})
        if result and 'message_id' in result:
            with self.store.db: self.store.db.execute('UPDATE files SET notice_id=? WHERE token=?',(result['message_id'],token))
            return True
        return False
    def upload(self,uid,user,msg,kind):
        owner=uid==self.owner; mode=self.store.setting('mode')
        media=msg[kind]; media=media[-1] if isinstance(media,list) and media else media
        if not isinstance(media,dict): return self.send(uid,'Unsupported file.')
        if owner and self.gif_until>time.monotonic() and kind=='animation':
            self.store.set('welcome_gif',media['file_id']); self.gif_until=0; return self.send(uid,'Welcome GIF saved.')
        if not owner and not self.limit(uid,'upload',1): return self.send(uid,'Please wait a moment before submitting another file.')
        if not owner:
            if user['ban']!='none': return self.send(uid,'Your upload access is disabled.')
            if mode=='private': return self.send(uid,'Public uploads are currently disabled. You can still receive files via sharing links.')
            if not user['consent']: return self.send(uid,RULES)
        name=str(media.get('file_name') or kind)[:180]; size=int(media.get('file_size') or 0)
        if not owner and (size<=0 or (self.store.number('max_mb') and size>self.store.number('max_mb')*1048576)): return self.send(uid,'File size is unavailable or exceeds the public upload limit.')
        # Scope duplicates to the uploader and exact media type/caption. Never reuse another uploader's approval.
        raw=media.get('file_unique_id',''); caption=str(msg.get('caption','')) if owner else ''
        key=hashlib.sha256((kind+'\0'+raw+'\0'+caption).encode()).hexdigest() if raw else ''
        dup=self.store.duplicate(uid,key)
        if dup: return self.send(uid,'Already submitted. Awaiting review.' if dup['status']=='pending' else 'Already saved.\n'+self.link(dup['token']))
        if not owner and not self.store.reserve_upload(uid): return self.send(uid,'Upload quota or review capacity reached. Try again later.')
        data={'chat_id':self.channel,'from_chat_id':uid,'message_id':msg['message_id'],'disable_notification':True}
        if not owner and kind in ('photo','video','document','audio','animation','voice'): data['caption']='' # avoid distributing unreviewed captions/links
        try: result=self.api.call('copyMessage',**data)
        except APIError as exc: return self.send(uid,'Could not save the file. Check file restrictions and try again later.')
        status='approved' if owner or mode=='public' else 'pending'
        days=self.store.number('link_days'); expires=int(time.time())+days*86400 if days and status=='approved' else 0
        token=self.store.add(result['message_id'],name,uid,status,key,size,expires)
        if not owner:
            logged=self.moderation_notice(token)
            if not logged and status=='approved':
                self.store.transition(token,'approved','pending'); status='pending'
        return self.send(uid,'File saved.\n\n'+self.link(token) if status=='approved' else 'File submitted for review. Saturn will send your sharing link if it is approved.')
    def list_message(self,rows,admin=False):
        lines=[]
        for r in rows:
            status=r['status']; live=self.store.get(r['token']) is not None
            if status=='approved' and not live: status='expired'
            lines.append(f"{r['name'][:70]} • {status} • {r['deliveries']} deliveries\n"+(self.link(r['token']) if live else (r['token'] if admin else '')))
        return '\n\n'.join(lines) or 'No matching files.'
    def settings(self,uid):
        s=self.store.setting
        return self.send(uid,f"Saturn settings\nUpload mode: {s('mode')}\nChat copy expiry: {s('expiry')}s (0 = off)\nDaily public uploads/user: {s('quota') if s('quota') != '0' else 'Unlimited'}\nDaily total public uploads: {s('global_quota') if s('global_quota') != '0' else 'Unlimited'}\nPublic file max: {s('max_mb') + ' MiB' if s('max_mb') != '0' else 'Unlimited'}\nNew link lifetime: {s('link_days')} days (0 = unlimited)\nWelcome GIF: {'set' if s('welcome_gif') else 'not set'}\n\n/set KEY VALUE to adjust exact values. /welcome_gif to set animation.",reply_markup=keyboard([('Private','mode:private'),('Review','mode:approval'),('Public','mode:public')],[('Expiry off','expiry:0'),('15s','expiry:15'),('20s','expiry:20'),('60s','expiry:60')],[('Refresh','settings:open')]))
    def change(self,key,value):
        ranges={'expiry':(0,86400),'quota':(0,100),'global_quota':(0,1000),'max_mb':(0,2000),'link_days':(0,365)}
        if key=='mode' and value in ('private','approval','public'): pass
        elif key in ranges and value.isdecimal() and len(value)<=8 and ranges[key][0]<=int(value)<=ranges[key][1]: pass
        else: return False
        self.store.set(key,value); return True
    def admin_panel(self,uid):
        return self.send(uid,'🪐 Saturn administration\n/settings — upload modes, limits and expiry\n/pending — review queue\n/reports — reports\n/users — uploaders\n/files — files\n/stats — usage\n/backup — local backup\n/help — complete commands',reply_markup=keyboard([('Settings','settings:open'),('Pending','panel:pending')],[('Reports','panel:reports'),('Stats','panel:stats')],[('Disable public uploads','mode:private')]))
    def moderate(self,action,token):
        r=self.store.record(token)
        if not r: return 'Unknown file.'
        uid=r['uploader']
        if action=='approve':
            u=self.store.db.execute('SELECT ban FROM users WHERE uid=?',(uid,)).fetchone()
            if u and u['ban']!='none': return 'Uploader is banned; unban before approval.'
            days=self.store.number('link_days')
            with self.store.db:
                updated=self.store.db.execute("UPDATE files SET status='approved',active=1,expires=? WHERE token=? AND status='pending'",(int(time.time())+days*86400 if days else 0,token)).rowcount
            if not updated: return 'File is not pending.'
            self.notify(uid,'Your submission was approved.\n'+self.link(token)); return 'Approved.'
        if action=='reject':
            if not self.store.revoke(token): return 'File is already inactive.'
            if uid: self.notify(uid,'Your submission was declined or its sharing link was revoked.')
            return 'Link disabled. Review/remove the stored message in the channel if needed.'
        return 'Unknown action.'
    def user_details(self,uid):
        r=self.store.db.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone()
        if not r: return 'Unknown user.'
        count=self.store.db.execute('SELECT COUNT(*) FROM files WHERE uploader=?',(uid,)).fetchone()[0]
        return f"{r['name']} | @{r['username']}\nID: {uid}\nBan: {r['ban']}\nFiles: {count}"
    def callback(self,c):
        sender=c.get('from') or {}; msg=c.get('message') or {}; chat=msg.get('chat') or {}; cid=c.get('id')
        if not cid: return
        if sender.get('id')!=self.owner or chat.get('id') not in (self.owner,self.channel):
            return self.api.call('answerCallbackQuery',callback_query_id=cid,text='Administrator only.',show_alert=True)
        a,_,v=str(c.get('data','')).partition(':')
        self.api.call('answerCallbackQuery',callback_query_id=cid)
        if a in ('mode','expiry'):
            if self.change(a,v): return self.settings(self.owner)
        elif a=='settings': return self.settings(self.owner)
        elif a=='panel' and v in ('pending','reports','stats'): return self.command(self.owner,'/'+v,'',True)
        elif a in ('approve','reject'): return self.send(self.owner,self.moderate(a,v))
        elif a in ('user','askban','banfile'):
            r=self.store.record(v)
            if not r or not r['uploader'] or r['uploader']==self.owner: return self.send(self.owner,'No eligible uploader.')
            uid=r['uploader']
            if a=='user': return self.send(self.owner,self.user_details(uid))
            if a=='askban': return self.send(self.owner,f'Ban uploads from {uid}?',reply_markup=keyboard([('Confirm upload ban','banfile:'+v)]))
            self.store.ban(uid,'upload'); return self.send(self.owner,f'Upload ban applied to {uid}. /revokeuser {uid} disables their existing links.')
        elif a=='resolve' and v.isdecimal() and len(v)<19:
            with self.store.db: self.store.db.execute('UPDATE reports SET resolved=1 WHERE id=?',(int(v),))
            return self.send(self.owner,'Report marked resolved.')
    def command(self,uid,cmd,arg,owner):
        if cmd=='/start': return self.deliver(uid,arg) if arg else self.welcome(uid)
        if cmd=='/help':
            cmds=PUBLIC+ADMIN if owner else PUBLIC
            text='Open a valid sharing link or submit authorized files when uploads are enabled.\n'+ '\n'.join('/'+c+' — '+d for c,d in cmds)
            if owner: text+='\n/set KEY VALUE · /revokeuser ID · /approve TOKEN · /reject TOKEN · /gifoff\n/files [page] · /search NAME · /batch TOKEN TOKEN ...'
            return self.send(uid,text)
        if cmd=='/privacy': return self.send(uid,RULES+'\nSaturn stores upload metadata, sharing records, bans, reports and delivery counts in its database. Contact the operator via /report with the relevant link for removal requests.')
        if cmd=='/agree': self.store.consent(uid); return self.send(uid,'Rules accepted. Public submissions are subject to the current upload policy.')
        if cmd=='/id': return self.send(uid,str(uid))
        if cmd in ('/myfiles','/search','/files'):
            if cmd=='/files' and not owner: return self.send(uid,'Administrator only. Use /myfiles.')
            page=int(arg) if cmd!='/search' and arg.isdecimal() and len(arg)<5 else 1
            rows=self.store.list_files(None if owner and cmd!='/myfiles' else uid,arg if cmd=='/search' else '',max(1,page))
            return self.send(uid,self.list_message(rows,owner))
        if cmd=='/batch':
            tokens=list(dict.fromkeys(self.token(x) for x in arg.split()))
            u=self.store.db.execute('SELECT ban FROM users WHERE uid=?',(uid,)).fetchone()
            if not owner and (self.store.setting('mode')=='private' or (u and u[0]!='none')): return self.send(uid,'Batch sharing is disabled for your account.')
            if not 2<=len(tokens)<=10: return self.send(uid,'Use /batch followed by 2–10 of your own active links or tokens.')
            if not self.limit(uid,'batch',10): return self.send(uid,'Try again shortly.')
            if not owner and self.store.db.execute('SELECT COUNT(*) FROM batches WHERE uploader=? AND created>?',(uid,int(time.time())-86400)).fetchone()[0]>=20: return self.send(uid,'Daily batch limit reached.')
            if not all(self.store.get(t) and (owner or self.store.record(t)['uploader']==uid) for t in tokens): return self.send(uid,'All files must be active and belong to you.')
            days=self.store.number('link_days'); t=self.store.batch(uid,tokens,int(time.time())+days*86400 if days else 0)
            return self.send(uid,'Batch link:\n'+self.link(t))
        if cmd=='/report':
            p=arg.split(maxsplit=1); token=self.token(p[0]) if p else ''
            items=self.store.batch_items(token) or ([token] if self.store.record(token) else [])
            if len(p)!=2 or not items: return self.send(uid,'Use /report FILE_OR_BATCH_LINK reason.')
            if not self.limit(uid,'report',30): return self.send(uid,'Please wait before another report.')
            count=self.store.db.execute('SELECT COUNT(*) FROM reports WHERE reporter=? AND created>?',(uid,int(time.time())-86400)).fetchone()[0]
            if count+len(items)>20: return self.send(uid,'Daily reporting limit reached.')
            added=0
            for item in items:
                rid=self.store.report(uid,item,p[1])
                if not rid: continue
                added+=1
                self.notify(self.channel,f'Report #{rid}\nReporter ID: {uid}\nFile: {item}\nReason: {p[1][:500]}',reply_markup=keyboard([('Revoke file','reject:'+item),('Resolve','resolve:'+str(rid))]),disable_notification=True)
            return self.send(uid,'Report received. Thank you.' if added else 'You already reported these files.')
        if not owner: return self.send(uid,'Administrator only.' if cmd.lstrip('/') in {x[0] for x in ADMIN}|{'set','approve','reject','revokeuser','gifoff'} else 'Use /help for available commands.')
        if cmd=='/admin': return self.admin_panel(uid)
        if cmd=='/settings': return self.settings(uid)
        if cmd=='/set':
            p=arg.split(); return self.send(uid,'Setting updated.' if len(p)==2 and self.change(*p) else 'Invalid setting. Use /settings. Expiry: 0–86400s; quota: 0–100; global_quota: 0–1000; max_mb: 0–2000 (0 = unlimited); link_days: 0–365; mode: private/approval/public.')
        if cmd=='/stats':
            total,active,deliveries=self.store.stats(); n=lambda q:self.store.db.execute(q).fetchone()[0]
            pending=n("SELECT COUNT(*) FROM files WHERE status='pending'")
            return self.send(uid,f"Files: {total}\nActive links: {active}\nSuccessful deliveries: {deliveries}\nUsers: {n('SELECT COUNT(*) FROM users')}\nPending: {pending}\nOpen reports: {n('SELECT COUNT(*) FROM reports WHERE resolved=0')}\nBatches: {n('SELECT COUNT(*) FROM batches WHERE active=1')}\nScheduled removals: {n('SELECT COUNT(*) FROM expiry')}")
        if cmd=='/pending':
            rows=self.store.list_files(status='pending',page=max(1,int(arg)) if arg.isdecimal() and len(arg)<5 else 1)
            return self.send(uid,self.list_message(rows,True)+'\n/approve TOKEN or /reject TOKEN')
        if cmd in ('/approve','/reject'): return self.send(uid,self.moderate(cmd[1:],self.token(arg)))
        if cmd=='/revoke': return self.send(uid,'Link revoked.' if self.store.revoke(self.token(arg)) else 'No matching active link.')
        if cmd=='/reports':
            rows=self.store.db.execute('SELECT * FROM reports WHERE resolved=0 ORDER BY id DESC LIMIT 5').fetchall()
            for r in rows: self.send(uid,f"Report #{r['id']} from {r['reporter']}\n{r['reason']}\n{r['token']}",reply_markup=keyboard([('Revoke file','reject:'+r['token']),('Resolve','resolve:'+str(r['id']))]))
            if not rows: return self.send(uid,'No open reports.')
            return
        if cmd=='/users':
            if arg.isdecimal() and len(arg)<19: return self.send(uid,self.user_details(int(arg)))
            rows=self.store.db.execute('SELECT * FROM users ORDER BY seen DESC LIMIT 10').fetchall()
            return self.send(uid,'\n'.join(f"{r['uid']} | {r['name'][:40]} | {r['ban']}" for r in rows) or 'No users.')
        if cmd in ('/ban','/unban','/revokeuser'):
            p=arg.split()
            if not p or not p[0].isdecimal() or len(p[0])>18 or int(p[0]) in (0,self.owner): return self.send(uid,'Provide a valid non-owner Telegram user ID.')
            target=int(p[0])
            if cmd=='/revokeuser': return self.send(uid,f'Revoked {self.store.revoke_user(target)} file links and associated batches.')
            kind='none' if cmd=='/unban' else (p[1] if len(p)>1 else 'upload')
            if kind not in ('none','upload','full') or (cmd=='/ban' and kind=='none'): return self.send(uid,'Use /ban ID upload or /ban ID full.')
            self.store.ban(target,kind); return self.send(uid,f'User {target}: {kind}. Existing links remain until revoked.')
        if cmd=='/backup': return self.send(uid,'Local backup created: '+self.store.backup()+'\nKeep an off-server copy as well.')
        if cmd=='/welcome_gif': self.gif_until=time.monotonic()+120; return self.send(uid,'Send an animation (GIF) within 2 minutes. It will be used for the welcome message, not registered as a file.')
        if cmd=='/gifoff': self.store.set('welcome_gif',''); self.gif_until=0; return self.send(uid,'Welcome animation disabled.')
        return self.send(uid,'Unknown command. Use /help.')
    def handle(self,update):
        if 'callback_query' in update: return self.callback(update['callback_query'])
        msg=update.get('message') or {}; chat=msg.get('chat') or {}; sender=msg.get('from') or {}; uid=sender.get('id')
        if chat.get('type')!='private' or not uid or chat.get('id')!=uid or sender.get('is_bot'): return
        owner=uid==self.owner; user=self.store.user(sender)
        parts=(msg.get('text') or '').split(maxsplit=1); cmd=parts[0].split('@')[0].lower() if parts else ''; arg=parts[1].strip() if len(parts)>1 else ''
        if not owner and not self.limit(uid,'message',0.35): return
        if not owner and user['ban']=='full' and cmd not in ('/privacy','/help','/report','/id'): return self.send(uid,'Your access to Saturn is disabled.')
        if cmd.startswith('/'): return self.command(uid,cmd,arg,owner)
        kind=next((k for k in MEDIA if msg.get(k)),None)
        if kind: return self.upload(uid,user,msg,kind)
        return self.send(uid,'Send supported media or open a sharing link. Use /help.')


def main():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    path=os.environ.get('DB_PATH','/data/files.sqlite3')
    try:
        owner=int(os.environ['OWNER_ID']); channel=int(os.environ['STORAGE_CHANNEL_ID'])
        if owner<=0 or not str(channel).startswith('-100'): raise ValueError('Invalid owner or storage channel ID')
        store=Store(path,channel)
        # Legacy 0.1.0 could only accept uploads from the owner.
        with store.db: store.db.execute('UPDATE files SET uploader=? WHERE uploader=0',(owner,))
        if len(sys.argv)>1 and sys.argv[1]=='backup': print(store.backup()); return
        api=Telegram(os.environ['BOT_TOKEN']); me=api.call('getMe'); username=me['username']
        storage=api.call('getChat',chat_id=channel)
        if storage.get('type')!='channel' or storage.get('username') or storage.get('has_protected_content'): raise ValueError('Use the original private storage channel without content protection.')
        member=api.call('getChatMember',chat_id=channel,user_id=me['id'])
        if member.get('status')!='administrator' or not member.get('can_post_messages'): raise ValueError('Bot needs storage channel posting permission.')
        api.call('deleteWebhook',drop_pending_updates=False)
        for commands,scope in [(PUBLIC,{'type':'default'}),(PUBLIC,{'type':'all_private_chats'}),(PUBLIC+ADMIN,{'type':'chat','chat_id':owner})]:
            try: api.call('setMyCommands',commands=[{'command':c,'description':d} for c,d in commands],scope=scope)
            except APIError as exc: LOG.warning('Command menu update failed: %s',exc.code)
    except (KeyError,ValueError,APIError,sqlite3.Error) as exc:
        LOG.error('Startup failed: %s',str(exc) if isinstance(exc,(ValueError,APIError)) else type(exc).__name__); raise SystemExit(1) from None
    stop=threading.Event(); worker=threading.Thread(target=maintenance,args=(api,path,channel,stop),daemon=True); worker.start()
    app=FileBot(api,store,owner,channel,username); offset=store.offset(); LOG.info('Saturn 2.0.0 @%s started',username)
    try:
        while True:
            try:
                params={'timeout':25,'allowed_updates':['message','callback_query'],'limit':25}
                if offset is not None: params['offset']=offset
                for update in api.call('getUpdates',**params):
                    try: app.handle(update)
                    except APIError as exc:
                        LOG.warning('Request failed: %s',exc)
                        if exc.retry_after: time.sleep(min(exc.retry_after,60))
                    except Exception as exc: LOG.error('Update failed: %s',type(exc).__name__)
                    offset=update['update_id']+1; store.save_offset(offset)
            except APIError as exc:
                LOG.warning('Polling failed: %s',exc); time.sleep(min(max(exc.retry_after,3),60))
    finally: stop.set(); worker.join(timeout=2); store.db.close()

if __name__=='__main__': main()

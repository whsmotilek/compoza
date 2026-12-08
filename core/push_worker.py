"""APNs delivery: private payloads, access recheck, bounded explicit retries.
Unknown network outcomes are held instead of blindly resending an alert.
"""
import base64,fcntl,json,os,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from .main import connect

_JWT=None

def configured():return all(os.environ.get(k) for k in ('COMPOZA_APNS_KEY_PATH','COMPOZA_APNS_KEY_ID','COMPOZA_APNS_TEAM_ID')) and Path(os.environ['COMPOZA_APNS_KEY_PATH']).is_file()

def bearer():
    global _JWT
    now=int(time.time())
    if _JWT and now-_JWT[0]<1200:return _JWT[1]
    from cryptography.hazmat.primitives import serialization,hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    def enc(x):return base64.urlsafe_b64encode(x).rstrip(b'=')
    header=enc(json.dumps({'alg':'ES256','kid':os.environ['COMPOZA_APNS_KEY_ID']},separators=(',',':')).encode());payload=enc(json.dumps({'iss':os.environ['COMPOZA_APNS_TEAM_ID'],'iat':now},separators=(',',':')).encode());message=header+b'.'+payload
    key=serialization.load_pem_private_key(Path(os.environ['COMPOZA_APNS_KEY_PATH']).read_bytes(),password=None)
    r,s=decode_dss_signature(key.sign(message,ec.ECDSA(hashes.SHA256())))
    token=(message+b'.'+enc(r.to_bytes(32,'big')+s.to_bytes(32,'big'))).decode();_JWT=(now,token);return token

def authorized(c,d,n):
    u=c.execute('SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires>? AND u.active=1 AND u.login_enabled=1 AND u.archived=0',(d['session_hash'],int(time.time()))).fetchone()
    if not u or u['id']!=n['user_id'] or d['user_id']!=n['user_id']:return False
    from .permissions import has
    if not has(c,u,'projects') or not has(c,u,'tasks'):return False
    from .reminders import KINDS,active_items
    if n['kind'] in KINDS:return bool(active_items(c,u,n,for_push=True))
    t=c.execute('SELECT * FROM tasks WHERE id=? AND archived=0',(n['task_id'],)).fetchone()
    if not t:return False
    p=c.execute('SELECT * FROM projects WHERE id=?',(t['project_id'],)).fetchone()
    if not p:return False
    if not (u['role'] in ('owner','admin') or u['id'] in (p['designer_id'],p['foreman_id']) or c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(p['id'],u['id'])).fetchone()):return False
    return u['role']!='master' or t['assignee_id']==u['id'] or bool(c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(t['id'],u['id'])).fetchone())

def transmit(d,n):
    import httpx
    host='api.sandbox.push.apple.com' if d['environment']=='sandbox' else 'api.push.apple.com'
    topic=os.environ.get('COMPOZA_APNS_TOPIC','studio.kompoza.workspace')
    payload={'aps':{'alert':{'title':'Kompoza','body':'Есть обновление по вашей задаче. Откройте систему, чтобы посмотреть.'},'sound':'default','thread-id':'kompoza-tasks'},'task_id':n['task_id'],'user_id':n['user_id'],'notification_id':n['id']}
    from .reminders import KINDS
    if n['kind'] in KINDS:
        payload['task_id']=-n['id']  # Existing native bridge passes signed IDs to the web router.
        payload['aps']['alert']['body']={'morning_digest':'Готова ваша утренняя сводка.','deadline_tomorrow':'Проверьте задачи со сроком на завтра.','deadline_today':'Проверьте задачи со сроком на сегодня.','review_waiting':'Есть результат, который ожидает вашей приемки.'}[n['kind']]
    headers={'authorization':'bearer '+bearer(),'apns-topic':topic,'apns-push-type':'alert','apns-priority':'10','apns-expiration':str(int(time.time())+3600),'apns-id':str(uuid.uuid5(uuid.NAMESPACE_URL,str(n['id'])+':'+d['installation_id'])),'apns-collapse-id':'task-'+str(n['task_id'])}
    if n['kind'] in KINDS:headers['apns-collapse-id']='reminder-'+n['kind']+'-'+str(n['user_id'] if n['kind']=='morning_digest' else n['task_id'])
    with httpx.Client(http2=True,timeout=10) as client:
        r=client.post('https://'+host+'/3/device/'+d['token'],headers=headers,json=payload)
    try:reason=r.json().get('reason','')
    except ValueError:reason=''
    return r.status_code,reason

def dispatch(path,transport=None):
    if transport is None and not configured():return {'configured':False}
    transport=transport or transmit;sent=0;held=0;now=int(time.time())
    lock=Path(path).with_suffix('.push.lock')
    with lock.open('a') as f:
        os.chmod(lock,0o600)
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'busy':True}
        with connect(path) as c:
            # Register only fresh, unread events, never historical notifications.
            fresh=datetime.fromtimestamp(now-3600,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            c.execute("INSERT OR IGNORE INTO push_deliveries(notification_id,installation_id) SELECT n.id,d.installation_id FROM notifications n JOIN push_devices d ON d.user_id=n.user_id JOIN sessions s ON s.token_hash=d.session_hash WHERE d.enabled=1 AND n.id>d.cursor_id AND n.read_at IS NULL AND s.expires>? AND n.at>=?",(now,fresh));c.commit()
            jobs=c.execute("SELECT notification_id,installation_id FROM push_deliveries WHERE state='pending' AND next_attempt<=? AND attempts<5 ORDER BY notification_id LIMIT 100",(now,)).fetchall()
        for job in jobs:
            with connect(path) as c:
                c.execute('BEGIN IMMEDIATE');d=c.execute('SELECT * FROM push_devices WHERE installation_id=? AND enabled=1',(job['installation_id'],)).fetchone();n=c.execute('SELECT * FROM notifications WHERE id=? AND read_at IS NULL',(job['notification_id'],)).fetchone()
                if not d or not n or not authorized(c,d,n):
                    c.execute("UPDATE push_deliveries SET state='cancelled' WHERE notification_id=? AND installation_id=?",tuple(job));c.commit();continue
                # Record before sending: a worker crash leaves a held outcome.
                c.execute("UPDATE push_deliveries SET state='sending',attempts=attempts+1 WHERE notification_id=? AND installation_id=?",tuple(job));c.commit();d=dict(d);n=dict(n)
            try:code,reason=transport(d,n)
            except Exception:code,reason=0,'transport_unknown'
            state='sent' if code==200 else 'pending' if code in (429,500,503) else 'held' if code==0 else 'failed'
            with connect(path) as c:
                row=c.execute('SELECT attempts FROM push_deliveries WHERE notification_id=? AND installation_id=?',tuple(job)).fetchone()
                if not row:continue
                if row[0]>=5 and state=='pending':state='failed'
                c.execute('UPDATE push_deliveries SET state=?,last_reason=?,next_attempt=? WHERE notification_id=? AND installation_id=?',(state,str(reason)[:120],now+min(3600,30*2**row[0]),*tuple(job)))
                if code==410 or reason in ('BadDeviceToken','Unregistered'):c.execute('UPDATE push_devices SET enabled=0 WHERE installation_id=? AND token=?',(d['installation_id'],d['token']))
                c.commit()
            sent+=state=='sent';held+=state=='held'
    return {'configured':True,'sent':sent,'held':held}

if __name__=='__main__':
    print(json.dumps(dispatch(os.environ['COMPOZA_DB'])))

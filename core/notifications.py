"""Private in-app inbox and session-bound native push registrations."""
import hashlib,os,time
from typing import Literal
from fastapi import HTTPException,Request
from pydantic import BaseModel,Field
from .reminders import preferences,display,KINDS

LABELS={'create':'Вам назначена задача','team_assigned':'Обновлена команда задачи','update':'Изменена ваша задача','comment_added':'Новый комментарий к задаче','work_submitted':'Результат ожидает вашей проверки','work_rework':'Работа возвращена с замечаниями','work_accepted':'Работа принята','work_reopened':'Работа открыта повторно'}

def enqueue(c,actor,action,entity,eid,audit_id):
    if entity!='task' or action not in LABELS:return
    t=c.execute('SELECT * FROM tasks WHERE id=?',(eid,)).fetchone()
    if not t or t['archived']:return
    targets={r[0] for r in c.execute('SELECT user_id FROM task_executors WHERE task_id=?',(eid,))}
    if t['assignee_id']:targets.add(t['assignee_id'])
    if action=='work_submitted':targets={t['reviewer_id']}
    elif action in ('comment_added','update','work_reopened') and t['reviewer_id']:targets.add(t['reviewer_id'])
    for uid in targets-{actor,None}:
        c.execute('INSERT OR IGNORE INTO notifications(user_id,audit_id,task_id,kind) VALUES(?,?,?,?)',(uid,audit_id,eid,action))

class Device(BaseModel):
    installation_id:str=Field(min_length=16,max_length=80,pattern=r'^[a-zA-Z0-9-]+$')
    token:str=Field(min_length=32,max_length=256,pattern=r'^[0-9a-f]+$')
    environment:Literal['sandbox','production']
    platform:Literal['ios','macos']
    enabled:bool=True


def install_notifications(app,db,session,csrf,visible_tasks,cookie,realm):
    class Preferences(BaseModel):
        morning:bool
        deadlines:bool
        review:bool
    @app.patch('/api/notifications/preferences')
    def update_preferences(body:Preferences,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            c.execute('INSERT INTO notification_preferences VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET morning=excluded.morning,deadlines=excluded.deadlines,review=excluded.review',(u['id'],int(body.morning),int(body.deadlines),int(body.review)))
            return preferences(c,u['id'])
    @app.get('/api/notifications')
    def inbox(request:Request):
        with db() as c:
            u=session(request,c);ids={t['id'] for t in visible_tasks(c,u)}
            rows=[]
            for x in c.execute('SELECT n.*,t.title task_title,p.name project_name FROM notifications n JOIN tasks t ON t.id=n.task_id JOIN projects p ON p.id=t.project_id WHERE n.user_id=? ORDER BY n.id DESC LIMIT 200',(u['id'],)).fetchall():
                if x['kind'] not in KINDS and x['task_id'] not in ids:continue
                row=display(c,u,dict(x))
                if row:
                    row.setdefault('label',LABELS.get(row['kind'],'Обновление задачи'));rows.append(row)
            from .push_worker import configured
            return {'items':rows,'unread':sum(not r['read_at'] for r in rows),'push_configured':configured() and realm=='work','preferences':preferences(c,u['id'])}
    @app.post('/api/notifications/{nid}/read')
    def read(nid:int,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            n=c.execute('SELECT * FROM notifications WHERE id=? AND user_id=?',(nid,u['id'])).fetchone()
            if not n:raise HTTPException(404,'Notification not found')
            if n['kind'] in KINDS:
                if not display(c,u,dict(n)):raise HTTPException(404,'Notification not found')
            elif n['task_id'] not in {t['id'] for t in visible_tasks(c,u)}:raise HTTPException(404,'Notification not found')
            c.execute("UPDATE notifications SET read_at=coalesce(read_at,strftime('%Y-%m-%dT%H:%M:%SZ','now')) WHERE id=?",(nid,))
            return {'ok':True}
    @app.post('/api/push/devices')
    def register(body:Device,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE')
            if realm!='work':raise HTTPException(409,'Push unavailable in demo')
            sid=hashlib.sha256(request.cookies.get(cookie,'').encode()).hexdigest()
            c.execute('DELETE FROM push_devices WHERE token=? AND environment=? AND installation_id<>?',(body.token,body.environment,body.installation_id))
            # Rebinding removes delivery history so it can never cross accounts.
            old=c.execute('SELECT * FROM push_devices WHERE installation_id=?',(body.installation_id,)).fetchone()
            if old and (old['user_id']!=u['id'] or old['token']!=body.token or old['session_hash']!=sid or old['environment']!=body.environment or old['platform']!=body.platform or not old['enabled']):c.execute('DELETE FROM push_devices WHERE installation_id=?',(body.installation_id,))
            if c.execute('SELECT count(*) FROM push_devices WHERE user_id=?',(u['id'],)).fetchone()[0]>=20 and not old:raise HTTPException(422,'Device limit reached')
            c.execute('INSERT INTO push_devices VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(installation_id) DO UPDATE SET token=excluded.token,environment=excluded.environment,platform=excluded.platform,enabled=excluded.enabled,session_hash=excluded.session_hash,updated_at=excluded.updated_at',(body.installation_id,u['id'],sid,body.token,body.environment,body.platform,int(body.enabled),int(time.time()),c.execute('SELECT coalesce(max(id),0) FROM notifications').fetchone()[0]))
            from .push_worker import configured
            return {'ok':True,'configured':configured()}
    @app.post('/api/push/devices/{installation_id}/disable')
    def disable(installation_id:str,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('UPDATE push_devices SET enabled=0 WHERE installation_id=? AND user_id=?',(installation_id,u['id']))
            return {'ok':True}

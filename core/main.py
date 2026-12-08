from .permissions import effective as section_permissions,has as section_has,enforce as enforce_sections,version as permission_version,defaults as section_defaults
"""Compoza pilot API. Run behind an HTTPS reverse proxy on localhost only."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Literal, Optional
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .workspace import ensure_tracks, documents, install_routes
from .plan_templates import check_track,install_plans
from .access import money,can_read_document
from .workflow import enrich, install_workflow
from .task_management import install_management,check_contractors,save_contractors,status_event

ROLES = ('owner', 'admin', 'designer', 'foreman', 'master')
COOKIE = '__Host-compoza_session'
CSRF_COOKIE = '__Host-compoza_csrf'
SESSION_SECONDS = 8 * 3600

def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=5)
    return f'scrypt$16384$8$5${salt.hex()}${digest.hex()}'

def password_ok(password, stored):
    try:
        parts=stored.split('$')
        if len(parts)==3:
            _,salt,expected=parts;n,r,p=16384,8,1
        else:
            _,n,r,p,salt,expected=parts;n,r,p=int(n),int(r),int(p)
        if n!=16384 or r!=8 or p not in (1,5):return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=n, r=r, p=p)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False

def connect(path):
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA busy_timeout=10000')
    return c

def migrate(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as c:
        c.executescript(Path(__file__).with_name('schema.sql').read_text())
        version=c.execute('SELECT max(version) FROM schema_version').fetchone()[0]
        if version not in (1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16):raise RuntimeError('Unsupported schema version')
        if version==1:
            for table,col,definition in [('projects','access_note',"TEXT NOT NULL DEFAULT ''"),('projects','is_demo','INTEGER NOT NULL DEFAULT 0'),('tasks','category',"TEXT NOT NULL DEFAULT 'task'"),('tasks','note',"TEXT NOT NULL DEFAULT ''")]:
                if col not in [r[1] for r in c.execute('PRAGMA table_info('+table+')')]:
                    c.execute('ALTER TABLE '+table+' ADD COLUMN '+col+' '+definition)
            c.execute('INSERT INTO schema_version VALUES(2)')
        if version<3:
            for col,definition in [('address',"TEXT NOT NULL DEFAULT ''"),('client_name',"TEXT NOT NULL DEFAULT ''"),('target_date','TEXT'),('pause_reason',"TEXT NOT NULL DEFAULT ''")]:
                if col not in [r[1] for r in c.execute('PRAGMA table_info(projects)')]:
                    c.execute('ALTER TABLE projects ADD COLUMN '+col+' '+definition)
            c.executescript(Path(__file__).with_name('schema-v3.sql').read_text())
            c.execute('INSERT OR IGNORE INTO schema_version VALUES(3)')
        c.executescript(Path(__file__).with_name('schema-v3.sql').read_text())
        if 'reviewer_id' not in [r[1] for r in c.execute('PRAGMA table_info(tasks)')]:
            c.execute('ALTER TABLE tasks ADD COLUMN reviewer_id INTEGER REFERENCES users(id)')
        c.executescript(Path(__file__).with_name('schema-v4.sql').read_text())
        if 'context' not in [r[1] for r in c.execute('PRAGMA table_info(task_submissions)')]:c.execute("ALTER TABLE task_submissions ADD COLUMN context TEXT NOT NULL DEFAULT '{}'")
        if version<4:
            c.execute('INSERT OR IGNORE INTO task_executors SELECT id,assignee_id FROM tasks WHERE assignee_id IS NOT NULL')
            c.execute('INSERT OR IGNORE INTO schema_version VALUES(4)')
        for col,default in [('login_enabled',1),('archived',0)]:
            if col not in [r[1] for r in c.execute('PRAGMA table_info(users)')]:c.execute('ALTER TABLE users ADD COLUMN '+col+' INTEGER NOT NULL DEFAULT '+str(default)+' CHECK('+col+' IN (0,1))')
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(5)')
        for col,definition in [('planned_start_date','TEXT'),('archived','INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))')]:
            if col not in [r[1] for r in c.execute('PRAGMA table_info(tasks)')]:c.execute('ALTER TABLE tasks ADD COLUMN '+col+' '+definition)
        c.executescript(Path(__file__).with_name('schema-v6.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(6)')
        for table in ('projects','project_tracks'):
            if 'version' not in [r[1] for r in c.execute('PRAGMA table_info('+table+')')]:c.execute('ALTER TABLE '+table+' ADD COLUMN version INTEGER NOT NULL DEFAULT 1')
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(7)')
        for col in ('is_urgent','is_important'):
            if col not in [r[1] for r in c.execute('PRAGMA table_info(tasks)')]:c.execute('ALTER TABLE tasks ADD COLUMN '+col+' INTEGER NOT NULL DEFAULT 0 CHECK('+col+' IN (0,1))')
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(8)')
        c.executescript(Path(__file__).with_name('schema-v9.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(9)')
        for col,definition in [('purpose',"TEXT CHECK(purpose IS NULL OR purpose IN ('living','rental'))"),('latitude','REAL'),('longitude','REAL')]:
            if col not in [r[1] for r in c.execute('PRAGMA table_info(projects)')]:c.execute('ALTER TABLE projects ADD COLUMN '+col+' '+definition)
        c.executescript(Path(__file__).with_name('schema-v10.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(10)')
        c.executescript(Path(__file__).with_name('schema-v11.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(11)')
        for col,definition in [('published_at','TEXT'),('published_by','INTEGER REFERENCES users(id)'),('version','INTEGER NOT NULL DEFAULT 1')]:
            if col not in [r[1] for r in c.execute('PRAGMA table_info(project_documents)')]:c.execute('ALTER TABLE project_documents ADD COLUMN '+col+' '+definition)
        if 'document_id' not in [r[1] for r in c.execute('PRAGMA table_info(task_materials)')]:c.execute('ALTER TABLE task_materials ADD COLUMN document_id INTEGER REFERENCES project_documents(id)')
        c.executescript(Path(__file__).with_name('schema-v12.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(12)')
        for col,definition in [('track_id','INTEGER REFERENCES project_tracks(id)'),('template_code','TEXT'),('template_version','INTEGER'),('template_item_key','TEXT')]:
            if col not in [r[1] for r in c.execute('PRAGMA table_info(tasks)')]:c.execute('ALTER TABLE tasks ADD COLUMN '+col+' '+definition)
        c.executescript(Path(__file__).with_name('schema-v13.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(13)')
        c.executescript(Path(__file__).with_name('schema-v14.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(14)')
        c.executescript(Path(__file__).with_name('schema-v15.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(15)')
        c.executescript(Path(__file__).with_name('schema-v16.sql').read_text())
        c.execute('INSERT OR IGNORE INTO schema_version VALUES(16)')
        for row in c.execute('SELECT id FROM projects').fetchall():ensure_tracks(c,row['id'])
    path.chmod(0o600)

def audit(c, actor, action, entity, eid=None, details=None):
    row=c.execute('INSERT INTO audit(actor_id,action,entity,entity_id,details) VALUES(?,?,?,?,?)',
                  (actor,action,entity,eid,json.dumps(details or {},ensure_ascii=False)))
    from .notifications import enqueue
    enqueue(c,actor,action,entity,eid,row.lastrowid)

def public_user(row):
    return {k: row[k] for k in ('id','username','name','role','login_enabled')}

class Login(BaseModel):
    remember_device:bool=False
    username: str = Field(min_length=1,max_length=100)
    password: str = Field(min_length=1,max_length=256)
class TaskCreate(BaseModel):
    track_id:Optional[int]=None
    is_urgent:bool=False
    is_important:bool=False
    planned_start_date:Optional[date]=None
    contractor_ids:list[int]=Field(default_factory=list,max_length=30)
    project_id: int
    title: str = Field(min_length=1,max_length=300)
    assignee_id: Optional[int] = None
    due_date: Optional[date] = None
    category: Literal['task','delivery','access','approval','search_master','measurement','acceptance','assembly'] = 'task'
    note: str = Field(default='',max_length=4000)
class TaskPatch(BaseModel):
    track_id:Optional[int]=None
    is_urgent:Optional[bool]=None
    is_important:Optional[bool]=None
    planned_start_date:Optional[date]=None
    contractor_ids:Optional[list[int]]=Field(default=None,max_length=30)
    management_reason:str=Field(default='',max_length=2000)
    override_reason: Optional[str] = Field(default=None,min_length=8,max_length=2000)
    version: int = Field(ge=1)
    title: Optional[str] = Field(default=None,min_length=1,max_length=300)
    status: Optional[Literal['todo','in_progress','review','done']] = None
    assignee_id: Optional[int] = None
    due_date: Optional[date] = None
    category: Optional[Literal['task','delivery','access','approval','search_master','measurement','acceptance','assembly']] = None
    note: Optional[str] = Field(default=None,max_length=4000)


class UserCreate(BaseModel):
    username: Optional[str] = Field(default=None,min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_.-]+$')
    name: str = Field(min_length=1,max_length=200)
    role: Literal['owner','admin','designer','foreman','master']
    password: Optional[str] = Field(default=None,min_length=5,max_length=256)
    login_enabled: bool = True
class UserPatch(BaseModel):
    active: Optional[bool] = None
    role: Optional[Literal['owner','admin','designer','foreman','master']] = None
    username: Optional[str] = Field(default=None,min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_.-]+$')
    login_enabled: Optional[bool] = None
    password: Optional[str] = Field(default=None,min_length=5,max_length=256)
class PasswordChange(BaseModel):
    old_password: str = Field(min_length=1,max_length=256)
    password: str = Field(min_length=5,max_length=256)
class ProjectCreate(BaseModel):
    purpose:Optional[Literal['living','rental']]=None
    target_date:Optional[date]=None
    name: str = Field(min_length=1,max_length=200)
    city: str = Field(min_length=1,max_length=100)
    type: Literal['staging','whitebox','concrete']
    designer_id: Optional[int] = None
    foreman_id: Optional[int] = None
    member_ids: list[int] = Field(default_factory=list,max_length=100)
    access_note: str = Field(default='',max_length=2000)
class ProjectPatch(BaseModel):
    purpose:Optional[Literal['living','rental']]=None
    latitude:Optional[float]=Field(default=None,ge=-90,le=90,allow_inf_nan=False)
    longitude:Optional[float]=Field(default=None,ge=-180,le=180,allow_inf_nan=False)
    version:int=Field(ge=1)
    address: Optional[str] = Field(default=None,max_length=500)
    client_name: Optional[str] = Field(default=None,max_length=200)
    target_date: Optional[date] = None
    pause_reason: Optional[str] = Field(default=None,max_length=2000)
    name: Optional[str] = Field(default=None,min_length=1,max_length=200)
    city: Optional[str] = Field(default=None,min_length=1,max_length=100)
    status: Optional[Literal['active','paused','closed']] = None
    designer_id: Optional[int] = None
    foreman_id: Optional[int] = None
    member_ids: Optional[list[int]] = Field(default=None,max_length=100)
    access_note: Optional[str] = Field(default=None,max_length=2000)


def create_app(db_path=None, origins=None, secure=True, realm="work"):
    path = str(db_path or os.environ.get('COMPOZA_DB', '/var/lib/compoza/core.sqlite3'))
    origins = origins or os.environ.get('COMPOZA_ORIGINS','https://whsmotilek.github.io').split(',')
    origins = [x.strip().rstrip('/') for x in origins if x.strip()]
    if not origins or any(x == '*' for x in origins):
        raise RuntimeError('Exact COMPOZA_ORIGINS required')
    migrate(path)
    app = FastAPI(title='Compoza API', docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db_path = path
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_credentials=True,
                       allow_methods=['GET','POST','PATCH'],allow_headers=['Content-Type','X-CSRF-Token'])
    session_cookie = (COOKIE if secure else 'compoza_session')+('_demo' if realm=='demo' else '')
    csrf_cookie = (CSRF_COOKIE if secure else 'compoza_csrf')+('_demo' if realm=='demo' else '')
    dummy_hash = password_hash(secrets.token_urlsafe(24))
    def set_cookie(response,key,value,max_age):
        response.set_cookie(key,value,httponly=True,secure=secure,samesite='lax',path='/',max_age=max_age)
    @contextmanager
    def db():
        c = connect(path)
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()
    def session(request,c):
        token = request.cookies.get(session_cookie,'')
        row = c.execute('SELECT s.csrf,s.expires,u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>? AND u.active=1 AND u.login_enabled=1 AND u.archived=0',
                        (hashlib.sha256(token.encode()).hexdigest(),int(time.time()))).fetchone()
        if not row: raise HTTPException(401,'Authentication required')
        enforce_sections(c,row,request.url.path)
        return row
    def present(c,row):
        return {**public_user(row),'permissions':section_permissions(c,row),'permissions_version':permission_version(c,row['id'])}
    def csrf(request,c,anonymous=False):
        if request.headers.get('origin') not in origins:
            raise HTTPException(403,'Origin not allowed')
        token = request.headers.get('x-csrf-token','')
        expected = request.cookies.get(csrf_cookie,'') if anonymous else session(request,c)['csrf']
        if not token or not expected or not hmac.compare_digest(token,expected):
            raise HTTPException(403,'Invalid CSRF token')
    def allowed_project(c,u,pid):
        p = c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
        if not p: raise HTTPException(404,'Project not found')
        if u['role'] in ('owner','admin') or p['designer_id']==u['id'] or p['foreman_id']==u['id']:
            return p
        if c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(pid,u['id'])).fetchone(): return p
        raise HTTPException(404,'Project not found')
    def visible_projects(c,u):
        if not section_has(c,u,'projects'):return []
        rows=[dict(p) for p in c.execute('SELECT p.*,u.name designer_name FROM projects p LEFT JOIN users u ON u.id=p.designer_id ORDER BY p.id') if u['role'] in ('owner','admin') or p['designer_id']==u['id'] or p['foreman_id']==u['id'] or c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(p['id'],u['id'])).fetchone()]
        if u['role']=='master':return [{k:p[k] for k in ('id','name','city','type','status','address','access_note','is_demo','target_date','purpose','latitude','longitude','version')} for p in rows]
        return rows
    def visible_tasks(c,u,pid=None):
        if not section_has(c,u,'tasks') or not section_has(c,u,'projects'):return []
        ids = [p['id'] for p in visible_projects(c,u)]
        rows = c.execute('SELECT t.*,p.name project_name,u.name assignee_name,pt.title track_name FROM tasks t JOIN projects p ON p.id=t.project_id LEFT JOIN users u ON u.id=t.assignee_id LEFT JOIN project_tracks pt ON pt.id=t.track_id ORDER BY t.id').fetchall()
        return [enrich(c,dict(t)) for t in rows if not t['archived'] and t['project_id'] in ids and (pid is None or t['project_id']==pid) and (u['role']!='master' or t['assignee_id']==u['id'] or c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(t['id'],u['id'])).fetchone())]
    def check_assignee(c,pid,uid):
        if uid is None:return
        user = c.execute('SELECT * FROM users WHERE id=? AND active=1',(uid,)).fetchone()
        if not user:raise HTTPException(422,'Unknown assignee')
        try:allowed_project(c,user,pid)
        except HTTPException:raise HTTPException(422,'Assignee not assigned to project')
    import asyncio
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def lifespan(app):
        async def loop():
            from .push_worker import dispatch
            from .reminders import generate
            while True:
                for work in (generate,dispatch):
                    try:await asyncio.to_thread(work,path)
                    except Exception:
                        import logging
                        logging.getLogger('compoza.notifications').exception('Notification worker failed')
                await asyncio.sleep(30)
        worker=asyncio.create_task(loop()) if realm=='work' else None
        try:yield
        finally:
            if worker:
                worker.cancel()
                try:await worker
                except asyncio.CancelledError:pass
    app.router.lifespan_context=lifespan
    static_root=Path(os.environ.get('COMPOZA_STATIC_DIR') or Path(__file__).parent.parent/'app')
    client_version=hashlib.sha256(b''.join(p.relative_to(static_root).as_posix().encode()+b'\0'+p.read_bytes() for p in sorted(static_root.rglob('*')) if p.is_file())).hexdigest()
    @app.get('/api/client-version')
    def web_version():return {'version':client_version}
    @app.middleware('http')
    async def security(request,call_next):
        response = await call_next(request)
        response.headers['Cache-Control']='no-store'
        response.headers['X-Kompoza-Version']=client_version
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='origin' if '/app/' in request.url.path else 'no-referrer'
        return response
    @app.get('/api/health')
    def health():return {'status':'ok','schema_version':16}
    @app.get('/api/auth/csrf')
    def csrf_get(request:Request,response:Response):
        with db() as c:
            try:token=session(request,c)['csrf']
            except HTTPException:token=secrets.token_urlsafe(32)
        set_cookie(response,csrf_cookie,token,SESSION_SECONDS)
        return {'csrf_token':token}
    @app.post('/api/auth/login')
    def login(body:Login,request:Request,response:Response):
        username=body.username.strip().casefold()
        now=int(time.time())
        duration=30*86400 if body.remember_device and realm=='work' else SESSION_SECONDS
        # Proxy must supply a validated client address (uvicorn trusts only loopback).
        ip=request.client.host if request.client else 'unknown'
        keys=[('account',username),('ip',ip)]
        rejected=False
        with db() as c:
            csrf(request,c,True)
            c.execute('BEGIN IMMEDIATE')
            for kind,key in keys:
                row=c.execute('SELECT * FROM attempts WHERE kind=? AND key=?',(kind,key)).fetchone()
                if row and row['locked_until']>now:raise HTTPException(429,'Too many attempts; try later')
            u=c.execute('SELECT * FROM users WHERE username=? AND active=1 AND login_enabled=1 AND archived=0',(username,)).fetchone()
            valid=password_ok(body.password,u['password_hash'] if u else dummy_hash)
            if not u or not valid:
                for kind,key in keys:
                    row=c.execute('SELECT * FROM attempts WHERE kind=? AND key=?',(kind,key)).fetchone()
                    failures=(row['failures'] if row and now-row['window_start']<900 else 0)+1
                    start=row['window_start'] if row and now-row['window_start']<900 else now
                    threshold=5 if kind=='account' else 20
                    c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?,?,?)',(kind,key,failures,start,now+900 if failures>=threshold else 0))
                audit(c,None,'login_failed','auth')
                rejected=True
            else:
                # Account counter resets, shared-IP counter does not reset on a successful login.
                c.execute('DELETE FROM attempts WHERE kind=? AND key=?',('account',username))
                old=request.cookies.get(session_cookie,'')
                c.execute('DELETE FROM sessions WHERE token_hash=? OR expires<=?',(hashlib.sha256(old.encode()).hexdigest(),now))
                token=secrets.token_urlsafe(32);csrf_token=secrets.token_urlsafe(32)
                c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),u['id'],csrf_token,now+duration))
                audit(c,u['id'],'login','auth');user_payload=present(c,u)
        if rejected:raise HTTPException(401,'Invalid username or password')
        set_cookie(response,session_cookie,token,duration)
        set_cookie(response,csrf_cookie,csrf_token,duration)
        return {'user':user_payload,'csrf_token':csrf_token}
    @app.get('/api/auth/me')
    def me(request:Request):
        with db() as c:
            u=session(request,c)
            return {'user':present(c,u),'csrf_token':u['csrf']}
    @app.post('/api/auth/logout')
    def logout(request:Request,response:Response):
        with db() as c:
            csrf(request,c);u=session(request,c)
            c.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(request.cookies.get(session_cookie,'').encode()).hexdigest(),))
            audit(c,u['id'],'logout','auth')
        response.delete_cookie(session_cookie,path='/',secure=secure,httponly=True,samesite='lax')
        response.delete_cookie(csrf_cookie,path='/',secure=secure,httponly=True,samesite='lax')
        return {'ok':True}
    @app.get('/api/projects')
    def projects(request:Request):
        with db() as c:
            u=session(request,c);rows=visible_projects(c,u)
            for p in rows:
                p['can_money']=money(c,u,p['id']);tasks=visible_tasks(c,u,p['id']);p['task_count']=len(tasks);p['open_tasks']=sum(t['status']!='done' for t in tasks)
            return {'items':rows}
    @app.get('/api/projects/{pid}')
    def project(pid:int,request:Request):
        with db() as c:
            u=session(request,c);p=allowed_project(c,u,pid)
            members=c.execute('SELECT DISTINCT u.id,u.name,u.role,u.active FROM users u LEFT JOIN members m ON m.user_id=u.id WHERE u.archived=0 AND (u.id IN (?,?) OR m.project_id=?)',(p['designer_id'],p['foreman_id'],pid)).fetchall()
            project_data=dict(p)
            if u['role']=='master':
                project_data={k:project_data[k] for k in ('id','name','city','type','status','address','access_note','is_demo','target_date','purpose','latitude','longitude','version')}
            project_data['can_money']=money(c,u,pid)
            own_tasks=visible_tasks(c,u,pid);ids={t['id'] for t in own_tasks}
            activity=[]
            if u['role']!='master':
                for row in c.execute("SELECT a.*,u.name actor_name FROM audit a LEFT JOIN users u ON u.id=a.actor_id WHERE (a.entity='project' AND a.entity_id=?) OR (a.entity='task' AND a.entity_id IN (SELECT id FROM tasks WHERE project_id=?)) ORDER BY a.id DESC LIMIT 200",(pid,pid)):
                    if (row['entity']=='project' and row['entity_id']==pid) or (row['entity']=='task' and row['entity_id'] in ids):
                        item=dict(row);item['details']=json.loads(item['details'])
                        if item['action']=='money_access' and u['role']!='owner':continue
                        if item['action']=='document_added':
                            did=item['details'].get('document_id')
                            doc=c.execute('SELECT * FROM project_documents WHERE id=?',(did,)).fetchone() if did else None
                            if doc and not can_read_document(c,u,doc):continue
                            if item['details'].get('kind') in ('estimate','contract','receipt') and not money(c,u,pid):continue
                            visibility=item['details'].get('visibility')
                            if visibility=='owners' and u['role']!='owner':continue
                            if visibility=='design' and u['role'] in ('foreman','admin'):continue
                            if u['role'] in ('foreman','admin') and item['details'].get('kind') not in ('drawing','design_project'):continue
                        if not section_has(c,u,'materials') and item['action'] in ('document_added','document_published','document_comment','receipt_paid'):continue
                        activity.append(item)
                        if len(activity)>=30:break
            return {'money_user_ids':[r[0] for r in c.execute('SELECT user_id FROM project_money_access WHERE project_id=?',(pid,))] if u['role']=='owner' else [],'project':project_data,'tasks':own_tasks,'members':[dict(x) for x in members] if u['role']!='master' else [],'documents':documents(c,u,pid) if section_has(c,u,'materials') else [],'tracks':[dict(x) for x in c.execute('SELECT * FROM project_tracks WHERE project_id=? ORDER BY position',(pid,))] if u['role']!='master' else [],'blocked_task_ids':[t['id'] for t in own_tasks if c.execute("SELECT 1 FROM task_dependencies d JOIN tasks t ON t.id=d.depends_on_id WHERE d.task_id=? AND t.status<>'done' LIMIT 1",(t['id'],)).fetchone()],'dependencies':[dict(x) for x in c.execute('SELECT d.* FROM task_dependencies d JOIN tasks t ON t.id=d.task_id WHERE t.project_id=?',(pid,)) if x['task_id'] in ids and x['depends_on_id'] in ids],'activity':activity}
    @app.get('/api/tasks')
    def tasks(request:Request):
        with db() as c:return {'items':visible_tasks(c,session(request,c))}
    @app.post('/api/tasks',status_code=201)
    def task_create(body:TaskCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');project=allowed_project(c,u,body.project_id)
            if project['status']=='closed':raise HTTPException(409,'Reopen project before adding work')
            if u['role']=='master':raise HTTPException(403,'Cannot create tasks')
            if not body.title.strip():raise HTTPException(422,'Title required')
            check_assignee(c,body.project_id,body.assignee_id)
            check_track(c,body.project_id,body.track_id)
            if body.contractor_ids and not section_has(c,u,'contractors'):raise HTTPException(403,'Contractor directory unavailable')
            check_contractors(c,body.contractor_ids)
            if body.planned_start_date and body.due_date and body.due_date<body.planned_start_date:raise HTTPException(422,'End date precedes start date')
            tid=c.execute('INSERT INTO tasks(project_id,title,assignee_id,due_date,category,note) VALUES(?,?,?,?,?,?)',(body.project_id,body.title.strip(),body.assignee_id,body.due_date.isoformat() if body.due_date else None,body.category,body.note)).lastrowid
            c.execute('UPDATE tasks SET planned_start_date=?,is_urgent=?,is_important=? WHERE id=?',(body.planned_start_date.isoformat() if body.planned_start_date else None,int(body.is_urgent),int(body.is_important),tid))
            c.execute('UPDATE tasks SET track_id=? WHERE id=?',(body.track_id,tid))
            save_contractors(c,tid,body.contractor_ids)
            if body.assignee_id:c.execute('INSERT INTO task_executors VALUES(?,?)',(tid,body.assignee_id))
            audit(c,u['id'],'create','task',tid)
            return dict(c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone())
    @app.patch('/api/tasks/{tid}')
    def task_update(tid:int,body:TaskPatch,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE')
            t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
            if not t or t['archived']:raise HTTPException(404,'Task not found')
            project=allowed_project(c,u,t['project_id'])
            if project['status']=='closed' and ('status' in body.model_fields_set or u['role']!='owner'):raise HTTPException(409,'Reopen project before changing work')
            if u['role']=='master' and t['assignee_id']!=u['id'] and not c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(tid,u['id'])).fetchone():raise HTTPException(404,'Task not found')
            if t['version']!=body.version:raise HTTPException(409,'Task changed; refresh and retry')
            fields=body.model_dump(exclude_unset=True);fields.pop('version')
            override_reason=fields.pop('override_reason',None)
            if override_reason is not None:
                override_reason=override_reason.strip()
                if len(override_reason)<8:raise HTTPException(422,'Override reason required')
            management_reason=fields.pop('management_reason','').strip()
            contractor_ids=fields.pop('contractor_ids',None)
            if 'contractor_ids' in body.model_fields_set and contractor_ids is None:raise HTTPException(422,'Contractors cannot be null')
            if u['role']=='master' and contractor_ids is not None:raise HTTPException(403,'Cannot change contractor assignments')
            if contractor_ids is not None:
                if not section_has(c,u,'contractors'):
                    existing_ids={r[0] for r in c.execute('SELECT contractor_id FROM task_contractors WHERE task_id=?',(tid,))}
                    if not set(contractor_ids).issubset(existing_ids):raise HTTPException(403,'Contractor directory unavailable')
                check_contractors(c,contractor_ids,tid)
            if override_reason and u['role'] not in ('owner','admin','designer'):raise HTTPException(403,'Cannot override dependency')
            if not fields and contractor_ids is None:raise HTTPException(422,'No changes')
            if u['role']=='master':
                if t['assignee_id']!=u['id'] and not c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(tid,u['id'])).fetchone():raise HTTPException(404,'Task not found')
                if t['status'] in ('review','done'):raise HTTPException(403,'Submitted work must be returned by reviewer')
                if set(fields)!={'status'} or body.status not in ('in_progress','review'):raise HTTPException(403,'Master can submit own work for review')
            if u['role']!='owner' and fields.get('status') in ('review','done'):raise HTTPException(403,'Use photo report and acceptance workflow')
            if u['role']!='owner' and t['status'] in ('review','done'):
                raise HTTPException(409,'Submitted work is locked; use acceptance workflow')
            if 'title' in fields and (fields['title'] is None or not fields['title'].strip()):raise HTTPException(422,'Title required')
            if any(k in fields and fields[k] is None for k in ('category','note','is_urgent','is_important')):raise HTTPException(422,'Task fields cannot be null')
            if 'status' in fields and fields['status'] is None:raise HTTPException(422,'Status required')
            if fields.get('status') in ('in_progress','review','done'):
                pending=c.execute("SELECT 1 FROM task_dependencies d JOIN tasks t ON t.id=d.depends_on_id WHERE d.task_id=? AND t.status<>'done' LIMIT 1",(tid,)).fetchone()
                if pending and not override_reason:raise HTTPException(409,'Prerequisite tasks must be accepted first')
            if 'track_id' in fields:check_track(c,t['project_id'],fields['track_id'])
            if 'assignee_id' in fields:
                check_assignee(c,t['project_id'],fields['assignee_id'])
                if fields['assignee_id'] and fields['assignee_id']==t['reviewer_id']:raise HTTPException(422,'Reviewer cannot be an executor')
            start=fields.get('planned_start_date',t['planned_start_date']);end=fields.get('due_date',t['due_date'])
            start=start.isoformat() if isinstance(start,date) else start;end=end.isoformat() if isinstance(end,date) else end
            if start and end and end<start:raise HTTPException(422,'End date precedes start date')
            fields={k:(v.isoformat() if isinstance(v,date) else v.strip() if isinstance(v,str) else v) for k,v in fields.items()}
            sql=', '.join(k+'=?' for k in fields)
            changed=c.execute(f"UPDATE tasks SET {sql+', ' if sql else ''}version=version+1 WHERE id=? AND version=?",(*fields.values(),tid,body.version)).rowcount
            if not changed:raise HTTPException(409,'Task changed; refresh and retry')
            if contractor_ids is not None:save_contractors(c,tid,contractor_ids)
            if u['role']=='owner' and fields.get('status') and fields['status']!=t['status']:status_event(c,u,t,fields['status'],management_reason or override_reason or '')
            if fields.get('assignee_id'):c.execute('INSERT OR IGNORE INTO task_executors VALUES(?,?)',(tid,fields['assignee_id']))
            audit(c,u['id'],'update','task',tid,{**fields,**({'contractor_ids':contractor_ids} if contractor_ids is not None else {}),**({'override_reason':override_reason} if override_reason else {})})
            return dict(c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone())
    def owner(request,c):
        u=session(request,c)
        if u['role']!='owner':raise HTTPException(403,'Owner access required')
        return u
    @app.post('/api/users',status_code=201)
    def user_create(body:UserCreate,request:Request):
        if realm=='demo':raise HTTPException(403,'Demo accounts cannot be changed')
        with db() as c:
            csrf(request,c);u=owner(request,c)
            if not body.name.strip():raise HTTPException(422,'Name required')
            if body.login_enabled and (not body.username or not body.password):raise HTTPException(422,'Login and password required')
            if not body.login_enabled and (body.username or body.password):raise HTTPException(422,'Credentials require enabled login')
            username=body.username.casefold() if body.login_enabled else 'member.'+secrets.token_hex(12)
            try:
                uid=c.execute('INSERT INTO users(username,name,role,password_hash,login_enabled) VALUES(?,?,?,?,?)',(username,body.name.strip(),body.role,password_hash(body.password if body.login_enabled else secrets.token_urlsafe(32)),int(body.login_enabled))).lastrowid
            except sqlite3.IntegrityError:raise HTTPException(409,'Username already exists')
            audit(c,u['id'],'create','user',uid,{'role':body.role,'login_enabled':body.login_enabled})
            return present(c,c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone())
    @app.patch('/api/users/{uid}')
    def user_update(uid:int,body:UserPatch,request:Request):
        if realm=='demo':raise HTTPException(403,'Demo accounts cannot be changed')
        with db() as c:
            csrf(request,c);u=owner(request,c);c.execute('BEGIN IMMEDIATE')
            target=c.execute('SELECT * FROM users WHERE id=? AND archived=0',(uid,)).fetchone()
            if not target:raise HTTPException(404,'User not found')
            before_caps=section_permissions(c,target)
            fields=body.model_dump(exclude_unset=True)
            if not fields or any(v is None for v in fields.values()):raise HTTPException(422,'Non-null changes required')
            if target['role']=='owner' and target['active'] and target['login_enabled'] and (fields.get('active') is False or fields.get('login_enabled') is False or fields.get('role','owner')!='owner'):
                if c.execute("SELECT count(*) FROM users WHERE role='owner' AND active=1 AND login_enabled=1 AND archived=0").fetchone()[0]<=1:raise HTTPException(409,'Cannot remove last active owner')
            if fields.get('login_enabled') and not target['login_enabled'] and (not fields.get('username') or not fields.get('password')):raise HTTPException(422,'Login and password required')
            if 'username' in fields:fields['username']=fields['username'].casefold()
            if 'password' in fields:fields['password_hash']=password_hash(fields.pop('password'))
            sql=', '.join(k+'=?' for k in fields)
            try:c.execute(f'UPDATE users SET {sql} WHERE id=?',(*fields.values(),uid))
            except sqlite3.IntegrityError:raise HTTPException(409,'Username already exists')
            if any(k in fields for k in ('role','active','login_enabled')):
                caps=before_caps
                if fields.get('role',target['role'])!=target['role']:
                    baseline=section_defaults(fields['role'])
                    caps={k:bool(before_caps[k] and baseline[k]) for k in baseline}
                c.execute('INSERT INTO user_permissions(user_id,version,permissions) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET version=excluded.version,permissions=excluded.permissions',(uid,permission_version(c,uid)+1,json.dumps(caps,sort_keys=True)))
            c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
            audit(c,u['id'],'update','user',uid,{'fields':['password' if k=='password_hash' else k for k in fields]})
            return {**present(c,c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()),'active':bool(c.execute('SELECT active FROM users WHERE id=?',(uid,)).fetchone()[0])}
    @app.post('/api/auth/password')
    def own_password(body:PasswordChange,request:Request,response:Response):
        if realm=='demo':raise HTTPException(403,'Demo accounts cannot be changed')
        rejected=False
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE')
            now=int(time.time());key=str(u['id'])
            row=c.execute("SELECT * FROM attempts WHERE kind='password' AND key=?",(key,)).fetchone()
            if row and row['locked_until']>now:raise HTTPException(429,'Too many attempts; try later')
            if not password_ok(body.old_password,u['password_hash']):
                failures=(row['failures'] if row and now-row['window_start']<900 else 0)+1
                start=row['window_start'] if row and now-row['window_start']<900 else now
                c.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?,?,?)',('password',key,failures,start,now+900 if failures>=5 else 0))
                audit(c,u['id'],'password_change_failed','auth');rejected=True
            else:
                c.execute('UPDATE users SET password_hash=? WHERE id=?',(password_hash(body.password),u['id']))
                c.execute('DELETE FROM sessions WHERE user_id=?',(u['id'],))
                c.execute("DELETE FROM attempts WHERE kind='password' AND key=?",(key,))
                audit(c,u['id'],'password_change','user',u['id'])
        if rejected:raise HTTPException(403,'Current password incorrect')
        response.delete_cookie(session_cookie,path='/',secure=secure,httponly=True,samesite='lax')
        return {'ok':True,'login_required':True}
    def project_members(c,designer,foreman,members):
        for uid,expected in [(designer,'designer'),(foreman,'foreman')]:
            if uid is not None:
                target=c.execute('SELECT * FROM users WHERE id=? AND active=1',(uid,)).fetchone()
                if not target or target['role']!=expected:raise HTTPException(422,'Invalid '+expected)
        for uid in members:
            if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(uid,)).fetchone():raise HTTPException(422,'Unknown project member')
    @app.post('/api/projects',status_code=201)
    def project_create(body:ProjectCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            if u['role'] not in ('owner','admin'):raise HTTPException(403,'Cannot create project')
            project_members(c,body.designer_id,body.foreman_id,body.member_ids)
            if not body.name.strip() or not body.city.strip():raise HTTPException(422,'Name and city required')
            pid=c.execute('INSERT INTO projects(name,city,type,designer_id,foreman_id,access_note) VALUES(?,?,?,?,?,?)',(body.name.strip(),body.city.strip(),body.type,body.designer_id,body.foreman_id,body.access_note)).lastrowid
            c.execute('UPDATE projects SET target_date=?,purpose=? WHERE id=?',(body.target_date.isoformat() if body.target_date else None,body.purpose,pid))
            for uid in set(body.member_ids):c.execute('INSERT INTO members VALUES(?,?)',(pid,uid))
            audit(c,u['id'],'create','project',pid)
            ensure_tracks(c,pid)
            return dict(c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone())
    @app.patch('/api/projects/{pid}')
    def project_update(pid:int,body:ProjectPatch,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            if u['role'] not in ('owner','admin','designer'):raise HTTPException(403,'Cannot change project setup')
            c.execute('BEGIN IMMEDIATE')
            p=allowed_project(c,u,pid)
            if p['version']!=body.version:raise HTTPException(409,'Project changed; refresh and retry')
            fields=body.model_dump(exclude_unset=True);fields.pop('version')
            if u['role']=='designer' and (p['designer_id']!=u['id'] or set(fields)&{'designer_id','foreman_id','member_ids'}):raise HTTPException(403,'Designer cannot change project participants')
            if not fields:raise HTTPException(422,'No changes')
            for key in ('name','city','status','access_note','member_ids'):
                if key in fields and (fields[key] is None or (key in ('name','city') and not fields[key].strip())):raise HTTPException(422,'Invalid '+key)
            project_members(c,fields.get('designer_id',p['designer_id']),fields.get('foreman_id',p['foreman_id']),fields.get('member_ids',[]))
            members=fields.pop('member_ids',None)
            coordinate_fields={'latitude','longitude'}&fields.keys()
            if coordinate_fields:
                if coordinate_fields!={'latitude','longitude'} or (fields['latitude'] is None)!=(fields['longitude'] is None):raise HTTPException(422,'Both coordinates required')
                if fields['latitude'] is not None and not (fields.get('address',p['address']) or '').strip():raise HTTPException(422,'Project address required')
            if not coordinate_fields and any(k in fields and fields[k]!=p[k] for k in ('address','city')):fields.update(latitude=None,longitude=None)
            if fields.get('status',p['status'])=='paused' and not (fields.get('pause_reason',p['pause_reason']) or '').strip():raise HTTPException(422,'Pause reason required')
            if fields.get('status')=='closed' and c.execute("SELECT 1 FROM tasks WHERE project_id=? AND archived=0 AND status<>'done' LIMIT 1",(pid,)).fetchone():raise HTTPException(409,'Open tasks must be accepted before closing project')
            if any(fields.get(k,'') is None for k in ('address','client_name','pause_reason')):raise HTTPException(422,'Text fields cannot be null')
            fields={k:(v.isoformat() if isinstance(v,date) else v) for k,v in fields.items()}
            if fields:
                sql=', '.join(k+'=?' for k in fields)
                c.execute(f'UPDATE projects SET {sql} WHERE id=?',(*fields.values(),pid))
            if members is not None:
                c.execute('DELETE FROM members WHERE project_id=?',(pid,))
                for uid in set(members):c.execute('INSERT INTO members VALUES(?,?)',(pid,uid))
            c.execute('DELETE FROM project_money_access WHERE project_id=? AND NOT EXISTS(SELECT 1 FROM projects p WHERE p.id=project_money_access.project_id AND (p.designer_id=project_money_access.user_id OR p.foreman_id=project_money_access.user_id OR EXISTS(SELECT 1 FROM members m WHERE m.project_id=p.id AND m.user_id=project_money_access.user_id)))',(pid,))
            c.execute('UPDATE projects SET version=version+1 WHERE id=?',(pid,))
            audit(c,u['id'],'update','project',pid,{'fields':list(fields)+(['member_ids'] if members is not None else [])})
            return dict(c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone())
    @app.get('/api/overview')
    def overview(request:Request):
        with db() as c:
            u=session(request,c);projects=visible_projects(c,u);active_ids={p['id'] for p in projects if p['status']=='active'};tasks=visible_tasks(c,u);active_tasks=[t for t in tasks if t['project_id'] in active_ids];today=date.today().isoformat()
            return {'projects':len(visible_projects(c,u)),'open_tasks':sum(t['status']!='done' for t in tasks),'active_projects':len(active_ids),'paused_projects':sum(p['status']=='paused' for p in projects),'overdue_tasks':sum(bool(t['due_date']) and t['due_date']<today and t['status']!='done' for t in active_tasks),'pending_review':sum(t['status']=='review' for t in tasks),'role':u['role']}
    @app.post('/api/users/{uid}/archive')
    def archive_inactive_user(uid:int,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            if u['role']!='owner':raise HTTPException(403,'Owner access required')
            c.execute('BEGIN IMMEDIATE')
            target=c.execute('SELECT * FROM users WHERE id=? AND archived=0',(uid,)).fetchone()
            if not target:raise HTTPException(404,'Participant not found')
            if target['active'] or uid==u['id']:raise HTTPException(409,'Only inactive participants can be archived')
            c.execute('UPDATE users SET archived=1,login_enabled=0 WHERE id=?',(uid,))
            c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
            audit(c,u['id'],'inactive_user_archived','user',uid,{'name':target['name'],'history_preserved':True})
            return {'ok':True}
    @app.get('/api/users')
    def users(request:Request):
        with db() as c:
            u=session(request,c)
            if u['role']!='owner':raise HTTPException(403,'Owner access required')
            return {'items':[{**present(c,x),'active':bool(x['active'])} for x in c.execute('SELECT * FROM users WHERE archived=0 ORDER BY id')]}
    @app.get('/api/audit')
    def audit_list(request:Request):
        with db() as c:
            u=session(request,c)
            if u['role']!='owner':raise HTTPException(403,'Owner access required')
            return {'items':[dict(x) for x in c.execute('SELECT a.*,u.name actor_name FROM audit a LEFT JOIN users u ON u.id=a.actor_id WHERE a.action<>\'scheduled_reminder\' ORDER BY a.id DESC LIMIT 200')]}
    uploads=str(Path(path).parent/'demo-uploads') if realm=='demo' else os.environ.get('COMPOZA_UPLOADS',str(Path(path).parent/'uploads'))
    install_plans(app,db,session,csrf,allowed_project,check_assignee,audit)
    install_routes(app,db,session,csrf,allowed_project,visible_tasks,audit,uploads)
    install_workflow(app,db,session,csrf,allowed_project,visible_tasks,audit,str(Path(path).parent/'demo-uploads') if realm=='demo' else os.environ.get('COMPOZA_UPLOADS',str(Path(path).parent/'uploads')))
    from .permissions import install_permissions
    install_permissions(app,db,session,csrf,audit)
    install_management(app,db,session,csrf,allowed_project,audit)
    from .checklists import install_checklists
    install_checklists(app,db,session,csrf,allowed_project,audit)
    from .business import install_business
    install_business(app,db,session,csrf,allowed_project,audit)
    from .notifications import install_notifications
    install_notifications(app,db,session,csrf,visible_tasks,session_cookie,realm)
    static_dir = os.environ.get('COMPOZA_STATIC_DIR')
    if static_dir:
        app.mount('/app', StaticFiles(directory=static_dir, html=True), name='app')
    if realm=='work' and os.environ.get('COMPOZA_DEMO_DB'):
        demo_path=os.environ['COMPOZA_DEMO_DB']
        if Path(demo_path).resolve()==Path(path).resolve():raise RuntimeError('Demo must use a separate database')
        demo_app=create_app(demo_path,origins,secure,realm='demo')
        from .demo import seed
        seed(demo_path)
        app.mount('/demo',demo_app)
    return app

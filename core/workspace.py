"""Project context, parallel tracks, evidence links and scoped discussion."""
import json
from datetime import date
from typing import Literal, Optional
from urllib.parse import urlparse
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

TRACKS = [('intake','Приемка и исходные данные'), ('design','Дизайн и согласования'),
          ('works','Работы на объекте'), ('supply','Закупки и поставки'),
          ('handover','Сдача и доработки')]

def ensure_tracks(c,pid):
    for i,(code,title) in enumerate(TRACKS):
        c.execute('INSERT OR IGNORE INTO project_tracks(project_id,code,title,position) VALUES(?,?,?,?)',(pid,code,title,i))

from .access import can_read_document,money

def documents(c,u,pid):
    return [dict(x) for x in c.execute("SELECT d.*,f.filename,f.mime,f.size,rs.paid,rs.payment_date,rs.version receipt_version,(SELECT count(*) FROM document_comments dc WHERE dc.document_id=d.id) comment_count FROM project_documents d LEFT JOIN material_files f ON f.document_id=d.id LEFT JOIN receipt_states rs ON rs.document_id=d.id WHERE d.project_id=? ORDER BY d.id DESC",(pid,)) if can_read_document(c,u,x)]

class TrackPatch(BaseModel):
    version:int=Field(ge=1)
    status:Optional[Literal['planned','active','waiting','done']]=None
    due_date: Optional[date] = None
    waiting_reason: str = Field(default='',max_length=2000)
class DocumentCreate(BaseModel):
    title: str = Field(min_length=1,max_length=200)
    url: str = Field(default='',max_length=2000)
    comment: str = Field(default='',max_length=500)
    kind: Literal['reference','drawing','design_project','estimate','contract','receipt','photo','other'] = 'other'
    visibility: Literal['owners','design','team'] = 'design'
    paid:bool=False
    payment_date:Optional[date]=None
class CommentCreate(BaseModel):
    body: str = Field(min_length=1,max_length=4000)
class TaskMaterial(BaseModel):
    document_id:Optional[int]=None
    kind: Literal['drawing','reference','photo','instruction'] = 'instruction'
    share_with_assignees: Literal[True]
    title: str = Field(min_length=1,max_length=200)
    url: str = Field(min_length=1,max_length=2000)
class Dependencies(BaseModel):
    version: int = Field(ge=1)
    ids: list[int] = Field(default_factory=list,max_length=50)

def install_routes(app,db,session,csrf,allowed_project,visible_tasks,audit,uploads):
    @app.get('/api/documents')
    def all_documents(request:Request):
        with db() as c:
            u=session(request,c);items=[]
            for p in c.execute('SELECT id,name FROM projects').fetchall():
                try:allowed_project(c,u,p['id'])
                except HTTPException as exc:
                    if exc.status_code==404:continue
                    raise
                items.extend({**d,'project_name':p['name']} for d in documents(c,u,p['id']))
            return {'items':items}
    def task(c,u,tid):
        t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
        if not t or t['archived']:raise HTTPException(404,'Task not found')
        allowed_project(c,u,t['project_id'])
        if u['role']=='master' and t['assignee_id']!=u['id'] and not c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(tid,u['id'])).fetchone():raise HTTPException(404,'Task not found')
        return t
    @app.patch('/api/tracks/{tid}')
    def track_update(tid:int,body:TrackPatch,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            tr=c.execute('SELECT * FROM project_tracks WHERE id=?',(tid,)).fetchone()
            if not tr:raise HTTPException(404,'Track not found')
            allowed_project(c,u,tr['project_id'])
            if u['role']=='master':raise HTTPException(403,'Cannot change project tracks')
            c.execute('BEGIN IMMEDIATE')
            tr=c.execute('SELECT * FROM project_tracks WHERE id=?',(tid,)).fetchone()
            if tr['version']!=body.version:raise HTTPException(409,'Track changed; refresh and retry')
            fields=body.model_dump(exclude_unset=True);fields.pop('version')
            if not fields or ('status' in fields and fields['status'] is None):raise HTTPException(422,'Changes required')
            if fields.get('status',tr['status'])=='waiting' and not fields.get('waiting_reason',tr['waiting_reason']).strip():raise HTTPException(422,'Waiting reason required')
            fields={k:v.isoformat() if isinstance(v,date) else v.strip() if isinstance(v,str) else v for k,v in fields.items()}
            c.execute('UPDATE project_tracks SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=?',(*fields.values(),tid))
            saved=c.execute('SELECT * FROM project_tracks WHERE id=?',(tid,)).fetchone()
            audit(c,u['id'],'track_update','project',tr['project_id'],{'track':tr['title'],'status':saved['status'],'reason':saved['waiting_reason']})
            return dict(saved)
    from .materials import install_materials
    install_materials(app,db,session,csrf,allowed_project,audit,uploads,DocumentCreate,CommentCreate,can_read_document)
    @app.get('/api/tasks/{tid}/comments')
    def comments(tid:int,request:Request):
        with db() as c:
            u=session(request,c);task(c,u,tid)
            return {'items':[dict(x) for x in c.execute('SELECT tc.*,u.name actor_name FROM task_comments tc JOIN users u ON u.id=tc.actor_id WHERE task_id=? ORDER BY tc.id',(tid,))]}
    @app.get('/api/tasks/{tid}/materials')
    def task_materials(tid:int,request:Request):
        with db() as c:
            u=session(request,c);task(c,u,tid)
            return {'items':[dict(x) for x in c.execute("SELECT tm.id,tm.task_id,d.title,d.url,d.kind,tm.actor_id,tm.document_id FROM task_materials tm JOIN project_documents d ON d.id=tm.document_id WHERE tm.task_id=? AND d.published_at IS NOT NULL AND d.visibility='team' AND d.kind IN ('drawing','design_project') ORDER BY tm.id",(tid,))]}
    @app.post('/api/tasks/{tid}/materials',status_code=201)
    def add_task_material(tid:int,body:TaskMaterial,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);task(c,u,tid)
            if u['role']=='master':raise HTTPException(403,'Reviewer must publish task instructions')
            t=task(c,u,tid)
            d=c.execute("SELECT * FROM project_documents WHERE id=? AND project_id=? AND published_at IS NOT NULL AND visibility='team' AND kind IN ('drawing','design_project')",(body.document_id,t['project_id'])).fetchone()
            if not d or not c.execute('SELECT 1 FROM material_files WHERE document_id=?',(d['id'],)).fetchone():raise HTTPException(422,'Choose an approved project file')
            mid=c.execute('INSERT INTO task_materials(task_id,title,url,kind,actor_id,document_id) VALUES(?,?,?,?,?,?)',(tid,d['title'],d['url'],'drawing',u['id'],d['id'])).lastrowid
            audit(c,u['id'],'task_material_added','task',tid,{'title':body.title})
            return {'id':mid}
    @app.post('/api/tasks/{tid}/comments',status_code=201)
    def comment_create(tid:int,body:CommentCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);task(c,u,tid)
            if not body.body.strip():raise HTTPException(422,'Comment required')
            cid=c.execute('INSERT INTO task_comments(task_id,actor_id,body) VALUES(?,?,?)',(tid,u['id'],body.body.strip())).lastrowid
            audit(c,u['id'],'comment_added','task',tid)
            return {'id':cid}
    @app.post('/api/tasks/{tid}/dependencies')
    def dependencies(tid:int,body:Dependencies,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');t=task(c,u,tid)
            if u['role']=='master':raise HTTPException(403,'Cannot change dependencies')
            ids=set(body.ids)
            for did in ids:
                d=task(c,u,did)
                if did==tid or d['project_id']!=t['project_id']:raise HTTPException(422,'Dependency must be another task in this project')
            graph={}
            for row in c.execute('SELECT * FROM task_dependencies WHERE task_id<>?',(tid,)):graph.setdefault(row['task_id'],[]).append(row['depends_on_id'])
            graph[tid]=list(ids)
            def reaches(node,seen):
                if node==tid:return True
                if node in seen:return False
                seen.add(node)
                return any(reaches(n,seen) for n in graph.get(node,[]))
            if any(reaches(x,set()) for x in ids):raise HTTPException(422,'Cyclic dependency')
            if t['status'] in ('review','done'):raise HTTPException(409,'Reopen task before changing dependencies')
            if not c.execute('UPDATE tasks SET version=version+1 WHERE id=? AND version=?',(tid,body.version)).rowcount:raise HTTPException(409,'Task changed; refresh')
            c.execute('DELETE FROM task_dependencies WHERE task_id=?',(tid,))
            c.executemany('INSERT INTO task_dependencies VALUES(?,?)',[(tid,d) for d in ids]);audit(c,u['id'],'dependencies_updated','task',tid,{'depends_on':sorted(ids)})
            return dict(c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone())

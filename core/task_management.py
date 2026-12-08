"""Owner task controls and an external contractor directory without accounts."""
from typing import Optional
from fastapi import HTTPException,Request
from pydantic import BaseModel,Field

class ContractorCreate(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    specialty:str=Field(default='',max_length=150)
    phone:str=Field(default='',max_length=80)
    note:str=Field(default='',max_length=2000)
class ContractorPatch(BaseModel):
    version:int=Field(ge=1)
    name:Optional[str]=Field(default=None,min_length=1,max_length=200)
    specialty:Optional[str]=Field(default=None,max_length=150)
    phone:Optional[str]=Field(default=None,max_length=80)
    note:Optional[str]=Field(default=None,max_length=2000)
    active:Optional[bool]=None
class TaskAction(BaseModel):
    version:int=Field(ge=1)
    reason:str=Field(default='',max_length=2000)

def contractors_for(c,tid):
    return [dict(r) for r in c.execute('SELECT p.* FROM contractors p JOIN task_contractors t ON t.contractor_id=p.id WHERE t.task_id=? ORDER BY p.id',(tid,))]
def check_contractors(c,ids,tid=None):
    existing={r[0] for r in c.execute('SELECT contractor_id FROM task_contractors WHERE task_id=?',(tid,))} if tid else set()
    for uid in set(ids):
        row=c.execute('SELECT * FROM contractors WHERE id=?',(uid,)).fetchone()
        if not row or (not row['active'] and uid not in existing):raise HTTPException(422,'Contractor unavailable')
def save_contractors(c,tid,ids):
    c.execute('DELETE FROM task_contractors WHERE task_id=?',(tid,))
    c.executemany('INSERT INTO task_contractors VALUES(?,?)',[(tid,uid) for uid in set(ids)])
def status_event(c,u,t,status,reason):
    pending=c.execute('SELECT id FROM task_submissions WHERE task_id=? AND id NOT IN (SELECT submission_id FROM task_reviews) AND id NOT IN (SELECT submission_id FROM task_events WHERE submission_id IS NOT NULL) ORDER BY id DESC LIMIT 1',(t['id'],)).fetchone()
    c.execute('INSERT INTO task_events(task_id,actor_id,kind,from_status,to_status,body,submission_id) VALUES(?,?,?,?,?,?,?)',(t['id'],u['id'],'manual_status',t['status'],status,reason,pending[0] if pending else None))

def install_management(app,db,session,csrf,allowed_project,audit):
    def owner(request,c):
        u=session(request,c)
        if u['role']!='owner':raise HTTPException(403,'Owner access required')
        return u
    @app.get('/api/contractors')
    def directory(request:Request):
        with db() as c:
            u=session(request,c)
            from .permissions import has
            if not has(c,u,'contractors'):raise HTTPException(403,'Contractor directory unavailable')
            return {'items':[dict(r) for r in c.execute('SELECT * FROM contractors ORDER BY active DESC,name,id')]}
    @app.post('/api/contractors',status_code=201)
    def create(body:ContractorCreate,request:Request):
        with db() as c:
            csrf(request,c);u=owner(request,c)
            if not body.name.strip():raise HTTPException(422,'Name required')
            cid=c.execute('INSERT INTO contractors(name,specialty,phone,note) VALUES(?,?,?,?)',(body.name.strip(),body.specialty.strip(),body.phone.strip(),body.note.strip())).lastrowid
            audit(c,u['id'],'create','contractor',cid)
            return dict(c.execute('SELECT * FROM contractors WHERE id=?',(cid,)).fetchone())
    @app.patch('/api/contractors/{cid}')
    def update(cid:int,body:ContractorPatch,request:Request):
        with db() as c:
            csrf(request,c);u=owner(request,c);c.execute('BEGIN IMMEDIATE')
            fields=body.model_dump(exclude_unset=True);fields.pop('version')
            if not fields or any(v is None for v in fields.values()) or ('name' in fields and not fields['name'].strip()):raise HTTPException(422,'Non-empty changes required')
            fields={k:v.strip() if isinstance(v,str) else v for k,v in fields.items()}
            if not c.execute('SELECT 1 FROM contractors WHERE id=?',(cid,)).fetchone():raise HTTPException(404,'Contractor not found')
            if not c.execute('UPDATE contractors SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=? AND version=?',(*fields.values(),cid,body.version)).rowcount:raise HTTPException(409,'Contractor changed; refresh')
            audit(c,u['id'],'update','contractor',cid,{'fields':list(fields)})
            return dict(c.execute('SELECT * FROM contractors WHERE id=?',(cid,)).fetchone())
    @app.get('/api/tasks/archived')
    def archived(request:Request):
        with db() as c:
            owner(request,c)
            return {'items':[dict(r) for r in c.execute('SELECT t.*,p.name project_name FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.archived=1 ORDER BY t.id DESC')]}
    def change_archive(tid,body,request,restore):
        with db() as c:
            csrf(request,c);u=owner(request,c);c.execute('BEGIN IMMEDIATE')
            t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
            if not t:raise HTTPException(404,'Task not found')
            if t['version']!=body.version:raise HTTPException(409,'Task changed; refresh')
            if bool(t['archived'])==(not restore):raise HTTPException(409,'Task archive state changed')
            if not restore and c.execute("SELECT 1 FROM task_dependencies d JOIN tasks t ON t.id=d.task_id WHERE d.depends_on_id=? AND t.archived=0 AND t.status<>'done' LIMIT 1",(tid,)).fetchone():raise HTTPException(409,'Active tasks depend on this task')
            if restore and c.execute('SELECT 1 FROM task_dependencies d JOIN tasks t ON t.id=d.depends_on_id WHERE d.task_id=? AND t.archived=1 LIMIT 1',(tid,)).fetchone():raise HTTPException(409,'Restore prerequisite tasks first')
            if restore and c.execute("SELECT 1 FROM projects WHERE id=? AND status='closed'",(t['project_id'],)).fetchone():raise HTTPException(409,'Reopen project before restoring work')
            c.execute('UPDATE tasks SET archived=?,version=version+1 WHERE id=?',(int(not restore),tid))
            kind='restored' if restore else 'deleted'
            c.execute('INSERT INTO task_events(task_id,actor_id,kind,body) VALUES(?,?,?,?)',(tid,u['id'],kind,body.reason.strip()))
            audit(c,u['id'],'task_'+kind,'task',tid,{'reason':body.reason.strip()})
            return {'ok':True}
    @app.post('/api/tasks/{tid}/archive')
    def archive(tid:int,body:TaskAction,request:Request):return change_archive(tid,body,request,False)
    @app.post('/api/tasks/{tid}/restore')
    def restore(tid:int,body:TaskAction,request:Request):return change_archive(tid,body,request,True)

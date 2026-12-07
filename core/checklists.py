"""Task subitems: independent of acceptance, versioned and audited."""
from typing import Optional
from fastapi import Request,HTTPException
from pydantic import BaseModel,Field,ConfigDict

class ItemCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=500)
class ItemPatch(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version:int=Field(ge=1)
    title:Optional[str]=Field(default=None,min_length=1,max_length=500)
    done:Optional[bool]=None
    archived:Optional[bool]=None

def install_checklists(app,db,session,csrf,allowed_project,audit):
    def access(c,u,tid,write=False):
        t=c.execute('SELECT * FROM tasks WHERE id=? AND archived=0',(tid,)).fetchone()
        if not t:raise HTTPException(404,'Task not found')
        p=allowed_project(c,u,t['project_id'])
        if u['role']=='master' and t['assignee_id']!=u['id'] and not c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(tid,u['id'])).fetchone():raise HTTPException(404,'Task not found')
        if write and (p['status']=='closed' or t['status'] in ('review','done')):raise HTTPException(409,'Checklist locked; reopen work before changing items')
        return t
    @app.get('/api/tasks/{tid}/checklist')
    def items(tid:int,request:Request):
        with db() as c:
            u=session(request,c);t=access(c,u,tid)
            p=c.execute('SELECT status FROM projects WHERE id=?',(t['project_id'],)).fetchone()
            return {'items':[dict(r) for r in c.execute('SELECT * FROM task_checklist WHERE task_id=? AND archived=0 ORDER BY id',(tid,))], 'editable':p['status']!='closed' and t['status'] not in ('review','done'),'can_manage':u['role']!='master'}
    @app.post('/api/tasks/{tid}/checklist',status_code=201)
    def add(tid:int,body:ItemCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');access(c,u,tid,True)
            if u['role']=='master':raise HTTPException(403,'Only team managers can edit the checklist structure')
            if not body.title.strip():raise HTTPException(422,'Title required')
            if c.execute('SELECT count(*) FROM task_checklist WHERE task_id=? AND archived=0',(tid,)).fetchone()[0]>=100:raise HTTPException(422,'Checklist limited to 100 items')
            iid=c.execute('INSERT INTO task_checklist(task_id,title,actor_id) VALUES(?,?,?)',(tid,body.title.strip(),u['id'])).lastrowid
            audit(c,u['id'],'checklist_added','task',tid,{'item_id':iid})
            return dict(c.execute('SELECT * FROM task_checklist WHERE id=?',(iid,)).fetchone())
    @app.patch('/api/tasks/{tid}/checklist/{iid}')
    def update(tid:int,iid:int,body:ItemPatch,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');access(c,u,tid,True)
            row=c.execute('SELECT * FROM task_checklist WHERE id=? AND task_id=? AND archived=0',(iid,tid)).fetchone()
            if not row:raise HTTPException(404,'Checklist item not found')
            if row['version']!=body.version:raise HTTPException(409,'Checklist item changed; refresh')
            fields=body.model_dump(exclude_unset=True);fields.pop('version')
            if not fields or any(v is None for v in fields.values()) or ('title' in fields and not fields['title'].strip()):raise HTTPException(422,'Non-empty changes required')
            if u['role']=='master' and set(fields)!={'done'}:raise HTTPException(403,'Master may only check assigned work')
            if 'title' in fields:fields['title']=fields['title'].strip()
            c.execute('UPDATE task_checklist SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=?',(*fields.values(),iid))
            audit(c,u['id'],'checklist_updated','task',tid,{'item_id':iid,'fields':list(fields)})
            return dict(c.execute('SELECT * FROM task_checklist WHERE id=?',(iid,)).fetchone())

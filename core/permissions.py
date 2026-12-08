"""Section permissions narrow existing role and project scope; never grant money."""
import json,re
from fastapi import HTTPException,Request
from pydantic import BaseModel,Field,StrictBool,ConfigDict
BLOCKS=('projects','tasks','plan','materials','contractors','masters')

def defaults(role):
    return dict(projects=True,tasks=True,plan=True,materials=True,contractors=role!='master',masters=role=='owner')
def effective(c,u):
    if u['role']=='owner':return dict.fromkeys(BLOCKS,True)
    row=c.execute('SELECT permissions FROM user_permissions WHERE user_id=?',(u['id'],)).fetchone()
    value=defaults(u['role'])
    if row:value.update(json.loads(row[0]))
    # Dependency constraints also apply to rows loaded from a restored database.
    if not value['projects']:value.update(tasks=False,plan=False,materials=False)
    if not value['tasks']:value['plan']=False
    return value
def version(c,uid):
    row=c.execute('SELECT version FROM user_permissions WHERE user_id=?',(uid,)).fetchone()
    return row[0] if row else 0
def has(c,u,block):return effective(c,u)[block]
def enforce(c,u,path):
    """Runs on every authenticated API access, including file requests and mutations."""
    if path.startswith('/demo/api/'):path=path[5:]
    required=[]
    if re.match(r'^/api/(master-contacts)(/|$)',path):required=['masters']
    elif re.match(r'^/api/contractors(/|$)',path):required=['contractors']
    elif re.match(r'^/api/(documents)(/|$)',path) or re.match(r'^/api/projects/\d+/documents(/|$)',path) or re.match(r'^/api/tasks/\d+/materials(/|$)',path):required=['projects','materials']
    elif re.match(r'^/api/(tasks|photos)(/|$)',path) or re.match(r'^/api/projects/\d+/plan-template(/|$)',path):required=['projects','tasks']
    elif re.match(r'^/api/(projects|tracks|map-config)(/|$)',path):required=['projects']
    caps=effective(c,u)
    if any(not caps[k] for k in required):raise HTTPException(403,'Section access denied')

class Blocks(BaseModel):
    model_config=ConfigDict(extra='forbid')
    projects:StrictBool
    tasks:StrictBool
    plan:StrictBool
    materials:StrictBool
    contractors:StrictBool
    masters:StrictBool
class PermissionPatch(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version:int=Field(ge=0)
    permissions:Blocks

def install_permissions(app,db,session,csrf,audit):
    def owner(c,request):
        u=session(request,c)
        if u['role']!='owner':raise HTTPException(403,'Only owners manage access')
        return u
    @app.get('/api/users/{uid}/permissions')
    def get(uid:int,request:Request):
        with db() as c:
            owner(c,request);target=c.execute('SELECT * FROM users WHERE id=? AND archived=0',(uid,)).fetchone()
            if not target:raise HTTPException(404,'Participant not found')
            return {'user_id':uid,'permissions':effective(c,target),'version':version(c,uid),'locked':target['role']=='owner'}
    @app.patch('/api/users/{uid}/permissions')
    def patch(uid:int,body:PermissionPatch,request:Request):
        with db() as c:
            csrf(request,c);u=owner(c,request);c.execute('BEGIN IMMEDIATE')
            target=c.execute('SELECT * FROM users WHERE id=? AND archived=0',(uid,)).fetchone()
            if not target:raise HTTPException(404,'Participant not found')
            if target['role']=='owner':raise HTTPException(409,'Owner access cannot be restricted')
            if version(c,uid)!=body.version:raise HTTPException(409,'Permissions changed; refresh')
            values=body.permissions.model_dump()
            if (not values['projects'] and any(values[k] for k in ('tasks','plan','materials'))) or (values['plan'] and not values['tasks']):raise HTTPException(422,'Section dependencies required')
            before=effective(c,target);new=body.version+1
            c.execute('INSERT INTO user_permissions(user_id,version,permissions) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET version=excluded.version,permissions=excluded.permissions',(uid,new,json.dumps(values,sort_keys=True)))
            audit(c,u['id'],'permissions_updated','user',uid,{'before':before,'after':values})
            return {'user_id':uid,'permissions':effective(c,target),'version':new,'locked':False}

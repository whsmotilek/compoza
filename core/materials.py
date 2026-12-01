"""Private project material uploads, downloads and scoped comments."""
import hashlib
import asyncio
from datetime import date
from pydantic import BaseModel,Field
from typing import Literal
from .access import money,participant,FINANCIAL
import io
import os
from pathlib import Path
import secrets
import shutil
from urllib.parse import quote, urlparse
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from PIL import Image, ImageOps
from pypdf import PdfReader

MAX_FILE=20*1024*1024
SHARED_KINDS={'drawing','design_project'}

def install_materials(app,db,session,csrf,allowed_project,audit,uploads,DocumentCreate,CommentCreate,can_read):
    upload_slots=asyncio.Semaphore(1)
    storage=Path(uploads)/'materials';storage.mkdir(parents=True,exist_ok=True);storage.chmod(0o700)
    def authorize(c,u,pid,body):
        allowed_project(c,u,pid)
        if u['role']=='master' and body.kind!='receipt':raise HTTPException(403,'Cannot add project documents')
        if body.kind in FINANCIAL and body.kind!='receipt' and not money(c,u,pid):raise HTTPException(403,'Money access required')
        if body.kind=='receipt' and body.visibility!='design':raise HTTPException(422,'Receipts are private financial materials')
        if body.paid and (body.kind!='receipt' or not money(c,u,pid)):raise HTTPException(403,'Money access required to confirm payment')
        if body.paid and (not body.payment_date or body.payment_date>date.today()):raise HTTPException(422,'Valid payment date required')
        if not body.paid and body.payment_date:raise HTTPException(422,'Unpaid receipt cannot have payment date')
        if not body.title.strip():raise HTTPException(422,'Title required')
        if body.visibility=='team' and body.kind not in SHARED_KINDS:raise HTTPException(422,'Only drawings and design projects can be shared with team')
        if body.visibility=='owners' and u['role']!='owner':raise HTTPException(403,'Owner visibility requires owner')
        if u['role'] in ('foreman','admin') and body.kind!='receipt' and not (body.kind in FINANCIAL and money(c,u,pid)) and (body.visibility!='team' or body.kind not in SHARED_KINDS):raise HTTPException(403,'Operational drawings only')
    def insert(c,u,pid,body,url):
        did=c.execute('INSERT INTO project_documents(project_id,title,url,kind,visibility,actor_id) VALUES(?,?,?,?,?,?)',(pid,body.title.strip(),url,body.kind,body.visibility,u['id'])).lastrowid
        if body.kind=='receipt':c.execute('INSERT INTO receipt_states(document_id,paid,payment_date) VALUES(?,?,?)',(did,int(body.paid),body.payment_date.isoformat() if body.paid else None))
        if body.comment.strip():c.execute('INSERT INTO document_comments(document_id,actor_id,body) VALUES(?,?,?)',(did,u['id'],body.comment.strip()))
        audit(c,u['id'],'document_added','project',pid,{'title':body.title.strip(),'visibility':body.visibility,'kind':body.kind,'document_id':did})
        return did
    def document(c,u,did):
        d=c.execute('SELECT * FROM project_documents WHERE id=?',(did,)).fetchone()
        if not d:raise HTTPException(404,'Material not found')
        allowed_project(c,u,d['project_id'])
        if not can_read(c,u,d):raise HTTPException(404,'Material not found')
        return d
    @app.post('/api/projects/{pid}/documents',status_code=201)
    def add_link(pid:int,body:DocumentCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);authorize(c,u,pid,body)
            if body.kind=='receipt':raise HTTPException(422,'Upload receipt file')
            if urlparse(body.url).scheme!='https' or not urlparse(body.url).netloc:raise HTTPException(422,'HTTPS link required')
            return {'id':insert(c,u,pid,body,body.url)}
    def store(pid,body,request,raw,mime,filename):
        if mime=='application/pdf':
            try:
                if not raw.startswith(b'%PDF-'):raise ValueError()
                pdf=PdfReader(io.BytesIO(raw),strict=True)
                if pdf.is_encrypted or not 1<=len(pdf.pages)<=2000:raise ValueError()
            except Exception:raise HTTPException(422,'Invalid or password-protected PDF')
            data=bytes(raw);ext='pdf'
        else:
            try:
                with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
                    if im.width*im.height>8_000_000:raise ValueError()
                    im=ImageOps.exif_transpose(im);im.thumbnail((2560,2560));im=im.convert('RGB')
                    out=io.BytesIO();im.save(out,format='JPEG',quality=90);data=out.getvalue()
            except Exception:raise HTTPException(422,'Invalid or oversized image')
            mime='image/jpeg';ext='jpg'
        filename=Path(filename.replace('\\','/')).name
        filename=''.join(x for x in filename if ord(x)>=32 and ord(x)!=127)[:180] or 'material'
        filename=Path(filename).stem+'.'+ext
        fid=secrets.token_hex(24);target=storage/(fid+'.'+ext)
        from .archive import photo_archive_lock
        try:
            with photo_archive_lock(uploads),db() as c:
                csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');authorize(c,u,pid,body)
                if shutil.disk_usage(storage).free<1_073_741_824 or sum(p.stat().st_size for p in storage.iterdir() if p.is_file())+len(data)>2_147_483_648:raise HTTPException(507,'Material storage full')
                did=insert(c,u,pid,body,'')
                with target.open('xb') as f:os.chmod(target,0o600);f.write(data);f.flush();os.fsync(f.fileno())
                c.execute('INSERT INTO material_files VALUES(?,?,?,?,?,?,?)',(fid,did,filename,mime,ext,len(data),hashlib.sha256(data).hexdigest()))
                c.execute('UPDATE project_documents SET url=? WHERE id=?',(f'/api/documents/{did}/file',did))
            return {'id':did}
        except Exception:
            target.unlink(missing_ok=True);raise
    @app.post('/api/projects/{pid}/documents/file',status_code=201)
    async def upload(pid:int,request:Request):
        try:body=DocumentCreate.model_validate(dict(request.query_params))
        except ValidationError:raise HTTPException(422,'Invalid material details')
        with db() as c:
            csrf(request,c);u=session(request,c);authorize(c,u,pid,body)
        mime=request.headers.get('content-type','').split(';')[0]
        if mime not in ('application/pdf','image/jpeg','image/png','image/webp'):raise HTTPException(415,'PDF, JPEG, PNG or WebP required')
        # Keep upload decoding within the small server's memory budget.
        async with upload_slots:
            raw=bytearray()
            async for chunk in request.stream():
                raw.extend(chunk)
                if len(raw)>MAX_FILE:raise HTTPException(413,'File exceeds 20 MB')
            return await run_in_threadpool(store,pid,body,request,raw,mime,request.query_params.get('filename','material'))
    @app.get('/api/documents/{did}/file')
    def download(did:int,request:Request):
        with db() as c:
            u=session(request,c);document(c,u,did)
            f=c.execute('SELECT * FROM material_files WHERE document_id=?',(did,)).fetchone()
            if not f:raise HTTPException(404,'File not found')
            target=storage/(f['id']+'.'+f['extension'])
            if not target.is_file():raise HTTPException(503,'File temporarily unavailable')
            return FileResponse(target,media_type=f['mime'],headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(f['filename'],safe=''),'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
    @app.get('/api/documents/{did}/comments')
    def comments(did:int,request:Request):
        with db() as c:
            u=session(request,c);document(c,u,did)
            return {'items':[dict(x) for x in c.execute('SELECT dc.*,u.name actor_name FROM document_comments dc JOIN users u ON u.id=dc.actor_id WHERE document_id=? ORDER BY dc.id',(did,))]}
    @app.post('/api/documents/{did}/comments',status_code=201)
    def comment(did:int,body:CommentCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);document(c,u,did)
            if not body.body.strip():raise HTTPException(422,'Comment required')
            cid=c.execute('INSERT INTO document_comments(document_id,actor_id,body) VALUES(?,?,?)',(did,u['id'],body.body.strip())).lastrowid
            audit(c,u['id'],'document_comment','document',did)
            return {'id':cid}

    class Publish(BaseModel):
        version:int=Field(ge=1)
        published:bool
        confirmed_review:Literal[True]
    @app.post('/api/documents/{did}/publication')
    def publication(did:int,body:Publish,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            if u['role']!='owner':raise HTTPException(403,'Only owner can publish materials to team')
            c.execute('BEGIN IMMEDIATE');d=document(c,u,did)
            if d['version']!=body.version:raise HTTPException(409,'Material changed; refresh')
            if body.published and (d['visibility']!='team' or d['kind'] not in SHARED_KINDS or not c.execute('SELECT 1 FROM material_files WHERE document_id=?',(did,)).fetchone()):raise HTTPException(422,'Only reviewed drawing or design project files can be published')
            c.execute("UPDATE project_documents SET published_at=CASE WHEN ? THEN strftime('%Y-%m-%dT%H:%M:%SZ','now') ELSE NULL END,published_by=?,version=version+1 WHERE id=?",(int(body.published),u['id'] if body.published else None,did))
            audit(c,u['id'],'material_published' if body.published else 'material_withdrawn','document',did)
            return {'ok':True}
    class MoneyAccess(BaseModel):
        version:int=Field(ge=1)
        user_ids:list[int]=Field(default_factory=list,max_length=100)
    @app.patch('/api/projects/{pid}/money-access')
    def grant(pid:int,body:MoneyAccess,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c)
            if u['role']!='owner':raise HTTPException(403,'Only owner can grant money access')
            c.execute('BEGIN IMMEDIATE');p=allowed_project(c,u,pid)
            if p['version']!=body.version:raise HTTPException(409,'Project changed; refresh')
            for uid in set(body.user_ids):
                target=c.execute('SELECT * FROM users WHERE id=? AND active=1 AND archived=0',(uid,)).fetchone()
                if not target or target['role'] not in ('designer','admin','foreman') or not participant(c,uid,pid):raise HTTPException(422,'Money access requires an active staff member of this project')
            c.execute('DELETE FROM project_money_access WHERE project_id=?',(pid,))
            c.executemany('INSERT INTO project_money_access VALUES(?,?,?)',[(pid,uid,u['id']) for uid in set(body.user_ids)])
            c.execute('UPDATE projects SET version=version+1 WHERE id=?',(pid,))
            audit(c,u['id'],'money_access','project',pid,{'user_ids':sorted(set(body.user_ids))})
            return {'ok':True}
    class Payment(BaseModel):
        version:int=Field(ge=1)
        paid:bool
        payment_date:date|None=None
    @app.patch('/api/documents/{did}/payment')
    def payment(did:int,body:Payment,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');d=document(c,u,did)
            if d['kind']!='receipt':raise HTTPException(422,'Receipt required')
            if not money(c,u,d['project_id']):raise HTTPException(403,'Money access required to confirm payment')
            if body.paid and (not body.payment_date or body.payment_date>date.today()):raise HTTPException(422,'Valid payment date required')
            if not body.paid and body.payment_date:raise HTTPException(422,'Unpaid receipt cannot have payment date')
            if not c.execute('UPDATE receipt_states SET paid=?,payment_date=?,version=version+1 WHERE document_id=? AND version=?',(int(body.paid),body.payment_date.isoformat() if body.paid else None,did,body.version)).rowcount:raise HTTPException(409,'Payment state changed; refresh')
            audit(c,u['id'],'receipt_payment','document',did,{'paid':body.paid,'payment_date':body.payment_date.isoformat() if body.paid else None})
            return {'ok':True}

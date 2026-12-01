"""Private project material uploads, downloads and scoped comments."""
import hashlib
import asyncio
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
        if u['role']=='master':raise HTTPException(403,'Cannot add project documents')
        if not body.title.strip():raise HTTPException(422,'Title required')
        if body.visibility=='team' and body.kind not in SHARED_KINDS:raise HTTPException(422,'Only drawings and design projects can be shared with team')
        if body.visibility=='owners' and u['role']!='owner':raise HTTPException(403,'Owner visibility requires owner')
        if u['role'] in ('foreman','admin') and (body.visibility!='team' or body.kind not in SHARED_KINDS):raise HTTPException(403,'Operational drawings only')
    def insert(c,u,pid,body,url):
        did=c.execute('INSERT INTO project_documents(project_id,title,url,kind,visibility,actor_id) VALUES(?,?,?,?,?,?)',(pid,body.title.strip(),url,body.kind,body.visibility,u['id'])).lastrowid
        if body.comment.strip():c.execute('INSERT INTO document_comments(document_id,actor_id,body) VALUES(?,?,?)',(did,u['id'],body.comment.strip()))
        audit(c,u['id'],'document_added','project',pid,{'title':body.title.strip(),'visibility':body.visibility,'kind':body.kind})
        return did
    def document(c,u,did):
        d=c.execute('SELECT * FROM project_documents WHERE id=?',(did,)).fetchone()
        if not d:raise HTTPException(404,'Material not found')
        allowed_project(c,u,d['project_id'])
        if not can_read(u,d):raise HTTPException(404,'Material not found')
        return d
    @app.post('/api/projects/{pid}/documents',status_code=201)
    def add_link(pid:int,body:DocumentCreate,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);authorize(c,u,pid,body)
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

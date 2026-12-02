import io
from pathlib import Path
import unittest
from pypdf import PdfWriter
from PIL import Image
from .test_core import CoreTests
from .main import connect
from .archive import full_backup,verify_archive

class MaterialTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def pdf(self,encrypted=False):
        w=PdfWriter();w.add_blank_page(width=200,height=300)
        if encrypted:w.encrypt('private')
        b=io.BytesIO();w.write(b);return b.getvalue()
    def upload(self,kind='drawing',visibility='team',data=None,mime='application/pdf',comment='Первая версия'):
        return self.client.post('/api/projects/1/documents/file',params={'title':'Материал','kind':kind,'visibility':visibility,'filename':'план.pdf','comment':comment},headers={**self.headers(),'Content-Type':mime},content=self.pdf() if data is None else data)
    def test_pdf_rights_and_comments(self):
        self.login();did=self.upload().json()['id'];private=self.upload('estimate','design').json()['id']
        self.client.post(f'/api/documents/{did}/publication',headers=self.headers(),json={'version':1,'published':True,'confirmed_review':True});self.login('master6');docs=self.client.get('/api/documents').json()['items'];self.assertEqual([d['id'] for d in docs],[did]);r=self.client.get(f'/api/documents/{did}/file');self.assertEqual(r.status_code,200);self.assertEqual(r.content,self.pdf());self.assertIn('no-store',r.headers['cache-control']);self.assertIn('attachment',r.headers['content-disposition'])
        for suffix in ['file','comments']:self.assertEqual(self.client.get(f'/api/documents/{private}/{suffix}').status_code,404)
        self.assertEqual(self.client.post(f'/api/documents/{private}/comments',headers=self.headers(),json={'body':'secret'}).status_code,404)
        self.assertEqual(self.client.post(f'/api/documents/{did}/comments',headers=self.headers(),json={'body':'Уточните размер'}).status_code,201)
        self.assertEqual(len(self.client.get(f'/api/documents/{did}/comments').json()['items']),2)
        self.assertEqual(self.upload().status_code,403)
        self.login('designer4');self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,404)
    def test_shared_whitelist_and_legacy_rows(self):
        self.login()
        for kind in ['estimate','contract','reference','photo','other']:self.assertEqual(self.upload(kind).status_code,422)
        did=self.upload('design_project').json()['id'];self.client.post(f'/api/documents/{did}/publication',headers=self.headers(),json={'version':1,'published':True,'confirmed_review':True})
        with connect(self.path) as c:c.execute("INSERT INTO project_documents(project_id,title,url,kind,visibility,actor_id) VALUES(1,'Secret','https://example.com','estimate','team',1)")
        for user in ['foreman5','admin2','master6']:
            self.login(user);docs=self.client.get('/api/documents').json()['items'];self.assertEqual([d['id'] for d in docs],[did]);self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,200)
        self.login('foreman5');self.assertEqual(self.upload('design_project').status_code,201);self.assertEqual(self.upload('estimate','design').status_code,403)
    def test_file_validation_and_auth(self):
        self.login();self.assertEqual(self.upload(data=b'not pdf').status_code,422);self.assertEqual(self.upload(data=self.pdf(True)).status_code,422);self.assertEqual(self.upload(data=b'<svg/>',mime='image/svg+xml').status_code,415)
        self.assertEqual(self.upload(data=b'x'*(20*1024*1024+1)).status_code,413)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM material_files').fetchone()[0],0)
        self.assertEqual(self.client.post('/api/projects/1/documents/file',params={'title':'x'},content=self.pdf()).status_code,403)
    def test_photo_normalized_and_backup_corruption_detected(self):
        self.login();b=io.BytesIO();Image.new('RGB',(800,600),'#ffd0ab').save(b,'PNG');did=self.upload(data=b.getvalue(),mime='image/png').json()['id'];self.assertEqual(self.client.get(f'/api/documents/{did}/file').headers['content-type'],'image/jpeg')
        uploads=Path(self.path).parent/'uploads';archive=Path(self.path).parent/'full.tar.gz';self.assertEqual(full_backup(self.path,uploads,archive)['materials'],1);report=verify_archive(archive);self.assertEqual(report['materials_verified'],1);self.assertEqual(report['tables_verified'],33)
        target=next((uploads/'materials').glob('*.jpg'));target.write_bytes(b'bad')
        with self.assertRaises(RuntimeError):full_backup(self.path,uploads,Path(self.path).parent/'bad.tar.gz')
    def test_designer_project_edit_without_participant_escalation(self):
        self.login('designer3');r=self.client.patch('/api/projects/1',headers=self.headers(),json={'version':1,'address':'Москва, дом 1','purpose':'living'});self.assertEqual(r.status_code,200)
        for field,value in [('member_ids',[6]),('designer_id',3),('foreman_id',5)]:self.assertEqual(self.client.patch('/api/projects/1',headers=self.headers(),json={'version':2,field:value}).status_code,403)
        self.assertEqual(self.client.patch('/api/projects/2',headers=self.headers(),json={'version':1,'address':'wrong'}).status_code,404)
        self.assertEqual(self.client.patch('/api/projects/1',headers=self.headers(),json={'version':1,'address':'stale'}).status_code,409)
        self.assertEqual(self.client.get('/api/users').status_code,403)
        self.login('foreman5');self.assertEqual(self.client.patch('/api/projects/1',headers=self.headers(),json={'version':2,'address':'wrong'}).status_code,403)

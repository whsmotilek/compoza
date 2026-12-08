import io,json,unittest
from pathlib import Path
from pypdf import PdfWriter
from .test_core import CoreTests,ORIGIN
from fastapi.testclient import TestClient
from .main import connect
from .permissions import defaults,effective
from .archive import full_backup,verify_archive
class PermissionTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def setting(self,uid=5,**changes):
        data=self.client.get(f'/api/users/{uid}/permissions').json();data['permissions'].update(changes)
        return self.client.patch(f'/api/users/{uid}/permissions',headers=self.headers(),json={'version':data['version'],'permissions':data['permissions']})
    def test_default_private_directory_and_read_only_grant(self):
        self.login();r=self.client.post('/api/master-contacts',headers=self.headers(),json={'name':'Private contact','contact':'secret'});self.assertEqual(r.status_code,201);cid=r.json()['id']
        for name in ['admin2','designer3','foreman5','master6']:
            self.login(name);self.assertEqual(self.client.get('/api/master-contacts').status_code,403)
            self.assertFalse(self.client.get('/api/auth/me').json()['user']['permissions']['masters'])
        self.login();self.assertEqual(self.setting(masters=True).status_code,200)
        self.login('foreman5');self.assertEqual(len(self.client.get('/api/master-contacts').json()['items']),1)
        self.assertEqual(self.client.post('/api/master-contacts',headers=self.headers(),json={'name':'unauthorized'}).status_code,403)
        self.assertEqual(self.client.patch(f'/api/master-contacts/{cid}',headers=self.headers(),json={'version':1,'active':False}).status_code,403)
        self.login();self.setting(masters=False);self.login('foreman5');self.assertEqual(self.client.get('/api/master-contacts').status_code,403)
    def test_management_only_owner_and_no_escalation(self):
        for name in ['admin2','designer3','foreman5','master6']:
            self.login(name)
            for uid in [1,3,5,999]:
                self.assertEqual(self.client.get(f'/api/users/{uid}/permissions').status_code,403)
                self.assertEqual(self.client.patch(f'/api/users/{uid}/permissions',headers=self.headers(),json={'version':0,'permissions':defaults('foreman')}).status_code,403)
            self.assertEqual(self.client.patch('/api/users/5',headers=self.headers(),json={'role':'owner'}).status_code,403)
        self.login();self.assertEqual(self.setting(1,masters=False).status_code,409)
        self.assertEqual(self.client.get('/api/auth/me').json()['user']['permissions'],dict.fromkeys(defaults('owner'),True))
    def test_atomic_versions_validation_and_csrf(self):
        self.login();data={'version':0,'permissions':defaults('foreman')};data['permissions']['masters']=True
        self.assertEqual(self.client.patch('/api/users/5/permissions',json=data).status_code,403)
        self.assertEqual(self.client.patch('/api/users/5/permissions',headers=self.headers(),json=data).status_code,200)
        self.assertEqual(self.client.patch('/api/users/5/permissions',headers=self.headers(),json=data).status_code,409)
        bad={'version':1,'permissions':{**data['permissions'],'money':True}};self.assertEqual(self.client.patch('/api/users/5/permissions',headers=self.headers(),json=bad).status_code,422)
        bad['permissions'].pop('money');bad['permissions']['masters']='false';self.assertEqual(self.client.patch('/api/users/5/permissions',headers=self.headers(),json=bad).status_code,422)
        bad['permissions']['masters']=False;bad['permissions']['projects']=False;self.assertEqual(self.client.patch('/api/users/5/permissions',headers=self.headers(),json=bad).status_code,422)
        self.assertTrue(self.client.get('/api/users/5/permissions').json()['permissions']['masters'])
    def test_tasks_revoked_nested_counts_and_existing_session(self):
        other=TestClient(self.app,base_url=ORIGIN);self.login('foreman5',client=other);self.assertEqual(other.get('/api/tasks').status_code,200)
        self.login();self.assertEqual(self.setting(tasks=False,plan=False).status_code,200)
        self.client=other
        self.assertEqual(self.client.get('/api/tasks').status_code,403)
        self.assertEqual(self.client.get('/api/tasks/1/checklist').status_code,403)
        self.assertEqual(self.client.get('/api/tasks/1/workflow').status_code,403)
        self.assertFalse(self.client.get('/api/auth/me').json()['user']['permissions']['tasks'])
        p=self.client.get('/api/projects/1').json();self.assertEqual(p['tasks'],[]);self.assertEqual(p['dependencies'],[])
        self.assertFalse(any(x['entity']=='task' for x in p['activity']))
        self.assertEqual(self.client.get('/api/overview').json()['open_tasks'],0)
        self.assertEqual(self.client.get('/api/notifications').json()['items'],[])
    def test_material_files_and_embedded_docs_revoked(self):
        self.login();w=PdfWriter();w.add_blank_page(width=200,height=300);buf=io.BytesIO();w.write(buf)
        r=self.client.post('/api/projects/1/documents/file',params={'title':'Shared plan','kind':'drawing','visibility':'team','filename':'plan.pdf'},headers={**self.headers(),'Content-Type':'application/pdf'},content=buf.getvalue());self.assertEqual(r.status_code,201);did=r.json()['id']
        self.client.post(f'/api/documents/{did}/publication',headers=self.headers(),json={'version':1,'published':True,'confirmed_review':True})
        self.setting(materials=False);self.login('foreman5')
        for url in ['/api/documents',f'/api/documents/{did}/file',f'/api/documents/{did}/comments','/api/tasks/1/materials']:
            self.assertEqual(self.client.get(url).status_code,403,url)
        self.assertEqual(self.client.get('/api/projects/1').json()['documents'],[])
        self.assertFalse(any(x['action']=='document_added' for x in self.client.get('/api/projects/1').json()['activity']))
        self.assertEqual(self.client.post('/api/projects/1/documents',headers=self.headers(),json={'title':'Forbidden','kind':'drawing','visibility':'design','url':'https://example.com'}).status_code,403)
    def test_project_revocation_all_data_paths_and_backup(self):
        self.login();self.setting(projects=False,tasks=False,plan=False,materials=False,contractors=False)
        self.login('foreman5')
        for url in ['/api/projects','/api/projects/1','/api/tasks','/api/documents','/api/map-config','/api/contractors']:
            self.assertEqual(self.client.get(url).status_code,403,url)
        self.assertEqual(self.client.get('/api/overview').json()['projects'],0)
        archive=Path(self.tmp.name)/'permissions.tar.gz';full_backup(self.path,Path(self.tmp.name)/'uploads',archive);report=verify_archive(archive);self.assertEqual(report['tables_verified'],35);self.assertEqual(report['row_counts']['user_permissions'],1)
    def test_grant_does_not_expand_project_or_money_scope(self):
        self.login();self.setting(3,masters=True);self.login('designer3')
        self.assertEqual(self.client.get('/api/projects/2').status_code,404)
        self.assertFalse(self.client.get('/api/projects/1').json()['project']['can_money'])
        self.assertEqual(self.client.patch('/api/projects/1/money-access',headers=self.headers(),json={'version':1,'user_ids':[3]}).status_code,403)
    def test_contractor_revocation_cannot_assign_guessed_contacts(self):
        self.login();cid=self.client.post('/api/contractors',headers=self.headers(),json={'name':'Private'}).json()['id'];self.setting(contractors=False)
        self.login('foreman5');self.assertEqual(self.client.get('/api/contractors').status_code,403)
        self.assertEqual(self.client.post('/api/tasks',headers=self.headers(),json={'project_id':1,'title':'work','contractor_ids':[cid]}).status_code,403)
        self.assertEqual(self.client.patch('/api/tasks/1',headers=self.headers(),json={'version':1,'contractor_ids':[cid]}).status_code,403)
        self.assertEqual(self.client.patch('/api/tasks/1',headers=self.headers(),json={'version':1,'title':'Allowed edit','contractor_ids':[]}).status_code,200)
    def test_role_changes_invalidate_drafts_and_keep_denials(self):
        self.login();self.assertEqual(self.setting(tasks=False,plan=False,masters=True).status_code,200)
        old=self.client.get('/api/users/5/permissions').json()
        self.assertEqual(self.client.patch('/api/users/5',headers=self.headers(),json={'role':'designer'}).status_code,200)
        current=self.client.get('/api/users/5/permissions').json()
        self.assertFalse(current['permissions']['masters']);self.assertFalse(current['permissions']['tasks'])
        self.assertGreater(current['version'],old['version'])
        self.assertEqual(self.client.patch('/api/users/5/permissions',headers=self.headers(),json={'version':old['version'],'permissions':old['permissions']}).status_code,409)
        # Even a draft opened before the first explicit setting becomes stale after a role change.
        self.assertEqual(self.client.get('/api/users/6/permissions').json()['version'],0)
        self.client.patch('/api/users/6',headers=self.headers(),json={'role':'foreman'})
        self.assertGreater(self.client.get('/api/users/6/permissions').json()['version'],0)
del CoreTests

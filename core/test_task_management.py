import unittest,io,sqlite3
from PIL import Image
from .test_core import CoreTests
from .main import connect
from .archive import full_backup,verify_archive
from pathlib import Path
class ManagementTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def post(self,path,body):return self.client.post('/api'+path,headers=self.headers(),json=body)
    def patch(self,path,body):return self.client.patch('/api'+path,headers=self.headers(),json=body)
    def test_planned_dates_validate_resulting_interval(self):
        self.login()
        r=self.post('/tasks',{'project_id':1,'title':'Период','planned_start_date':'2026-12-10','due_date':'2026-12-12'});self.assertEqual(r.status_code,201,r.text);tid=r.json()['id']
        self.assertEqual(self.patch('/tasks/'+str(tid),{'version':1,'planned_start_date':'2026-12-13'}).status_code,422)
        self.assertEqual(self.patch('/tasks/'+str(tid),{'version':1,'due_date':'2026-12-09'}).status_code,422)
        self.assertEqual(self.patch('/tasks/'+str(tid),{'version':1,'planned_start_date':'2026-12-12','due_date':'2026-12-12'}).status_code,200)
        self.assertEqual(self.post('/tasks',{'project_id':1,'title':'Bad','planned_start_date':'2026-12-12','due_date':'2026-12-01'}).status_code,422)
    def test_owner_manual_complete_edit_and_reopen_without_fake_review(self):
        self.login();r=self.patch('/tasks/1',{'version':1,'status':'done','management_reason':'Отметил по результату выезда'});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.patch('/tasks/1',{'version':2,'title':'Уточненное название','note':'Дополнение'}).status_code,200)
        flow=self.client.get('/api/tasks/1/workflow').json();self.assertEqual(flow['task']['title'],'Уточненное название');self.assertEqual(flow['events'][0]['kind'],'manual_status');self.assertEqual(flow['submissions'],[])
        self.assertEqual(self.patch('/tasks/1',{'version':3,'status':'in_progress'}).status_code,200)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM task_reviews').fetchone()[0],0)
        self.login('master6');self.assertEqual(self.patch('/tasks/1',{'version':4,'status':'done'}).status_code,403)
        self.login('designer3');self.assertEqual(self.patch('/tasks/1',{'version':4,'status':'done'}).status_code,403)
    def test_archive_restore_keeps_history_and_blocks_stale_save(self):
        self.login();self.post('/tasks/1/comments',{'body':'История остается'})
        self.assertEqual(self.post('/tasks/1/archive',{'version':1}).status_code,200)
        self.assertNotIn(1,[t['id'] for t in self.client.get('/api/tasks').json()['items']])
        self.assertEqual(self.client.get('/api/tasks/1/workflow').status_code,404)
        self.assertEqual(self.client.get('/api/tasks/1/comments').status_code,404)
        self.assertEqual(self.client.get('/api/tasks/1/materials').status_code,404)
        trash=self.client.get('/api/tasks/archived').json()['items'];self.assertEqual([t['id'] for t in trash],[1])
        self.assertEqual(self.post('/tasks/1/restore',{'version':1}).status_code,409)
        self.assertEqual(self.post('/tasks/1/restore',{'version':2}).status_code,200)
        self.assertEqual(len(self.client.get('/api/tasks/1/comments').json()['items']),1)
        with connect(self.path) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM task_events').fetchone()[0],2)
            with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM task_events')
        self.login('master6');self.assertEqual(self.post('/tasks/1/archive',{'version':3}).status_code,403);self.assertEqual(self.client.get('/api/tasks/archived').status_code,403)
    def test_cannot_remove_prerequisite_of_open_task(self):
        self.login();self.post('/tasks/2/dependencies',{'version':1,'ids':[1]})
        self.assertEqual(self.post('/tasks/1/archive',{'version':1}).status_code,409)
        self.assertEqual(self.patch('/tasks/2',{'version':2,'status':'done','override_reason':'Руководитель подтвердил исключение'}).status_code,200)
        self.assertEqual(self.post('/tasks/1/archive',{'version':1}).status_code,200)
    def test_contractors_have_no_accounts_and_assignment_is_preserved(self):
        self.login()
        with connect(self.path) as c:before=c.execute('SELECT count(*) FROM users').fetchone()[0]
        r=self.post('/contractors',{'name':'Бригада','specialty':'Электрика','phone':'+7 000 000 00 00'});self.assertEqual(r.status_code,201,r.text);cid=r.json()['id']
        self.assertEqual(self.patch('/tasks/1',{'version':1,'contractor_ids':[cid]}).status_code,200)
        self.assertEqual(self.client.get('/api/tasks/1/workflow').json()['task']['contractors'][0]['name'],'Бригада')
        self.assertEqual(self.patch('/contractors/'+str(cid),{'version':1,'active':False}).status_code,200)
        self.assertEqual(self.patch('/contractors/'+str(cid),{'version':1,'name':'Перезапись'}).status_code,409)
        self.assertEqual(self.post('/tasks',{'project_id':1,'title':'Новая','contractor_ids':[cid]}).status_code,422)
        self.assertEqual(self.patch('/tasks/1',{'version':2,'contractor_ids':[cid]}).status_code,200)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM users').fetchone()[0],before)
        self.login('master6');self.assertEqual(self.patch('/tasks/1',{'version':3,'status':'in_progress','contractor_ids':[]}).status_code,403);self.assertEqual(self.client.get('/api/contractors').status_code,403);self.assertEqual(self.post('/contractors',{'name':'Чужая запись'}).status_code,403)
    def test_manual_status_supersedes_submission_without_deleting_evidence(self):
        self.login()
        with connect(self.path) as c:
            cid=c.execute("INSERT INTO contractors(name,phone) VALUES('Исторический исполнитель','111')").lastrowid
            c.execute('INSERT INTO task_contractors VALUES(1,?)',(cid,))
        self.post('/tasks/1/team',{'version':1,'executor_ids':[6],'reviewer_id':3});self.patch('/tasks/1',{'version':2,'status':'in_progress'})
        self.login('master6');buf=io.BytesIO();Image.new('RGB',(20,20)).save(buf,format='JPEG')
        photo=self.client.post('/api/tasks/1/photos',headers={**self.headers(),'Content-Type':'image/jpeg'},content=buf.getvalue()).json()['id']
        sid=self.post('/tasks/1/submit',{'version':3,'summary':'Готово','photo_ids':[photo],'request_id':'management-submit-001'}).json()['submission_id']
        self.login();self.patch('/contractors/'+str(cid),{'version':1,'phone':'222'});self.assertEqual(self.patch('/tasks/1',{'version':4,'status':'done'}).status_code,200)
        flow=self.client.get('/api/tasks/1/workflow').json();self.assertTrue(flow['submissions'][0]['superseded']);self.assertIsNone(flow['submissions'][0]['review']);self.assertEqual(len(flow['photos']),1)
        import json
        self.assertEqual(json.loads(flow['submissions'][0]['context'])['contractors'][0]['phone'],'111')
        self.login('designer3');self.assertEqual(self.post('/tasks/1/review',{'version':5,'submission_id':sid,'decision':'accepted','request_id':'management-review-001'}).status_code,409)
        self.login();self.post('/tasks/1/archive',{'version':5});self.assertEqual(self.client.get('/api/photos/'+photo).status_code,404)
        self.post('/tasks/1/restore',{'version':6});self.assertEqual(self.client.get('/api/photos/'+photo).status_code,200)
        archive=Path(self.tmp.name)/'full.tar.gz';full_backup(self.path,Path(self.tmp.name)/'uploads',archive);self.assertEqual(verify_archive(archive)['tables_verified'],35)

del CoreTests
if __name__=='__main__':unittest.main()

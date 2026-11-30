import unittest,io,json
from PIL import Image
from .test_core import CoreTests
from .main import connect,migrate
class PriorityTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def post(self,path,body):return self.client.post('/api'+path,headers=self.headers(),json=body)
    def patch(self,path,body):return self.client.patch('/api'+path,headers=self.headers(),json=body)
    def test_create_edit_and_clear_independent_flags(self):
        self.login();r=self.post('/tasks',{'project_id':1,'title':'Важная срочная','is_urgent':True,'is_important':True})
        self.assertEqual(r.status_code,201,r.text);t=r.json();self.assertEqual(t['is_urgent'],1);self.assertEqual(t['is_important'],1)
        r=self.patch('/tasks/'+str(t['id']),{'version':1,'is_urgent':False});self.assertEqual(r.status_code,200);self.assertEqual(r.json()['is_urgent'],0);self.assertEqual(r.json()['is_important'],1)
        self.assertEqual(self.patch('/tasks/'+str(t['id']),{'version':1,'is_important':False}).status_code,409)
        self.assertEqual(self.patch('/tasks/'+str(t['id']),{'version':2,'is_important':None}).status_code,422)
        self.assertEqual(self.patch('/tasks/'+str(t['id']),{'version':2,'is_important':False}).status_code,200)
    def test_master_cannot_change_flags_or_bypass_with_status(self):
        self.login('master6')
        for fields in [{'is_urgent':True},{'status':'in_progress','is_important':True}]:
            self.assertEqual(self.patch('/tasks/1',{'version':1,**fields}).status_code,403)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT is_urgent+is_important FROM tasks WHERE id=1').fetchone()[0],0)
    def test_archive_restore_preserves_priority(self):
        self.login();self.patch('/tasks/1',{'version':1,'is_urgent':True,'is_important':True})
        self.assertEqual(self.post('/tasks/1/archive',{'version':2}).status_code,200)
        self.assertEqual(self.post('/tasks/1/restore',{'version':3}).status_code,200)
        task=self.client.get('/api/tasks/1/workflow').json()['task'];self.assertEqual((task['is_urgent'],task['is_important']),(1,1))
    def test_upgrade_does_not_mark_existing_work_urgent(self):
        with connect(self.path) as c:
            original=[tuple(r) for r in c.execute('SELECT id,title,status,version FROM tasks ORDER BY id')]
            c.execute('DELETE FROM schema_version WHERE version>=8');c.execute('ALTER TABLE tasks DROP COLUMN is_urgent');c.execute('ALTER TABLE tasks DROP COLUMN is_important')
        migrate(self.path)
        with connect(self.path) as c:
            self.assertEqual(original,[tuple(r) for r in c.execute('SELECT id,title,status,version FROM tasks ORDER BY id')]);self.assertEqual(c.execute('SELECT sum(is_urgent)+sum(is_important) FROM tasks').fetchone()[0],0)
    def test_submission_snapshot_keeps_original_priority(self):
        self.login();self.post('/tasks/1/team',{'version':1,'executor_ids':[6],'reviewer_id':3});self.patch('/tasks/1',{'version':2,'status':'in_progress','is_urgent':True})
        self.login('master6');buf=io.BytesIO();Image.new('RGB',(20,20)).save(buf,format='JPEG')
        r=self.client.post('/api/tasks/1/photos',headers={**self.headers(),'Content-Type':'image/jpeg'},content=buf.getvalue());photo=r.json()['id']
        self.assertEqual(self.post('/tasks/1/submit',{'version':3,'summary':'Сделано','photo_ids':[photo],'request_id':'priority-submit-0001'}).status_code,200)
        self.login();self.assertEqual(self.patch('/tasks/1',{'version':4,'is_urgent':False,'is_important':True}).status_code,200)
        flow=self.client.get('/api/tasks/1/workflow').json();self.assertEqual(flow['task']['is_urgent'],0);self.assertEqual(json.loads(flow['submissions'][0]['context'])['is_urgent'],1)
        self.assertFalse(flow['submissions'][0]['superseded'])

del CoreTests
if __name__=='__main__':unittest.main()

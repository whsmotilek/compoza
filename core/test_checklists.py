import unittest
from pathlib import Path
from .test_core import CoreTests,connect
from .archive import full_backup,verify_archive
class ChecklistTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def add(self,tid=1,title='Проверить размеры'):
        return self.client.post(f'/api/tasks/{tid}/checklist',json={'title':title},headers=self.headers())
    def patch(self,iid,**fields):
        return self.client.patch(f'/api/tasks/1/checklist/{iid}',json=fields,headers=self.headers())
    def test_persistence_concurrency_and_history(self):
        self.login();item=self.add().json();iid=item['id']
        self.assertEqual(self.patch(iid,version=1,done=True).status_code,200)
        self.assertEqual(self.patch(iid,version=1,title='stale').status_code,409)
        self.assertEqual(self.patch(iid,version=2,title='Новый текст').json()['version'],3)
        self.assertEqual(self.client.get('/api/tasks/1/checklist').json()['items'][0]['title'],'Новый текст')
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT status FROM tasks WHERE id=1').fetchone()[0],'todo')
        self.assertEqual(self.patch(iid,version=3,archived=True).status_code,200)
        self.assertEqual(self.client.get('/api/tasks/1/checklist').json()['items'],[])
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM task_checklist').fetchone()[0],1)
    def test_master_only_assigned_and_only_toggle(self):
        self.login();iid=self.add().json()['id'];self.add(2)
        self.login('master6');self.assertEqual(self.client.get('/api/tasks/2/checklist').status_code,404)
        self.assertEqual(self.add().status_code,403)
        self.assertEqual(self.patch(iid,version=1,title='no').status_code,403)
        self.assertEqual(self.patch(iid,version=1,done=True).status_code,200)
        self.login('designer4');self.assertEqual(self.client.get('/api/tasks/1/checklist').status_code,404)
        self.assertEqual(self.patch(iid,version=2,done=False).status_code,404)
    def test_locked_work_and_validation_and_backup(self):
        self.login();self.assertEqual(self.add(title='   ').status_code,422)
        iid=self.add().json()['id']
        self.assertEqual(self.patch(iid,version=1,done=None).status_code,422)
        self.assertEqual(self.patch(iid,version=1,task_id=2).status_code,422)
        self.assertEqual(self.client.post('/api/tasks/1/checklist',json={'title':'csrf'}).status_code,403)
        with connect(self.path) as c:c.execute("UPDATE tasks SET status='review' WHERE id=1")
        self.assertEqual(self.add().status_code,409);self.assertEqual(self.patch(iid,version=1,done=True).status_code,409)
        with connect(self.path) as c:c.execute("UPDATE tasks SET status='todo' WHERE id=1");c.execute("UPDATE projects SET status='closed' WHERE id=1")
        self.assertEqual(self.patch(iid,version=1,done=True).status_code,409)
        archive=Path(self.tmp.name)/'checklist.tar.gz';full_backup(self.path,Path(self.tmp.name)/'uploads',archive)
        report=verify_archive(archive);self.assertEqual(report['tables_verified'],35);self.assertEqual(report['row_counts']['task_checklist'],1)
    def test_categories_and_inactive_archive(self):
        self.login()
        for kind in ['measurement','acceptance','assembly']:
            self.assertEqual(self.client.post('/api/tasks',json={'project_id':1,'title':kind,'category':kind},headers=self.headers()).status_code,201)
        self.assertEqual(self.client.post('/api/users/3/archive',headers=self.headers()).status_code,409)
        with connect(self.path) as c:c.execute('UPDATE users SET active=0 WHERE id=3')
        self.assertEqual(self.client.post('/api/users/3/archive',headers=self.headers()).status_code,200)
        self.assertNotIn(3,[u['id'] for u in self.client.get('/api/users').json()['items']])
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT assignee_id FROM tasks WHERE id=2').fetchone()[0],3)
        self.login('admin2');self.assertEqual(self.client.post('/api/users/3/archive',headers=self.headers()).status_code,403)
del CoreTests

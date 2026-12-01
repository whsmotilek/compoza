import unittest
from .test_core import CoreTests,ORIGIN
from .main import connect,migrate
from fastapi.testclient import TestClient

class ParticipantTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def post(self,path,body):return self.client.post('/api'+path,headers=self.headers(),json=body)
    def test_participant_without_credentials_is_assignable_but_cannot_login(self):
        self.login();r=self.post('/users',{'name':'Сотрудник без доступа','role':'master','login_enabled':False})
        self.assertEqual(r.status_code,201,r.text);person=r.json();self.assertEqual(person['login_enabled'],0)
        self.assertEqual(self.client.patch('/api/projects/1',headers=self.headers(),json={'version':self.client.get('/api/projects/1').json()['project']['version'],'member_ids':[6,person['id']]}).status_code,200)
        task=self.post('/tasks',{'project_id':1,'title':'Назначенная работа','assignee_id':person['id']});self.assertEqual(task.status_code,201,task.text)
        self.assertTrue(any(x['id']==person['id'] for x in self.client.get('/api/projects/1').json()['members']))
        self.assertEqual(self.login(person['username'],'12345').status_code,401)
    def test_five_digits_login_enable_disable_and_session_revocation(self):
        self.login();person=self.post('/users',{'name':'Человек','role':'master','login_enabled':False}).json();uid=person['id']
        patch={'login_enabled':True,'username':'new.master','password':'12345'}
        self.assertEqual(self.client.patch(f'/api/users/{uid}',headers=self.headers(),json={'login_enabled':True}).status_code,422)
        self.assertEqual(self.client.patch(f'/api/users/{uid}',headers=self.headers(),json=patch).status_code,200)
        worker=TestClient(self.app,base_url=ORIGIN);self.assertEqual(self.login('new.master','12345',client=worker).status_code,200)
        self.login();self.assertEqual(self.client.patch(f'/api/users/{uid}',headers=self.headers(),json={'login_enabled':False}).status_code,200)
        self.assertEqual(worker.get('/api/auth/me').status_code,401)
        self.assertEqual(self.login('new.master','12345').status_code,401)
    def test_short_password_rejected_and_protection_persists(self):
        self.login();self.assertEqual(self.post('/users',{'username':'short','name':'Short','role':'master','password':'1234'}).status_code,422)
        self.assertEqual(self.post('/users',{'username':'five','name':'Five','role':'master','password':'12345'}).status_code,201)
        for _ in range(5):self.assertEqual(self.login('five','wrong').status_code,401)
        self.assertEqual(self.login('five','12345').status_code,429)
    def test_no_login_owner_does_not_allow_disabling_last_owner(self):
        self.login();self.assertEqual(self.post('/users',{'name':'Без входа','role':'owner','login_enabled':False}).status_code,201)
        self.assertEqual(self.client.patch('/api/users/1',headers=self.headers(),json={'login_enabled':False}).status_code,409)
    def test_archived_people_hidden_and_cannot_sign_in(self):
        self.login()
        with connect(self.path) as c:c.execute('UPDATE users SET archived=1,active=0,login_enabled=0 WHERE id=4')
        self.assertNotIn(4,[x['id'] for x in self.client.get('/api/users').json()['items']])
        self.assertEqual(self.client.patch('/api/users/4',headers=self.headers(),json={'active':True}).status_code,404)
        self.assertEqual(self.login('designer4').status_code,401)
    def test_schema_four_upgrade_preserves_people(self):
        with connect(self.path) as c:
            before=[tuple(x) for x in c.execute('SELECT id,username,password_hash,active FROM users ORDER BY id')]
            c.execute('DROP TRIGGER IF EXISTS revoke_money_on_user_change');c.execute('DELETE FROM schema_version WHERE version>=5');c.execute('ALTER TABLE users DROP COLUMN login_enabled');c.execute('ALTER TABLE users DROP COLUMN archived')
        migrate(self.path)
        with connect(self.path) as c:
            after=[tuple(x) for x in c.execute('SELECT id,username,password_hash,active FROM users ORDER BY id')]
            self.assertEqual(before,after);self.assertEqual(c.execute('SELECT sum(login_enabled),sum(archived) FROM users').fetchone()[0],6)
        self.assertEqual(self.login().status_code,200)

del CoreTests
if __name__=='__main__':unittest.main()

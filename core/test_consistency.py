import unittest
from .test_core import CoreTests
from .main import connect
class ConsistencyTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def test_two_project_editors_cannot_overwrite_new_data(self):
        self.login();before=self.client.get('/api/projects/1').json()['project'];v=before['version']
        first=self.client.patch('/api/projects/1',headers=self.headers(),json={'version':v,'address':'Новый адрес'})
        self.assertEqual(first.status_code,200)
        stale=self.client.patch('/api/projects/1',headers=self.headers(),json={'version':v,'address':before['address'],'client_name':'Другой редактор'})
        self.assertEqual(stale.status_code,409)
        now=self.client.get('/api/projects/1').json()['project'];self.assertEqual(now['address'],'Новый адрес');self.assertEqual(now['client_name'],before['client_name'])
        self.assertEqual(self.client.patch('/api/projects/1',headers=self.headers(),json={'status':'paused','pause_reason':'Причина'}).status_code,422)
    def test_partial_track_update_keeps_date_and_waiting_reason(self):
        self.login()
        # Fixture projects are inserted after startup; ensure their track rows exist.
        from .workspace import ensure_tracks
        with connect(self.path) as c:ensure_tracks(c,1)
        track=self.client.get('/api/projects/1').json()['tracks'][0];path='/api/tracks/'+str(track['id'])
        r=self.client.patch(path,headers=self.headers(),json={'version':track['version'],'status':'waiting','waiting_reason':'Ожидаем решение','due_date':'2026-12-15'})
        self.assertEqual(r.status_code,200)
        r=self.client.patch(path,headers=self.headers(),json={'version':r.json()['version'],'status':'active'})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()['due_date'],'2026-12-15');self.assertEqual(r.json()['waiting_reason'],'Ожидаем решение')
        self.assertEqual(self.client.patch(path,headers=self.headers(),json={'version':track['version'],'waiting_reason':'Старая форма'}).status_code,409)
        self.assertEqual(self.client.patch(path,headers=self.headers(),json={'version':r.json()['version'],'due_date':None}).json()['due_date'],None)
    def test_track_waiting_reason_validated_for_resulting_state(self):
        self.login()
        from .workspace import ensure_tracks
        with connect(self.path) as c:ensure_tracks(c,1)
        tr=self.client.get('/api/projects/1').json()['tracks'][0];path='/api/tracks/'+str(tr['id'])
        r=self.client.patch(path,headers=self.headers(),json={'version':tr['version'],'status':'waiting','waiting_reason':'Ждем ответ'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.patch(path,headers=self.headers(),json={'version':r.json()['version'],'waiting_reason':'  '}).status_code,422)
    def test_whitespace_cannot_bypass_dependency(self):
        self.login();r=self.client.post('/api/tasks/1/dependencies',headers=self.headers(),json={'version':1,'ids':[2]});self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.patch('/api/tasks/1',headers=self.headers(),json={'version':2,'status':'in_progress','override_reason':'        '}).status_code,422)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT status FROM tasks WHERE id=1').fetchone()[0],'todo')

del CoreTests
if __name__=='__main__':unittest.main()

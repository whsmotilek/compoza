import os,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from .test_core import CoreTests,ORIGIN
from .main import connect,create_app
class NativeTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def test_inbox_scope_read_and_assignment(self):
        self.login();r=self.client.post('/api/tasks',headers=self.headers(),json={'project_id':1,'title':'Назначение','assignee_id':6});self.assertEqual(r.status_code,201);tid=r.json()['id']
        self.login('master6');items=self.client.get('/api/notifications').json()['items'];self.assertEqual(len(items),1);self.assertEqual(items[0]['task_id'],tid)
        nid=items[0]['id'];self.assertEqual(self.client.post(f'/api/notifications/{nid}/read',headers=self.headers()).status_code,200);self.assertEqual(self.client.get('/api/notifications').json()['unread'],0)
        self.login('designer4');self.assertEqual(self.client.get('/api/notifications').json()['items'],[]);self.assertEqual(self.client.post(f'/api/notifications/{nid}/read',headers=self.headers()).status_code,404)
        self.login()
        with connect(self.path) as c:c.execute('DELETE FROM members WHERE user_id=6')
        self.login('master6');self.assertEqual(self.client.get('/api/notifications').json()['items'],[])
    def device(self):return {'installation_id':'test-installation-001','token':'a'*64,'platform':'ios','environment':'sandbox'}
    def test_push_device_revoked_on_logout_and_rebound_safely(self):
        self.login('master6');self.assertEqual(self.client.post('/api/push/devices',json=self.device(),headers=self.headers()).status_code,200)
        self.assertEqual(self.client.post('/api/auth/logout',headers=self.headers()).status_code,200)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM push_devices').fetchone()[0],0)
        self.login('designer3');self.assertEqual(self.client.post('/api/push/devices',json=self.device(),headers=self.headers()).status_code,200)
        self.login('master6');self.assertEqual(self.client.post('/api/push/devices',json=self.device(),headers=self.headers()).status_code,200)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT user_id FROM push_devices').fetchone()[0],6)
        bad={**self.device(),'environment':'other'};self.assertEqual(self.client.post('/api/push/devices',json=bad,headers=self.headers()).status_code,422)
    def test_demo_cookies_and_data_are_isolated(self):
        demo=Path(self.tmp.name)/'demo.sqlite3'
        with patch.dict(os.environ,{'COMPOZA_DEMO_DB':str(demo)}):app=create_app(self.path,[ORIGIN])
        c=TestClient(app,base_url=ORIGIN);token=c.get('/demo/api/auth/csrf').json()['csrf_token'];r=c.post('/demo/api/auth/login',headers={'Origin':ORIGIN,'X-CSRF-Token':token},json={'username':'demo.owner','password':'DemoKompoza2026'});self.assertEqual(r.status_code,200)
        self.assertEqual(c.get('/api/auth/me').status_code,401);self.assertEqual(len(c.get('/demo/api/projects').json()['items']),3)
        self.assertEqual(c.post('/demo/api/push/devices',headers={'Origin':ORIGIN,'X-CSRF-Token':r.json()['csrf_token']},json=self.device()).status_code,409)
        with connect(self.path) as work,connect(demo) as test:self.assertEqual(work.execute('SELECT name FROM projects WHERE id=1').fetchone()[0],'Test A');self.assertNotEqual(test.execute('SELECT name FROM projects WHERE id=1').fetchone()[0],'Test A')
        self.login();c.cookies.update(self.client.cookies);self.assertEqual(c.get('/demo/api/auth/me').json()['user']['name'],'Александра Лесная');self.assertEqual(c.get('/api/auth/me').json()['user']['name'],'owner')
    def test_same_path_demo_refused(self):
        with patch.dict(os.environ,{'COMPOZA_DEMO_DB':str(self.path)}):
            with self.assertRaises(RuntimeError):create_app(self.path,[ORIGIN])
    def test_nested_asset_changes_update_native_client_version(self):
        root=Path(self.tmp.name)/'static';(root/'vendor').mkdir(parents=True);(root/'index.html').write_text('app');asset=root/'vendor'/'map.css';asset.write_text('first')
        with patch.dict(os.environ,{'COMPOZA_STATIC_DIR':str(root)}):
            first=TestClient(create_app(self.path,[ORIGIN]),base_url=ORIGIN).get('/api/client-version').json()['version']
            asset.write_text('second')
            second=TestClient(create_app(self.path,[ORIGIN]),base_url=ORIGIN).get('/api/client-version').json()['version']
        self.assertNotEqual(first,second)
    def test_client_version_has_no_user_data(self):
        r=self.client.get('/api/client-version');self.assertEqual(r.status_code,200);self.assertEqual(len(r.json()['version']),64);self.assertEqual(r.headers['cache-control'],'no-store')

del CoreTests

class PushDeliveryTests(unittest.TestCase):
    setUp=NativeTests.setUp
    tearDown=NativeTests.tearDown
    login=NativeTests.login
    headers=NativeTests.headers
    device=NativeTests.device
    # Keep these tests independent of all inherited inbox tests.
    def prepare_delivery(self):
        self.login('master6');self.client.post('/api/push/devices',json=self.device(),headers=self.headers())
        owner=TestClient(self.app,base_url=ORIGIN);self.login(client=owner);r=owner.post('/api/tasks',headers=self.headers(),json={'project_id':1,'title':'Свежее назначение','assignee_id':6});return r.json()['id']
    def test_delivery_is_generic_once_and_only_fresh(self):
        self.login();self.client.post('/api/tasks',headers=self.headers(),json={'project_id':1,'title':'До регистрации','assignee_id':6});self.prepare_delivery()
        from .push_worker import dispatch
        calls=[]
        def send(d,n):calls.append(n);return 200,''
        self.assertEqual(dispatch(self.path,send)['sent'],1);self.assertEqual(dispatch(self.path,send)['sent'],0);self.assertEqual(len(calls),1)
    def test_permission_revoked_before_dispatch_cancels(self):
        self.prepare_delivery()
        with connect(self.path) as c:c.execute('DELETE FROM members WHERE user_id=6')
        from .push_worker import dispatch
        calls=[];dispatch(self.path,lambda d,n:(calls.append(n) or (200,'')));self.assertEqual(calls,[])
    def test_unknown_outcome_is_not_resent(self):
        self.prepare_delivery()
        from .push_worker import dispatch
        calls=[]
        def fail(d,n):calls.append(n);raise TimeoutError()
        self.assertEqual(dispatch(self.path,fail)['held'],1);dispatch(self.path,fail);self.assertEqual(len(calls),1)
    def test_explicit_throttle_retries_but_not_immediately(self):
        self.prepare_delivery()
        from .push_worker import dispatch
        calls=[]
        def throttle(d,n):calls.append(n);return 429,'TooManyRequests'
        dispatch(self.path,throttle);dispatch(self.path,throttle);self.assertEqual(len(calls),1)
        with connect(self.path) as c:c.execute('UPDATE push_deliveries SET next_attempt=0')
        self.assertEqual(dispatch(self.path,lambda d,n:(200,''))['sent'],1)

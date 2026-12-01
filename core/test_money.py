from .test_materials import MaterialTests
from .main import connect
from datetime import date
import unittest

class MoneyTests(MaterialTests):
    def grant(self,pid=1,ids=[3],version=None):
        if version is None:version=self.client.get(f'/api/projects/{pid}').json()['project']['version']
        return self.client.patch(f'/api/projects/{pid}/money-access',headers=self.headers(),json={'version':version,'user_ids':ids})
    def publish(self,did,version=1,published=True):return self.client.post(f'/api/documents/{did}/publication',headers=self.headers(),json={'version':version,'published':published,'confirmed_review':True})
    def test_scoped_money_is_explicit_and_owner_controlled(self):
        self.login();secret=self.upload('estimate','design').json()['id'];self.login('designer3');self.assertEqual(self.client.get(f'/api/documents/{secret}/file').status_code,404);self.assertEqual(self.grant().status_code,403)
        self.login();self.assertEqual(self.grant(ids=[6]).status_code,422);self.assertEqual(self.grant(ids=[4]).status_code,422);self.assertEqual(self.grant().status_code,200)
        self.login('designer3');self.assertEqual(self.client.get(f'/api/documents/{secret}/file').status_code,200);self.assertTrue(self.client.get('/api/projects/1').json()['project']['can_money']);self.assertEqual(self.client.get('/api/projects/2').status_code,404)
        self.login();self.assertEqual(self.grant(ids=[]).status_code,200);self.login('designer3');self.assertEqual(self.client.get(f'/api/documents/{secret}/file').status_code,404)
    def test_pending_material_never_reaches_master_even_if_type_is_drawing(self):
        self.login('designer3');did=self.upload().json()['id'];self.assertEqual(self.publish(did).status_code,403)
        self.login('master6');self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,404);self.assertEqual(self.client.get(f'/api/documents/{did}/comments').status_code,404)
        self.login();self.assertEqual(self.publish(did).status_code,200);self.login('master6');self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,200)
        self.login();self.assertEqual(self.publish(did,2,False).status_code,200);self.login('master6');self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,404)
    def test_external_link_cannot_be_published_and_financial_kind_cannot_be_shared(self):
        self.login();did=self.client.post('/api/projects/1/documents',headers=self.headers(),json={'title':'Drawing link','url':'https://example.com/changeable','kind':'drawing','visibility':'team'}).json()['id'];self.assertEqual(self.publish(did).status_code,422)
        secret=self.upload('contract','design').json()['id'];self.assertEqual(self.publish(secret).status_code,422)
    def test_task_material_cannot_bypass_review(self):
        self.login('designer3');did=self.upload().json()['id'];body={'document_id':did,'title':'Drawing','url':'https://example.com','kind':'drawing','share_with_assignees':True};self.assertEqual(self.client.post('/api/tasks/1/materials',headers=self.headers(),json=body).status_code,422)
        self.login();self.publish(did);self.login('designer3');self.assertEqual(self.client.post('/api/tasks/1/materials',headers=self.headers(),json=body).status_code,201)
        self.login('master6');self.assertEqual(len(self.client.get('/api/tasks/1/materials').json()['items']),1)
        self.login();self.publish(did,2,False);self.login('master6');self.assertEqual(self.client.get('/api/tasks/1/materials').json()['items'],[])
    def test_master_own_receipt_and_money_payment_date(self):
        self.login('master6');did=self.upload('receipt','design').json()['id'];self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,200)
        self.assertEqual(self.client.patch(f'/api/documents/{did}/payment',headers=self.headers(),json={'version':1,'paid':True,'payment_date':date.today().isoformat()}).status_code,403)
        self.login('foreman5');self.assertEqual(self.client.get(f'/api/documents/{did}/file').status_code,404)
        self.login();self.assertEqual(self.client.patch(f'/api/documents/{did}/payment',headers=self.headers(),json={'version':1,'paid':True}).status_code,422)
        self.assertEqual(self.client.patch(f'/api/documents/{did}/payment',headers=self.headers(),json={'version':1,'paid':True,'payment_date':date.today().isoformat()}).status_code,200)
        self.assertEqual(self.client.patch(f'/api/documents/{did}/payment',headers=self.headers(),json={'version':1,'paid':False}).status_code,409)
        self.login('master6');doc=self.client.get('/api/documents').json()['items'][0];self.assertTrue(doc['paid']);self.assertEqual(doc['payment_date'],date.today().isoformat())
    def test_user_role_change_revokes_money(self):
        self.login();self.grant();secret=self.upload('estimate','design').json()['id']
        with connect(self.path) as c:c.execute("UPDATE users SET role='master' WHERE id=3")
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM project_money_access').fetchone()[0],0)
        self.login('designer3');self.assertEqual(self.client.get(f'/api/documents/{secret}/file').status_code,404)

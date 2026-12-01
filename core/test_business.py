import json,unittest
from unittest.mock import patch
from .test_core import CoreTests
from .main import connect
from .business import building_query
class BusinessTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def post(self,path,body=None):return self.client.post('/api'+path,headers=self.headers(),json=body)
    def patch(self,path,body):return self.client.patch('/api'+path,headers=self.headers(),json=body)
    def test_purpose_lifecycle_and_existing_unknown(self):
        self.login();p=self.client.get('/api/projects/1').json()['project'];self.assertIsNone(p['purpose'])
        r=self.patch('/projects/1',{'version':p['version'],'purpose':'living'});self.assertEqual(r.status_code,200);self.assertEqual(r.json()['purpose'],'living')
        r=self.patch('/projects/1',{'version':r.json()['version'],'purpose':'rental'});self.assertEqual(r.json()['purpose'],'rental')
        self.assertEqual(self.patch('/projects/1',{'version':r.json()['version'],'purpose':'unknown'}).status_code,422)
        self.assertIsNone(self.patch('/projects/1',{'version':r.json()['version'],'purpose':None}).json()['purpose'])
        r=self.post('/projects',{'name':'Для жизни','city':'Москва','type':'staging','purpose':'living'});self.assertEqual(r.status_code,201);self.assertEqual(r.json()['purpose'],'living')
    def test_search_master_is_real_type_and_can_submit_text(self):
        self.login();r=self.post('/tasks',{'project_id':1,'title':'Подобрать мастера','category':'search_master','assignee_id':6});self.assertEqual(r.status_code,201);t=r.json()
        self.post('/tasks/'+str(t['id'])+'/team',{'version':1,'executor_ids':[6],'reviewer_id':3});self.patch('/tasks/'+str(t['id']),{'version':2,'status':'in_progress'})
        self.login('master6');r=self.post('/tasks/'+str(t['id'])+'/submit',{'version':3,'summary':'Мастер найден, контакт передан','request_id':'search-master-acceptance-0001'});self.assertEqual(r.status_code,200,r.text)
    def test_master_directory_acl_and_edit_conflict(self):
        for user in ['owner1','admin2','foreman5']:
            self.login(user);r=self.post('/master-contacts',{'name':'Мастер '+user,'contact':'+7 000 111-22-33','comment':'Штукатурка'});self.assertEqual(r.status_code,201,r.text)
        cid=r.json()['id'];r=self.patch('/master-contacts/'+str(cid),{'version':1,'comment':'Уточнено'});self.assertEqual(r.status_code,200)
        self.assertEqual(self.patch('/master-contacts/'+str(cid),{'version':1,'contact':'Устаревшее'}).status_code,409)
        self.assertEqual(self.patch('/master-contacts/'+str(cid),{'version':2,'active':False}).status_code,200)
        for user in ['designer3','master6']:
            self.login(user);self.assertEqual(self.client.get('/api/master-contacts').status_code,403);self.assertEqual(self.post('/master-contacts',{'name':'Запрещено'}).status_code,403);self.assertEqual(self.patch('/master-contacts/'+str(cid),{'version':3,'comment':'Чужое'}).status_code,403)
    def test_master_blank_and_duplicate_validation(self):
        self.login();self.assertEqual(self.post('/master-contacts',{'name':'   '}).status_code,422)
        r=self.post('/master-contacts',{'name':'Один','contact':'12345'});self.assertEqual(r.status_code,201)
        self.assertEqual(self.post('/master-contacts',{'name':'Один','contact':'12345'}).status_code,409)
        self.assertEqual(self.patch('/master-contacts/'+str(r.json()['id']),{'version':1,'name':None}).status_code,422)
    def test_coordinates_require_pair_and_reset_with_address(self):
        self.login();self.assertEqual(self.patch('/projects/1',{'version':1,'latitude':55.75,'longitude':37.61}).status_code,422)
        r=self.patch('/projects/1',{'version':1,'address':'Москва, Тверская, 1','latitude':55.75,'longitude':37.61});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.patch('/projects/1',{'version':2,'latitude':91,'longitude':37}).status_code,422)
        self.assertEqual(self.patch('/projects/1',{'version':2,'latitude':55}).status_code,422)
        self.assertEqual(self.patch('/projects/1',{'version':2,'latitude':None,'longitude':37}).status_code,422)
        self.assertEqual(self.patch('/projects/1',{'version':1,'latitude':56,'longitude':38}).status_code,409)
        r=self.patch('/projects/1',{'version':2,'address':'Другой адрес'});self.assertIsNone(r.json()['latitude']);self.assertIsNone(r.json()['longitude'])
    def test_geocode_scope_cache_and_stale_confirmation(self):
        self.login();self.patch('/projects/1',{'version':1,'address':'Тверская, 1, кв. 21'})
        candidates=[{'latitude':55.757,'longitude':37.611,'label':'Тверская, 1','exact_building':True}]
        with patch('core.business.provider',return_value=candidates) as provider,patch('core.business.time.sleep'):
            first=self.post('/projects/1/geocode');self.assertEqual(first.status_code,200);self.assertEqual(first.json()['items'],candidates)
            self.assertTrue(self.post('/projects/1/geocode').json()['cached']);provider.assert_called_once();self.assertNotIn('21',provider.call_args[0][0]);self.assertNotIn('квартира',provider.call_args[0][0])
        self.patch('/projects/1',{'version':2,'address':'Измененный адрес'})
        self.assertEqual(self.patch('/projects/1',{'version':first.json()['project_version'],'latitude':55.757,'longitude':37.611}).status_code,409)
        self.login('designer4');self.assertEqual(self.post('/projects/1/geocode').status_code,404)
    def test_geocoder_unavailable_does_not_create_fake_point(self):
        self.login();self.patch('/projects/1',{'version':1,'address':'Тестовый адрес'})
        with patch('core.business.provider',side_effect=RuntimeError()),patch('core.business.time.sleep'):self.assertEqual(self.post('/projects/1/geocode').status_code,503)
        p=self.client.get('/api/projects/1').json()['project'];self.assertIsNone(p['latitude'])
    def test_geocode_does_not_send_apartment_or_access_details(self):
        self.assertEqual(building_query('Москва','Тверская, 1, квартира 21, код 1234'),'Москва Тверская, 1')
        self.assertNotIn('321',building_query('Москва','Тверская, 1, домофон 321'));self.assertNotIn('321',building_query('Москва','Тверская, 1, кв321'))

del CoreTests

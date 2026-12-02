from unittest.mock import patch
from pathlib import Path
from .test_core import CoreTests
from .main import connect
from .plan_templates import definition
from .archive import full_backup,verify_archive

class PlanTests(CoreTests):
    def setUp(self):
        super().setUp()
        from .workspace import ensure_tracks
        with connect(self.path) as c:
            ensure_tracks(c,1);ensure_tracks(c,2)
    def selection(self,key='layout',**fields):
        return {'key':key,'track_code':'design','title':'Планировка объекта','note':'Уточненный состав','category':'approval',**fields}
    def apply(self,items=None,version=None):
        if version is None:version=self.client.get('/api/projects/1').json()['project']['version']
        return self.client.post('/api/projects/1/plan-template',headers=self.headers(),json={'version':version,'template_version':1,'items':items or [self.selection()]})
    def test_definitions_and_brief_norms(self):
        for code in ('staging','whitebox','concrete'):
            d=definition(code);self.assertEqual(d['version'],1);self.assertEqual(len({r['key'] for r in d['items']}),len(d['items']))
            self.assertEqual(d['design_days'],14 if code=='staging' else 20)
            self.assertEqual(d['implementation_days'],45 if code=='staging' else None)
            self.assertEqual(next(r['suggested_days'] for r in d['items'] if r['key']=='layout'),3 if code=='staging' else 7)
        self.assertNotIn('rough_works',{r['key'] for r in definition('staging')['items']})
        self.assertNotEqual(next(r['title'] for r in definition('whitebox')['items'] if r['key']=='rough_works'),next(r['title'] for r in definition('concrete')['items'] if r['key']=='rough_works'))
    def test_preview_scoped_and_roles(self):
        self.login('designer3');r=self.client.get('/api/projects/1/plan-template');self.assertEqual(r.status_code,200);self.assertEqual(r.json()['code'],'staging')
        self.assertEqual(self.client.get('/api/projects/2/plan-template').status_code,404)
        for user in ('master6','foreman5','admin2'):
            self.login(user);self.assertEqual(self.client.get('/api/projects/1/plan-template').status_code,403);self.assertEqual(self.apply().status_code,403)
    def test_selected_only_and_track_provenance(self):
        self.login('designer3');r=self.apply([self.selection(assignee_id=6,planned_start_date='2026-12-05',due_date='2026-12-07')]);self.assertEqual(r.status_code,200,r.text)
        tid=r.json()['created_ids'][0];task=next(t for t in self.client.get('/api/tasks').json()['items'] if t['id']==tid)
        self.assertEqual(task['track_name'],'Дизайн и согласования');self.assertEqual(task['template_item_key'],'layout');self.assertEqual(task['template_version'],1)
        self.assertEqual(task['planned_start_date'],'2026-12-05');self.assertEqual(task['note'],'Уточненный состав')
        self.login('master6');self.assertIn(tid,[t['id'] for t in self.client.get('/api/tasks').json()['items']])
    def test_retries_archive_and_later_revision_preserve_tasks(self):
        self.login();v=self.client.get('/api/projects/1').json()['project']['version'];r=self.apply(version=v);tid=r.json()['created_ids'][0]
        with connect(self.path) as c:c.execute("UPDATE tasks SET title='Изменено вручную',archived=1 WHERE id=?",(tid,))
        again=self.apply(version=v);self.assertEqual(again.status_code,200);self.assertEqual(again.json()['created_ids'],[])
        with patch('core.plan_templates.VERSION',2):
            body={'version':v,'template_version':2,'items':[self.selection()]}
            r=self.client.post('/api/projects/1/plan-template',headers=self.headers(),json=body);self.assertEqual(r.status_code,200)
        with connect(self.path) as c:
            t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone();self.assertEqual(t['title'],'Изменено вручную');self.assertEqual(t['template_version'],1);self.assertEqual(t['archived'],1)
    def test_stale_new_selection_rejected_and_existing_untouched(self):
        self.login();v=self.client.get('/api/projects/1').json()['project']['version'];self.apply(version=v)
        r=self.apply([self.selection('survey',track_code='intake')],version=v);self.assertEqual(r.status_code,409)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM tasks').fetchone()[0],3)
    def test_invalid_selection_is_atomic(self):
        self.login()
        cases=[self.selection('unknown'),self.selection(title=' '),self.selection(assignee_id=4),self.selection(planned_start_date='2026-12-07',due_date='2026-12-01')]
        for invalid in cases:self.assertEqual(self.apply([self.selection('survey'),invalid]).status_code,422)
        self.assertEqual(self.apply([self.selection(),self.selection()]).status_code,422)
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM tasks').fetchone()[0],2);self.assertEqual(c.execute('SELECT count(*) FROM project_plans').fetchone()[0],0)
    def test_closed_project_and_revision_mismatch(self):
        self.login();body={'version':1,'template_version':900,'items':[self.selection()]};self.assertEqual(self.client.post('/api/projects/1/plan-template',headers=self.headers(),json=body).status_code,409)
        with connect(self.path) as c:c.execute("UPDATE projects SET status='closed' WHERE id=1")
        self.assertEqual(self.apply().status_code,409)
    def test_manual_task_track_validation_and_clear(self):
        self.login()
        with connect(self.path) as c:
            track=c.execute("SELECT id FROM project_tracks WHERE project_id=1 AND code='works'").fetchone()[0];foreign=c.execute('SELECT id FROM project_tracks WHERE project_id=2').fetchone()[0]
        body={'project_id':1,'title':'Ручная работа','track_id':foreign}
        self.assertEqual(self.client.post('/api/tasks',headers=self.headers(),json=body).status_code,422)
        body['track_id']=track;r=self.client.post('/api/tasks',headers=self.headers(),json=body);self.assertEqual(r.status_code,201);t=r.json()
        self.assertEqual(self.client.patch('/api/tasks/'+str(t['id']),headers=self.headers(),json={'version':t['version'],'track_id':foreign}).status_code,422)
        r=self.client.patch('/api/tasks/'+str(t['id']),headers=self.headers(),json={'version':t['version'],'track_id':None});self.assertEqual(r.status_code,200);self.assertIsNone(r.json()['track_id'])
    def test_plan_and_links_in_full_restore(self):
        self.login();tid=self.apply().json()['created_ids'][0]
        archive=Path(self.tmp.name)/'plan-full.tar.gz';full_backup(self.path,Path(self.tmp.name)/'uploads',archive);report=verify_archive(archive);self.assertEqual(report['tables_verified'],33);self.assertEqual(report['row_counts']['project_plans'],1)
        with connect(self.path) as c:self.assertIsNotNone(c.execute('SELECT track_id FROM tasks WHERE id=?',(tid,)).fetchone()[0])

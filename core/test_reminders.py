import json,unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch,MagicMock
from pathlib import Path
from .test_core import CoreTests
from .main import connect,create_app
from .reminders import generate,active_items,ZONE
from .archive import full_backup,verify_archive

NOW=datetime(2026,12,2,10,tzinfo=ZONE)
class ReminderTests(unittest.TestCase):
    setUp=CoreTests.setUp
    tearDown=CoreTests.tearDown
    login=CoreTests.login
    headers=CoreTests.headers
    def dates(self):
        with connect(self.path) as c:c.execute("UPDATE tasks SET planned_start_date='2026-12-01',due_date='2026-12-02'")
    def clock(self,now=NOW):return patch('core.reminders.moment',side_effect=lambda x=None:(x or now).astimezone(ZONE))
    def items(self,user='master6'):
        self.login(user)
        with self.clock():return self.client.get('/api/notifications').json()['items']
    def test_schedule_scope_and_dedup_restart(self):
        self.dates();self.assertEqual(generate(self.path,NOW)['created'],4);self.assertEqual(generate(self.path,NOW+timedelta(minutes=20))['created'],0)
        create_app(self.path,['https://pilot.example.test']);self.assertEqual(generate(self.path,NOW)['created'],0)
        rows=self.items();self.assertEqual({r['kind'] for r in rows},{'morning_digest','deadline_today'});self.assertEqual(self.items('designer4'),[]);self.assertEqual(self.items('owner1'),[])
        self.assertEqual(len(next(r for r in rows if r['kind']=='morning_digest')['digest_items']),1)
    def test_moscow_clock_quiet_hours_and_no_late_backfill(self):
        self.dates();self.assertEqual(generate(self.path,datetime(2026,12,2,5,59,tzinfo=timezone.utc))['created'],0)
        self.assertEqual(generate(self.path,datetime(2026,12,2,6,tzinfo=timezone.utc))['created'],2)
        self.assertEqual(generate(self.path,NOW.replace(hour=19))['created'],0)
        with connect(self.path) as c:c.execute('DELETE FROM reminder_items');c.execute('DELETE FROM reminder_runs');c.execute('DELETE FROM notifications')
        self.assertEqual(generate(self.path,NOW.replace(hour=14))['created'],0)
    def test_tomorrow_only_at_afternoon_slot(self):
        with connect(self.path) as c:c.execute("UPDATE tasks SET due_date='2026-12-03'")
        self.assertEqual(generate(self.path,NOW.replace(hour=15))['created'],0);self.assertEqual(generate(self.path,NOW.replace(hour=16))['created'],2);self.assertEqual(generate(self.path,NOW.replace(hour=17))['created'],0)
    def test_settings_are_personal_and_cancel_existing_reminders(self):
        self.dates();generate(self.path,NOW);self.login('master6')
        body={'morning':False,'deadlines':False,'review':False}
        self.assertEqual(self.client.patch('/api/notifications/preferences',json=body).status_code,403)
        self.assertEqual(self.client.patch('/api/notifications/preferences',headers=self.headers(),json=body).status_code,200)
        with self.clock():self.assertEqual(self.client.get('/api/notifications').json()['items'],[])
        self.login('designer3');self.assertTrue(self.client.get('/api/notifications').json()['preferences']['morning'])
    def test_reassignment_and_closed_or_paused_project_hide_reminders(self):
        self.dates();generate(self.path,NOW)
        with connect(self.path) as c:c.execute('UPDATE tasks SET assignee_id=3 WHERE id=1')
        self.assertEqual(self.items(),[])
        for state in ('paused','closed'):
            with connect(self.path) as c:c.execute('UPDATE projects SET status=? WHERE id=1',(state,))
            self.assertEqual(self.items('designer3'),[])
    def test_digest_revalidates_each_task_and_replaces_removed_anchor(self):
        self.dates()
        with connect(self.path) as c:c.execute('UPDATE tasks SET assignee_id=6 WHERE id=2')
        generate(self.path,NOW)
        with connect(self.path) as c:c.execute('UPDATE tasks SET archived=1 WHERE id=1')
        digest=next(r for r in self.items() if r['kind']=='morning_digest');self.assertEqual(digest['task_id'],2);self.assertEqual([x['id'] for x in digest['digest_items']],[2])
    def review(self,age=25,actor=6):
        with connect(self.path) as c:
            c.execute("UPDATE tasks SET status='review',reviewer_id=3 WHERE id=1")
            return c.execute('INSERT INTO task_submissions(task_id,attempt,actor_id,summary,request_id,at) VALUES(1,1,?,?,?,?)',(actor,'На проверку','reminder-review-001',(NOW-timedelta(hours=age)).astimezone(timezone.utc).isoformat())).lastrowid
    def test_review_24_hours_daily_and_reviewer_only(self):
        self.review();generate(self.path,NOW);items=self.items('designer3');self.assertIn('review_waiting',[r['kind'] for r in items]);self.assertNotIn('review_waiting',[r['kind'] for r in self.items()]);self.assertEqual(generate(self.path,NOW+timedelta(hours=1))['created'],0)
        self.assertGreater(generate(self.path,NOW+timedelta(days=1))['created'],0)
    def test_recent_and_own_review_do_not_remind(self):
        self.review(age=23);generate(self.path,NOW);self.assertNotIn('review_waiting',[r['kind'] for r in self.items('designer3')])
    def test_own_submission_never_awaits_self_review(self):
        self.review(actor=3);self.assertEqual(generate(self.path,NOW)['created'],0)
    def test_decision_or_new_attempt_cancels_stale_review(self):
        self.review();generate(self.path,NOW)
        with connect(self.path) as c:c.execute('INSERT INTO task_submissions(task_id,attempt,actor_id,summary,request_id,at) VALUES(1,2,6,?,?,?)',('Исправлено','reminder-review-002',NOW.astimezone(timezone.utc).isoformat()))
        self.assertNotIn('review_waiting',[r['kind'] for r in self.items('designer3')])
        with connect(self.path) as c:c.execute("UPDATE tasks SET status='done' WHERE id=1")
        self.assertEqual(self.items('designer3'),[])
    def test_due_date_move_and_next_day_cancel_old_items(self):
        self.dates();generate(self.path,NOW)
        with connect(self.path) as c:c.execute("UPDATE tasks SET due_date='2026-12-20',planned_start_date='2026-12-20'")
        self.assertEqual(self.items(),[])
        self.login('master6')
        with self.clock(NOW+timedelta(days=1)):self.assertEqual(self.client.get('/api/notifications').json()['items'],[])
    def test_push_recheck_and_once_with_mock_transport(self):
        self.dates();self.login('master6');device={'installation_id':'reminder-install-001','token':'a'*64,'platform':'ios','environment':'production'};self.assertEqual(self.client.post('/api/push/devices',json=device,headers=self.headers()).status_code,200)
        generate(self.path,NOW);calls=[]
        from .push_worker import dispatch
        with self.clock(),patch('core.push_worker.time.time',return_value=NOW.timestamp()):
            self.assertEqual(dispatch(self.path,lambda d,n:(calls.append(n) or (200,'')))['sent'],2)
            self.assertEqual(dispatch(self.path,lambda d,n:(200,''))['sent'],0)
        self.assertEqual(len(calls),2)
    def test_push_payload_private_and_existing_native_route(self):
        from .push_worker import transmit
        response=MagicMock(status_code=200);response.json.return_value={};client=MagicMock();client.__enter__.return_value=client;client.post.return_value=response
        with patch('httpx.Client',return_value=client),patch('core.push_worker.bearer',return_value='fake'):
            transmit({'environment':'production','installation_id':'reminder-install-001','token':'a'*64},{'id':12,'kind':'morning_digest','task_id':1,'user_id':6})
        payload=client.post.call_args.kwargs['json'];self.assertEqual(payload['task_id'],-12);self.assertNotIn('Own task',json.dumps(payload));self.assertNotIn('Test A',json.dumps(payload))
    def test_disabled_preferences_cancel_push_before_transport(self):
        self.dates();self.login('master6');device={'installation_id':'cancel-reminder-001','token':'b'*64,'platform':'macos','environment':'production'};self.client.post('/api/push/devices',json=device,headers=self.headers());generate(self.path,NOW)
        self.client.patch('/api/notifications/preferences',headers=self.headers(),json={'morning':False,'deadlines':False,'review':False})
        from .push_worker import dispatch
        calls=[]
        with self.clock(),patch('core.push_worker.time.time',return_value=NOW.timestamp()):dispatch(self.path,lambda d,n:(calls.append(n) or (200,'')))
        self.assertEqual(calls,[])
        with connect(self.path) as c:self.assertEqual({r[0] for r in c.execute('SELECT state FROM push_deliveries')},{'cancelled'})
    def test_reviewer_change_revokes_old_reminder_and_notifies_new_reviewer(self):
        self.review();generate(self.path,NOW)
        with connect(self.path) as c:c.execute('INSERT INTO members VALUES(1,4)');c.execute('UPDATE tasks SET reviewer_id=4 WHERE id=1')
        self.assertEqual(self.items('designer3'),[]);generate(self.path,NOW)
        self.assertIn('review_waiting',[r['kind'] for r in self.items('designer4')])
    def test_full_archive_restores_preferences_and_runs(self):
        self.dates();generate(self.path,NOW);self.login('master6');self.client.patch('/api/notifications/preferences',headers=self.headers(),json={'morning':True,'deadlines':False,'review':True})
        archive=Path(self.tmp.name)/'reminders.tar.gz';full_backup(self.path,Path(self.tmp.name)/'uploads',archive);report=verify_archive(archive);self.assertEqual(report['tables_verified'],35);self.assertEqual(report['row_counts']['reminder_runs'],4);self.assertEqual(report['row_counts']['notification_preferences'],1)
    def test_remember_device_is_opt_in_and_revoked_on_logout(self):
        self.login('master6');normal=self.client.get('/api/auth/me').json()
        with connect(self.path) as c:short=c.execute('SELECT expires FROM sessions WHERE user_id=6').fetchone()[0]
        token=self.client.get('/api/auth/csrf').json()['csrf_token']
        r=self.client.post('/api/auth/login',headers={'Origin':'https://pilot.example.test','X-CSRF-Token':token},json={'username':'master6','password':'unit-test-only-password','remember_device':True})
        self.assertEqual(r.status_code,200);self.csrf=r.json()['csrf_token']
        with connect(self.path) as c:long=c.execute('SELECT expires FROM sessions WHERE user_id=6').fetchone()[0]
        self.assertAlmostEqual(long-short,30*86400-8*3600,delta=5);self.assertIn('Max-Age=2592000',r.headers['set-cookie'])
        self.client.post('/api/push/devices',json={'installation_id':'long-session-001','token':'c'*64,'platform':'ios','environment':'production'},headers=self.headers())
        self.client.post('/api/auth/logout',headers=self.headers())
        with connect(self.path) as c:self.assertEqual(c.execute('SELECT count(*) FROM push_devices').fetchone()[0],0)

del CoreTests

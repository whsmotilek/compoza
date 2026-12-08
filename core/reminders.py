"""Scheduled reminders, Moscow UTC+3, scoped and revalidated before viewing/sending."""
import json
from datetime import datetime,timezone,timedelta
from .main import connect

ZONE=timezone(timedelta(hours=3))
KINDS={'morning_digest':'morning','deadline_tomorrow':'deadlines','deadline_today':'deadlines','review_waiting':'review'}
LABELS={'morning_digest':'Утренняя сводка','deadline_tomorrow':'Срок задачи завтра','deadline_today':'Срок задачи сегодня','review_waiting':'Результат ожидает приемки больше суток'}

def preferences(c,uid):
    row=c.execute('SELECT morning,deadlines,review FROM notification_preferences WHERE user_id=?',(uid,)).fetchone()
    return {k:bool(row[k]) if row else True for k in ('morning','deadlines','review')}

def moment(now=None):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError('Timezone-aware time required')
    return now.astimezone(ZONE)

def accessible(c,u,t):
    p=c.execute('SELECT * FROM projects WHERE id=?',(t['project_id'],)).fetchone()
    if not p or p['status']!='active':return False
    from .permissions import has
    if not has(c,u,'projects') or not has(c,u,'tasks'):return False
    member=u['role'] in ('owner','admin') or u['id'] in (p['designer_id'],p['foreman_id']) or c.execute('SELECT 1 FROM members WHERE project_id=? AND user_id=?',(p['id'],u['id'])).fetchone()
    if not member:return False
    return u['role']!='master' or assigned(c,u,t)

def assigned(c,u,t):
    return t['assignee_id']==u['id'] or bool(c.execute('SELECT 1 FROM task_executors WHERE task_id=? AND user_id=?',(t['id'],u['id'])).fetchone())

def pending_review(c,u,t,now,submission_id=None):
    if u['role']=='master' or t['status']!='review' or t['reviewer_id']!=u['id']:return None
    s=c.execute('SELECT * FROM task_submissions WHERE task_id=? ORDER BY attempt DESC LIMIT 1',(t['id'],)).fetchone()
    if not s or (submission_id is not None and s['id']!=submission_id) or s['actor_id']==u['id'] or c.execute('SELECT 1 FROM task_reviews WHERE submission_id=?',(s['id'],)).fetchone():return None
    if now-datetime.fromisoformat(s['at'].replace('Z','+00:00'))<timedelta(hours=24):return None
    return s['id']

def qualifies(c,u,t,kind,now,submission_id=None):
    if t['archived'] or not accessible(c,u,t):return False
    day=now.date().isoformat()
    if kind=='review_waiting':return bool(pending_review(c,u,t,now,submission_id))
    if kind=='morning_digest' and t['status']=='review':return u['role']!='master' and t['reviewer_id']==u['id'] and bool(c.execute('SELECT 1 FROM task_submissions s WHERE s.task_id=? AND s.actor_id<>? AND s.id=(SELECT id FROM task_submissions WHERE task_id=? ORDER BY attempt DESC LIMIT 1) AND NOT EXISTS(SELECT 1 FROM task_reviews r WHERE r.submission_id=s.id)',(t['id'],u['id'],t['id'])).fetchone())
    if t['status'] not in ('todo','in_progress') or not assigned(c,u,t):return False
    if kind=='deadline_today':return t['due_date']==day
    if kind=='deadline_tomorrow':return t['due_date']==(now.date()+timedelta(days=1)).isoformat()
    if kind=='morning_digest':
        return bool((t['due_date'] and t['due_date']<=day) or (t['planned_start_date'] and t['planned_start_date']<=day and (not t['due_date'] or t['due_date']>=day)) or (t['status']=='in_progress' and not t['planned_start_date'] and not t['due_date']))
    return False

def active_items(c,u,n,now=None,for_push=False):
    now=moment(now);run=c.execute('SELECT * FROM reminder_runs WHERE notification_id=?',(n['id'],)).fetchone()
    if not run or run['user_id']!=u['id'] or run['local_date']!=now.date().isoformat() or not preferences(c,u['id'])[KINDS[run['kind']]]:return []
    if for_push and (not 9<=now.hour<19 or now-datetime.fromisoformat(n['at'].replace('Z','+00:00'))>timedelta(hours=1)):return []
    return [dict(t) for t in c.execute('SELECT t.*,p.name project_name FROM reminder_items i JOIN tasks t ON t.id=i.task_id JOIN projects p ON p.id=t.project_id WHERE i.notification_id=? ORDER BY t.due_date,t.id',(n['id'],)) if qualifies(c,u,t,run['kind'],now,run['submission_id'])]

def generate(path,now=None):
    now=moment(now)
    if not 9<=now.hour<19:return {'created':0}
    day=now.date().isoformat();stamp=now.astimezone(timezone.utc).isoformat().replace('+00:00','Z');created=0
    with connect(path) as c:
        c.execute('BEGIN IMMEDIATE')
        tasks=c.execute("SELECT t.* FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.archived=0 AND p.status='active' AND t.status<>'done'").fetchall()
        for u in c.execute('SELECT * FROM users WHERE active=1 AND archived=0 AND login_enabled=1').fetchall():
            prefs=preferences(c,u['id'])
            def emit(kind,rows,subject='all',submission=None):
                nonlocal created
                if not rows:return
                key=f"{day}:{u['id']}:{kind}:{subject}"
                if c.execute('SELECT 1 FROM reminder_runs WHERE key=?',(key,)).fetchone():return
                aid=c.execute("INSERT INTO audit(actor_id,action,entity,entity_id,details) VALUES(NULL,'scheduled_reminder','notification',NULL,'{}')").lastrowid
                nid=c.execute('INSERT INTO notifications(user_id,audit_id,task_id,kind,at) VALUES(?,?,?,?,?)',(u['id'],aid,rows[0]['id'],kind,stamp)).lastrowid
                c.execute('INSERT INTO reminder_runs VALUES(?,?,?,?,?,?)',(key,nid,u['id'],kind,day,submission))
                c.executemany('INSERT INTO reminder_items VALUES(?,?)',[(nid,t['id']) for t in rows]);created+=1
            if prefs['morning'] and 9<=now.hour<11:emit('morning_digest',[t for t in tasks if qualifies(c,u,t,'morning_digest',now)])
            for kind,enabled in [('deadline_today',10<=now.hour<12),('deadline_tomorrow',16<=now.hour<18)]:
                if prefs['deadlines'] and enabled:
                    for t in tasks:
                        if qualifies(c,u,t,kind,now):emit(kind,[t],str(t['id']))
            if prefs['review']:
                for t in tasks:
                    if accessible(c,u,t):
                        sid=pending_review(c,u,t,now)
                        if sid:emit('review_waiting',[t],str(sid),sid)
    return {'created':created}

def display(c,u,n):
    if n['kind'] not in KINDS:return n
    items=active_items(c,u,n)
    if not items:return None
    n['task_id']=items[0]['id'];n['label']=LABELS[n['kind']]
    if n['kind']=='morning_digest':
        n['task_title']=f"Задач в сводке: {len(items)}";n['project_name']='Ваши работы и результаты на проверке'
        n['digest_items']=[{k:t[k] for k in ('id','title','project_name','status','planned_start_date','due_date')} for t in items]
    else:n['task_title']=items[0]['title'];n['project_name']=items[0]['project_name']
    return n

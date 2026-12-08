"""Project-scoped capabilities; no role implicitly inherits financial access."""
FINANCIAL={'estimate','contract','receipt'}
SHARED={'drawing','design_project'}

def participant(c,uid,pid):
    return bool(c.execute('SELECT 1 FROM projects p WHERE p.id=? AND (p.designer_id=? OR p.foreman_id=? OR EXISTS(SELECT 1 FROM members m WHERE m.project_id=p.id AND m.user_id=?))',(pid,uid,uid,uid)).fetchone())

def money(c,u,pid):
    if u['role']=='owner':return True
    return u['role'] in ('admin','designer','foreman') and participant(c,u['id'],pid) and bool(c.execute('SELECT 1 FROM project_money_access WHERE project_id=? AND user_id=?',(pid,u['id'])).fetchone())

def can_read_document(c,u,d):
    from .permissions import has
    if not has(c,u,'projects') or not has(c,u,'materials'):return False
    if u['role']=='owner':return True
    if d['kind']=='receipt' and d['actor_id']==u['id']:return True
    if d['kind'] in FINANCIAL:return d['visibility']!='owners' and money(c,u,d['project_id'])
    if u['role']=='designer':return d['visibility'] in ('design','team')
    return d['visibility']=='team' and d['kind'] in SHARED and bool(d['published_at'])

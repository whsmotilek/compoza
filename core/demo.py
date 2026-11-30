"""Only fictional data, in a separate database. Never seed the working database."""
import secrets
from datetime import date,timedelta
from .workspace import ensure_tracks

def seed(path):
    from .main import connect,password_hash
    with connect(path) as c:
        if c.execute('SELECT count(*) FROM users').fetchone()[0]:return
        for uid,name,role in [(1,'Александра Лесная','owner'),(2,'Мария Светлова','designer'),(3,'Павел Речной','foreman'),(4,'Илья Соснов','master'),(5,'Ольга Тихая','designer')]:
            c.execute('INSERT INTO users(id,username,name,role,password_hash,login_enabled) VALUES(?,?,?,?,?,?)',(uid,'demo.owner' if uid==1 else 'demo.person'+str(uid),name,role,password_hash('DemoKompoza2026' if uid==1 else secrets.token_urlsafe(32)),int(uid==1)))
        for pid,name,city,kind,days,designer in [(1,'Квартира «Светлый берег»','Москва','staging',18,2),(2,'Дом «Тихая роща»','Петербург','whitebox',65,5),(3,'Студия «Теплый свет»','Москва','concrete',38,2)]:
            c.execute('INSERT INTO projects(id,name,city,type,designer_id,foreman_id,target_date,address,access_note) VALUES(?,?,?,?,?,?,?,?,?)',(pid,name,city,kind,designer,3,(date.today()+timedelta(days=days)).isoformat(),'Вымышленный адрес, дом '+str(pid),'Демонстрационное пространство. Все имена и объекты вымышлены.'))
            for uid in (3,4):c.execute('INSERT INTO members VALUES(?,?)',(pid,uid))
            ensure_tracks(c,pid)
        cid=c.execute("INSERT INTO contractors(name,specialty,note) VALUES('Бригада «Контур»','Отделочные работы','Вымышленный подрядчик')").lastrowid
        for i,(pid,title,status,assigned,urgent,important) in enumerate([(1,'Согласовать расстановку мебели','todo',2,1,1),(1,'Подготовить стены к окраске','in_progress',4,0,1),(1,'Подобрать текстиль','todo',None,0,0),(2,'Проверить размеры кухни','todo',3,1,0),(2,'Подготовить схему освещения','todo',5,0,1),(3,'Принять отделочные материалы','done',3,0,0)],1):
            c.execute('INSERT INTO tasks(id,project_id,title,status,assignee_id,planned_start_date,due_date,is_urgent,is_important,note) VALUES(?,?,?,?,?,?,?,?,?,?)',(i,pid,title,status,assigned,(date.today()+timedelta(days=i-2)).isoformat(),(date.today()+timedelta(days=i+3)).isoformat(),urgent,important,'Демонстрационная задача. Можно менять данные для знакомства с системой.'))
            if assigned:c.execute('INSERT INTO task_executors VALUES(?,?)',(i,assigned))
        c.execute('INSERT INTO task_contractors VALUES(2,?)',(cid,))

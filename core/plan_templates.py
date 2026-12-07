"""Reviewed brief-based plan definitions. Revisions never rewrite project tasks."""
from datetime import date
from typing import Literal
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict

VERSION=1
TRACK_CODES=('intake','design','works','supply','handover')

def definition(code):
    if code not in ('staging','whitebox','concrete'):raise HTTPException(422,'Unknown project type')
    staging=code=='staging'
    rows=[]
    def item(key,track,title,note='',days=None,selected=True,category='task'):
        rows.append(dict(key=key,track_code=track,title=title,note=note,suggested_days=days,selected=selected,category=category))
    item('intake','intake','Принять объект и зафиксировать исходные данные','Проверить адрес, контакты заказчика, количество ключей и бриф. Само задание не заменяет паспорт объекта.')
    item('survey','intake','Сделать замеры и фотофиксацию','Приложить фактические размеры и фото. Проверить расхождения перед зависимыми работами.')
    item('context','intake','Подготовить чат, референсы и условия доступа','Сохранить ссылку на чат и материалы; уточнить пропуска, ключи и ограничения УК.')
    item('layout','design','Подготовить и согласовать планировку',days=3 if staging else 7,category='approval')
    item('presentation','design','Подготовить смету и презентацию для проверки','Смету хранить только в закрытых финансовых материалах. Проверка руководителем и согласование с заказчиком выполняются отдельно.',7 if staging else 14,category='approval')
    item('revisions','design','Внести правки в дизайн-проект','При необходимости после обратной связи.',5,False)
    item('scope','design','Согласовать ТЗ и состав работ','Выбрать только нужные работы. Проверить согласование с руководителем и заказчиком.',3,category='approval')
    item('protect','supply','Подготовить защиту и расходные материалы','Гофрокартон для пола, веник, совок, тряпки, ведро. Состав уточняет прораб.',3)
    if not staging:
        item('rough_materials','supply','Подготовить закупку черновых материалов','Прораб определяет состав по согласованному ТЗ.',3)
        item('rough_works','works','Выполнить черновые работы по ТЗ' if code=='concrete' else 'Проверить и подготовить whitebox к отделке','Объем, последовательность и сроки назначить после обследования. Перечень капитальных работ не задан нормативом.',selected=False)
        item('finish','works','Выполнить чистовую отделку по ТЗ','Полы, стены, потолок, розетки, выключатели, плитка и сантехника — только согласованный объем.',selected=False)
    item('finish_materials','supply','Подготовить чистовые материалы','Дизайнер готовит состав; прораб сообщает дату готовности объекта к завозу.',3)
    for key,title in [('lights','Освещение и карнизы'),('skirting','Плинтусы'),('panels','Панели'),('mouldings','Молдинги')]:
        item(key,'works',title,'Включить, если предусмотрено согласованным ТЗ.',selected=False)
    item('furniture_measure','supply','Проверить замеры для заказа мебели','Сверить фактические размеры после ремонта, зафиксировать дату и автора замера.')
    for key,title in [('kitchen_order','Заказать кухню'),('wardrobes_order','Заказать шкафы'),('soft_order','Заказать мягкую мебель'),('other_order','Заказать остальные позиции комплектации')]:
        item(key,'supply',title,'Состав и срок поставки уточнить по объекту. Учет заказа и его позиций ведется отдельно.',selected=False)
    item('delivery','supply','Организовать доставку и приемку','Назначить встречающего, проверить комплектность и состояние. Для нескольких доставок создать отдельные задачи.',selected=False,category='delivery')
    item('trades','works','Выполнить сантехнические, электрические и малярные работы','Уточнить состав по ТЗ и распределить исполнителей. Сдать фото результата.',7,False)
    item('wardrobe_assembly','works','Собрать шкафы','Сверить чертеж и фактическую готовность.',selected=False)
    item('kitchen_assembly','works','Собрать и проверить кухню','Фартук, дверки, ручки, розетки, подсветка, фильтр — по ТЗ.',selected=False)
    item('rubbish','works','Вывезти мусор')
    item('lock','handover','Заменить личинку замка','При необходимости перед передачей ключей.',selected=False)
    item('cleaning','handover','Организовать клининг','Согласовать результат с дизайнером и руководителем.')
    item('decor','handover','Выполнить декорирование')
    item('photos','handover','Провести фотосессию')
    item('keys','handover','Передать ключи заказчику','Передачу организует руководитель.',category='approval')
    item('act','handover','Подписать акт приема-передачи','Акт хранить в закрытых материалах; не открывать мастерам.',category='approval')
    item('rework','handover','Устранить замечания после сдачи','Согласовать перечень, ответственных и сроки. Не закрывать замечания без проверки.',selected=False)
    return dict(code=code,version=VERSION,title={'staging':'Стейджинг','whitebox':'Whitebox','concrete':'Бетон'}[code],design_days=14 if staging else 20,implementation_days=45 if staging else None,items=rows)

class PlanItem(BaseModel):
    model_config=ConfigDict(extra='forbid')
    key:str=Field(min_length=1,max_length=80)
    track_code:Literal['intake','design','works','supply','handover']
    title:str=Field(min_length=1,max_length=300)
    note:str=Field(default='',max_length=4000)
    category:Literal['task','delivery','access','approval','search_master','measurement','acceptance','assembly']='task'
    assignee_id:int|None=None
    planned_start_date:date|None=None
    due_date:date|None=None

class ApplyPlan(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version:int=Field(ge=1)
    template_version:int=Field(ge=1)
    items:list[PlanItem]=Field(min_length=1,max_length=100)

def check_track(c,pid,track_id):
    if track_id is not None and not c.execute('SELECT 1 FROM project_tracks WHERE id=? AND project_id=?',(track_id,pid)).fetchone():raise HTTPException(422,'Track must belong to task project')

def install_plans(app,db,session,csrf,allowed_project,check_assignee,audit):
    def allowed(c,u,pid):
        p=allowed_project(c,u,pid)
        if u['role']!='owner' and not (u['role']=='designer' and p['designer_id']==u['id']):raise HTTPException(403,'Only project designer or owner can apply plan')
        return p
    @app.get('/api/projects/{pid}/plan-template')
    def preview(pid:int,request:Request):
        with db() as c:
            u=session(request,c);p=allowed(c,u,pid)
            return {**definition(p['type']),'project_version':p['version'],'existing_keys':[r[0] for r in c.execute('SELECT template_item_key FROM tasks WHERE project_id=? AND template_code=? AND template_item_key IS NOT NULL',(pid,p['type']))]}
    @app.post('/api/projects/{pid}/plan-template')
    def apply(pid:int,body:ApplyPlan,request:Request):
        with db() as c:
            csrf(request,c);u=session(request,c);c.execute('BEGIN IMMEDIATE');p=allowed(c,u,pid)
            if p['status']=='closed':raise HTTPException(409,'Reopen project before adding work')
            template=definition(p['type']);keys={r['key'] for r in template['items']}
            if body.template_version!=template['version']:raise HTTPException(409,'Template changed; reopen plan')
            if len({r.key for r in body.items})!=len(body.items):raise HTTPException(422,'Duplicate template item')
            # Validate the entire selection before creating any task.
            for r in body.items:
                if r.key not in keys or not r.title.strip():raise HTTPException(422,'Invalid template item')
                if r.planned_start_date and r.due_date and r.due_date<r.planned_start_date:raise HTTPException(422,'End date precedes start date')
                check_assignee(c,pid,r.assignee_id)
            existing={r['template_item_key']:r['id'] for r in c.execute('SELECT id,template_item_key FROM tasks WHERE project_id=? AND template_code=? AND template_item_key IS NOT NULL',(pid,p['type']))}
            pending=[r for r in body.items if r.key not in existing]
            if pending and p['version']!=body.version:raise HTTPException(409,'Project changed; reopen plan')
            tracks={r['code']:r['id'] for r in c.execute('SELECT id,code FROM project_tracks WHERE project_id=?',(pid,))}
            created=[]
            for r in pending:
                if r.track_code not in tracks:raise HTTPException(409,'Project tracks unavailable; refresh')
                tid=c.execute('INSERT INTO tasks(project_id,title,note,category,assignee_id,planned_start_date,due_date,track_id,template_code,template_version,template_item_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(pid,r.title.strip(),r.note.strip(),r.category,r.assignee_id,r.planned_start_date.isoformat() if r.planned_start_date else None,r.due_date.isoformat() if r.due_date else None,tracks[r.track_code],template['code'],template['version'],r.key)).lastrowid
                if r.assignee_id:c.execute('INSERT INTO task_executors VALUES(?,?)',(tid,r.assignee_id))
                audit(c,u['id'],'create','task',tid)
                created.append(tid)
            if created:
                c.execute('INSERT INTO project_plans(project_id,template_code,template_version,applied_by) VALUES(?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET template_code=excluded.template_code,template_version=excluded.template_version,applied_by=excluded.applied_by,applied_at=strftime(\'%Y-%m-%dT%H:%M:%SZ\',\'now\')',(pid,template['code'],template['version'],u['id']))
                c.execute('UPDATE projects SET version=version+1 WHERE id=?',(pid,))
                audit(c,u['id'],'plan_applied','project',pid,{'template':template['code'],'revision':template['version'],'created':len(created)})
            return {'created_ids':created,'skipped_count':len(body.items)-len(created)}

"""Private master contacts and scoped, cached building geocoding."""
import hashlib,json,math,os,re,threading,time
from fastapi import HTTPException,Request
from pydantic import BaseModel,Field

_GATE=threading.Lock()
_LAST=0.0

class MasterCreate(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    contact:str=Field(default='',max_length=300)
    comment:str=Field(default='',max_length=4000)
class MasterPatch(BaseModel):
    version:int=Field(ge=1)
    name:str|None=Field(default=None,min_length=1,max_length=200)
    contact:str|None=Field(default=None,max_length=300)
    comment:str|None=Field(default=None,max_length=4000)
    active:bool|None=None

def building_query(city,address):
    # Never send client names, access notes, apartment numbers or floor details.
    address=re.split(r'(?:,|;)\s*(?:квартира|кв|этаж|эт|подъезд|код|домофон|офис|оф)(?=\.|\s|\d|$)',address,flags=re.I)[0]
    return ' '.join((city+' '+address).split())[:500]

def provider(query):
    import httpx
    key=os.environ.get('COMPOZA_YANDEX_GEOCODER_KEY','')
    if key:
        response=httpx.get('https://geocode-maps.yandex.ru/1.x/',params={'apikey':key,'format':'json','geocode':query,'results':5},headers={'Referer':os.environ.get('COMPOZA_MAP_ORIGIN','https://compoza.95-163-227-180.sslip.io')+'/'},timeout=8)
        response.raise_for_status();out=[]
        for item in response.json().get('response',{}).get('GeoObjectCollection',{}).get('featureMember',[])[:5]:
            g=item.get('GeoObject',{});coords=g.get('Point',{}).get('pos','').split();meta=g.get('metaDataProperty',{}).get('GeocoderMetaData',{})
            if len(coords)!=2:continue
            lon,lat=map(float,coords)
            if not (math.isfinite(lat) and math.isfinite(lon) and -90<=lat<=90 and -180<=lon<=180):continue
            out.append({'latitude':lat,'longitude':lon,'label':meta.get('text') or query,'exact_building':meta.get('kind')=='house' and meta.get('precision') in ('exact','number')})
        return sorted(out,key=lambda x:not x['exact_building'])
    endpoint=os.environ.get('COMPOZA_GEOCODER_URL','https://photon.komoot.io/api/')
    if not endpoint.startswith('https://'):raise RuntimeError('HTTPS geocoder required')
    response=httpx.get(endpoint,params={'q':query,'limit':5},headers={'User-Agent':'Kompoza/1.0 (https://whsmotilek.github.io/compoza/)'},timeout=8)
    response.raise_for_status();out=[]
    for feature in response.json().get('features',[])[:5]:
        geo=feature.get('geometry',{});coords=geo.get('coordinates',[]);p=feature.get('properties',{})
        if geo.get('type')!='Point' or len(coords)<2:continue
        lon,lat=map(float,coords[:2])
        if not (math.isfinite(lat) and math.isfinite(lon) and -90<=lat<=90 and -180<=lon<=180):continue
        label=', '.join(dict.fromkeys(str(p[k]) for k in ('city','district','street','housenumber','name') if p.get(k)))
        out.append({'latitude':lat,'longitude':lon,'label':label or query,'exact_building':bool(p.get('housenumber'))})
    return sorted(out,key=lambda x:not x['exact_building'])

def install_business(app,db,session,csrf,allowed_project,audit):
    def staff(request,c,write=False):
        u=session(request,c)
        from .permissions import has
        if not has(c,u,'masters') or write and u['role']!='owner':raise HTTPException(403,'Master directory restricted')
        return u
    @app.get('/api/map-config')
    def map_config(request:Request):
        with db() as c:session(request,c)
        return {'provider':'yandex','geocoder':'yandex' if os.environ.get('COMPOZA_YANDEX_GEOCODER_KEY') else 'photon','key':os.environ.get('COMPOZA_YANDEX_KEY','')}
    @app.get('/api/master-contacts')
    def masters(request:Request):
        with db() as c:
            staff(request,c)
            return {'items':[dict(r) for r in c.execute('SELECT * FROM master_contacts ORDER BY active DESC,name,id')]}
    @app.post('/api/master-contacts',status_code=201)
    def add_master(body:MasterCreate,request:Request):
        with db() as c:
            csrf(request,c);u=staff(request,c,True)
            if not body.name.strip():raise HTTPException(422,'Name required')
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM master_contacts WHERE name=? AND contact=? AND active=1',(body.name.strip(),body.contact.strip())).fetchone():raise HTTPException(409,'Master contact already exists')
            uid=c.execute('INSERT INTO master_contacts(name,contact,comment,created_by) VALUES(?,?,?,?)',(body.name.strip(),body.contact.strip(),body.comment.strip(),u['id'])).lastrowid
            audit(c,u['id'],'create','master_contact',uid)
            return dict(c.execute('SELECT * FROM master_contacts WHERE id=?',(uid,)).fetchone())
    @app.patch('/api/master-contacts/{uid}')
    def update_master(uid:int,body:MasterPatch,request:Request):
        with db() as c:
            csrf(request,c);u=staff(request,c,True);fields=body.model_dump(exclude_unset=True);fields.pop('version')
            if not fields or any(v is None for v in fields.values()) or ('name' in fields and not fields['name'].strip()):raise HTTPException(422,'Non-empty changes required')
            fields={k:v.strip() if isinstance(v,str) else v for k,v in fields.items()};c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM master_contacts WHERE id=?',(uid,)).fetchone():raise HTTPException(404,'Master not found')
            if not c.execute('UPDATE master_contacts SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=? AND version=?',(*fields.values(),uid,body.version)).rowcount:raise HTTPException(409,'Master contact changed; refresh')
            audit(c,u['id'],'update','master_contact',uid,{'fields':list(fields)})
            return dict(c.execute('SELECT * FROM master_contacts WHERE id=?',(uid,)).fetchone())
    @app.post('/api/projects/{pid}/geocode')
    def geocode(pid:int,request:Request):
        global _LAST
        with db() as c:
            csrf(request,c);u=session(request,c);p=allowed_project(c,u,pid)
            if not p['address'].strip():raise HTTPException(422,'Project address required')
            address=p['address'];version=p['version'];query=building_query(p['city'],address);key=hashlib.sha256(('yandex:' if os.environ.get('COMPOZA_YANDEX_GEOCODER_KEY') else 'photon:').encode()+query.casefold().encode()).hexdigest()
            row=c.execute('SELECT * FROM geocode_cache WHERE query_hash=?',(key,)).fetchone()
            if row and not os.environ.get('COMPOZA_YANDEX_GEOCODER_KEY') and time.time()-row['at']<90*86400:return {'items':json.loads(row['result']),'project_version':version,'address':address,'cached':True}
        with _GATE:
            # Recheck shared cache after waiting; only one request per second.
            with db() as c:
                row=c.execute('SELECT * FROM geocode_cache WHERE query_hash=?',(key,)).fetchone()
                if row and not os.environ.get('COMPOZA_YANDEX_GEOCODER_KEY') and time.time()-row['at']<90*86400:return {'items':json.loads(row['result']),'project_version':version,'address':address,'cached':True}
            time.sleep(max(0,1.1-(time.monotonic()-_LAST)))
            try:items=provider(query)
            except Exception:raise HTTPException(503,'Geocoder unavailable; place point manually')
            finally:_LAST=time.monotonic()
            with db() as c:
                session(request,c);allowed_project(c,u,pid)
                if not os.environ.get('COMPOZA_YANDEX_GEOCODER_KEY'):c.execute('INSERT OR REPLACE INTO geocode_cache VALUES(?,?,?)',(key,json.dumps(items,ensure_ascii=False),int(time.time())))
        return {'items':items,'project_version':version,'address':address,'cached':False}

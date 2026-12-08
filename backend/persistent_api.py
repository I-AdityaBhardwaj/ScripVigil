"""Private local persistent surveillance endpoints."""
import os, json
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, Field
from database import initialize, connect, rows, now
from scanner import Scanner

ORIGINS={'http://127.0.0.1:5500','http://localhost:5500','http://127.0.0.1:5501','http://localhost:5501','http://127.0.0.1:8002','http://localhost:8002'}
def local(request:Request):
    if (os.getenv('SURVEILLANCE_LOCAL_ENABLED','').lower()!='true' or request.url.hostname not in {'127.0.0.1','localhost'} or not request.client or request.client.host not in {'127.0.0.1','::1'} or request.headers.get('origin') not in ORIGINS|{None} or request.headers.get('sec-fetch-site')=='cross-site'):
        raise HTTPException(403,'Persistent surveillance is enabled only for private local use.')
    if request.method!='GET' and request.headers.get('content-type','').split(';')[0]!='application/json':
        raise HTTPException(415,'JSON required')
class Schedule(BaseModel):
    enabled:bool
class Review(BaseModel):
    status:str
    note:str=Field(default='',max_length=2000)

def install(app, analyze):
    scanner=Scanner(analyze); router=APIRouter(prefix='/api/persistent',dependencies=[Depends(local)])
    @app.on_event('startup')
    def startup():
        if os.getenv('SURVEILLANCE_LOCAL_ENABLED','').lower()=='true':
            initialize(); cache=Path(__file__).parent/'data/security_directory.json'
            scanner.seed(json.loads(cache.read_text(encoding='utf-8'))['items'] if cache.exists() else [])
            scanner.launch()
    @app.on_event('shutdown')
    def shutdown(): scanner.shutdown()
    @router.get('/status')
    def status():
        scans=rows('SELECT * FROM scans ORDER BY id DESC LIMIT 10')
        latest=scans[0] if scans else None
        results=rows('SELECT r.*,s.name,s.sector FROM results r JOIN securities s USING(symbol) WHERE scan_id=? ORDER BY score DESC,symbol',(latest['id'],)) if latest else []
        return {'scan':latest,'results':results,'history':scans,'universe_size':len(__import__('scanner').UNIVERSE),'schedule_enabled':scanner.scheduling(),'alerts_open':rows("SELECT count(*) AS n FROM alerts WHERE status='Open'")[0]['n'],'last_completed':next(iter(rows("SELECT finished FROM scans WHERE status='Completed' AND EXISTS (SELECT 1 FROM results WHERE scan_id=scans.id AND score IS NOT NULL) ORDER BY id DESC LIMIT 1")),None),'database':'SQLite','model':'daily-z-volume-v1-20'}
    @router.post('/scan',status_code=202)
    def scan():
        id=scanner.start()
        if id is None: raise HTTPException(409,'A scan is already running')
        return {'scan_id':id}
    @router.post('/schedule')
    def schedule(body:Schedule):
        scanner.set_schedule(body.enabled);return {'enabled':body.enabled}
    @router.get('/alerts')
    def alerts():
        return rows('''SELECT a.*,s.name,s.sector,r.score,r.flags,r.provider FROM alerts a JOIN securities s USING(symbol) JOIN results r ON r.id=a.result_id ORDER BY a.id DESC LIMIT 200''')
    @router.get('/alerts/{alert_id}/reviews')
    def reviews(alert_id:int):return rows('SELECT * FROM reviews WHERE alert_id=? ORDER BY id DESC',(alert_id,))
    @router.post('/alerts/{alert_id}/review')
    def review(alert_id:int,body:Review):
        if body.status not in ('Open','Reviewed'):raise HTTPException(400,'Invalid status')
        with connect() as c:
            if not c.execute('SELECT 1 FROM alerts WHERE id=?',(alert_id,)).fetchone():raise HTTPException(404,'Alert not found')
            c.execute('UPDATE alerts SET status=? WHERE id=?',(body.status,alert_id));c.execute('INSERT INTO reviews(alert_id,created,status,note) VALUES(?,?,?,?)',(alert_id,now(),body.status,body.note))
        return {'status':body.status}
    app.include_router(router)
    return scanner

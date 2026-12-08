"""Local, opt-in headline intelligence. No article scraping or raw article bodies."""
import os, re, json, threading, unicodedata, hashlib, math
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from time import monotonic
import httpx
from database import connect, rows, now
from corporate_risk import assess, market_context
from persistent_api import local
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
IST=timezone(timedelta(hours=5,minutes=30))
MODEL='ProsusAI/finbert'
RISK=re.compile(r'\b(fraud|insolvency|default|auditor resign(?:s|ation|ed)?|regulatory investigation|bankruptcy|accounting irregularities)\b',re.I)

def normalize(s):
    return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',s).casefold()))

def alias(s):
    return re.sub(r'\s+(?:limited|ltd|private|pvt|inc|corporation|corp)\b','',normalize(s)).strip()

def company_index(items):
    companies={}; candidates={}
    for r in items:
        isin=str(r.get('isin') or '').upper(); name=r.get('company_name') or ''
        if not isin.startswith('INE') or len(isin)!=12 or r.get('exchange') not in ('NSE','BSE') or not name:continue
        c=companies.setdefault(isin,{'id':isin,'name':name,'listings':[]})
        listing=f"{r['exchange']}:{r.get('symbol','')}"
        if listing not in c['listings']:c['listings'].append(listing)
        a=alias(name)
        if len(a)>=5 and a not in ('india','national','international'):candidates.setdefault(a,set()).add(isin)
    companies['UNLISTED:BYJUS']={'id':'UNLISTED:BYJUS','name':"Think & Learn (BYJU'S)",'listings':[]}
    for a in ('byju s','byjus','think learn','think and learn'):candidates.setdefault(a,set()).add('UNLISTED:BYJUS')
    # Explicit aliases, only if the canonical listed identity exists.
    for a,isin in {'tcs':'INE467B01029','infosys':'INE009A01021','reliance industries':'INE002A01018','hdfc bank':'INE040A01034','tata capital':'INE976I01016','bajaj finance':'INE296A01024'}.items():
        if isin in companies:candidates.setdefault(a,set()).add(isin)
    return companies,{a:next(iter(ids)) for a,ids in candidates.items() if len(ids)==1}

def match(title,aliases):
    text=' '+normalize(title)+' '; found=set()
    # Longest matching phrase wins for overlapping aliases.
    for a in sorted(aliases,key=len,reverse=True):
        needle=' '+a+' '
        if needle in text:found.add(aliases[a]);text=text.replace(needle,' ')
    return found

def date_of(entry):
    t=entry.get('published_parsed')
    if t:
        try:return datetime(*t[:6],tzinfo=timezone.utc)
        except (ValueError,TypeError):pass
    raw=entry.get('published') or entry.get('published_at') or entry.get('pubDate')
    if not isinstance(raw,str):return None
    for parse in (lambda x:datetime.fromisoformat(x.replace('Z','+00:00')),parsedate_to_datetime,lambda x:datetime.strptime(x,'%d-%b-%Y').replace(tzinfo=IST),lambda x:datetime.strptime(x,'%d/%m/%Y').replace(tzinfo=IST)):
        try:
            d=parse(raw.strip())
            if d.tzinfo is not None:return d.astimezone(timezone.utc)
        except (ValueError,TypeError,OverflowError):pass
    return None

QUOTE_PAGE=re.compile(r'\bshare price today\b|\bstock price today\b|\bshare price nse\s*,?\s*bse\b',re.I)
FINANCIAL=re.compile(r'\b(shares?|stocks?|profit|loss|revenue|earnings|results|bank|funds?|debt|debentures?|investment|investors?|acquisition|merger|dividend|default|fraud|insolvency|crisis|bankruptcy|market|business|finance|financial|contract|orders?|regulat\w+|ipo|stake|growth|capital|sales|guidance|rating|outlook|auditor|resigns?|penalty)\b',re.I)
def relevant(title):return not QUOTE_PAGE.search(title) and bool(FINANCIAL.search(title))

def entity_matches(entities,companies):
    index={}
    for i,c in companies.items():
        for listing in c['listings']:
            ex,symbol=listing.split(':',1);index.setdefault((ex,symbol.upper()),set()).add(i)
    ids=set()
    for e in entities or []:
        if not isinstance(e,dict) or str(e.get('country','')).lower()!='in':continue
        symbol=str(e.get('symbol','')).upper();ex=str(e.get('exchange','')).upper()
        ex={'XNSE':'NSE','XBOM':'BSE','NSI':'NSE','BOM':'BSE'}.get(ex,ex)
        if symbol.endswith('.NS'):symbol=symbol[:-3];ex=ex or 'NSE'
        elif symbol.endswith('.BO'):symbol=symbol[:-3];ex=ex or 'BSE'
        found=index.get((ex,symbol),set())
        if len(found)==1:ids.update(found)
    return ids

def positivity(probs):return round(50*(1+probs['positive']-probs['negative']),2)

def init_news():
    with connect() as c:c.executescript('''
    CREATE TABLE IF NOT EXISTS ni_companies(id TEXT PRIMARY KEY,name TEXT NOT NULL,listings TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS ni_articles(id INTEGER PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL UNIQUE, fingerprint TEXT UNIQUE NOT NULL, source TEXT NOT NULL,published TEXT NOT NULL,day TEXT NOT NULL, risk TEXT);
    CREATE TABLE IF NOT EXISTS ni_matches(article_id INTEGER REFERENCES ni_articles(id),company_id TEXT REFERENCES ni_companies(id),PRIMARY KEY(article_id,company_id));
    CREATE TABLE IF NOT EXISTS ni_predictions(article_id INTEGER REFERENCES ni_articles(id),model TEXT,score REAL,probabilities TEXT,PRIMARY KEY(article_id,model));
    CREATE TABLE IF NOT EXISTS ni_daily(company_id TEXT REFERENCES ni_companies(id),day TEXT,model TEXT,score REAL,article_count INTEGER,PRIMARY KEY(company_id,day,model));
    CREATE TABLE IF NOT EXISTS ni_runs(id INTEGER PRIMARY KEY,started TEXT,finished TEXT,status TEXT,details TEXT);
    CREATE TABLE IF NOT EXISTS ni_quota(day TEXT PRIMARY KEY, used INTEGER NOT NULL);
    UPDATE ni_runs SET status='Interrupted' WHERE status='Running';
    ''')
    with connect() as c:
        if 'date_basis' not in {r[1] for r in c.execute('PRAGMA table_info(ni_articles)')}:
            c.execute("ALTER TABLE ni_articles ADD COLUMN date_basis TEXT NOT NULL DEFAULT 'publication'")
        c.execute('CREATE INDEX IF NOT EXISTS ni_matches_company ON ni_matches(company_id,article_id)')
        c.execute('CREATE INDEX IF NOT EXISTS ni_articles_day ON ni_articles(day,date_basis)')
        c.execute("UPDATE ni_articles SET date_basis='discovery' WHERE source='api.gdeltproject.org'")
        c.execute("DELETE FROM ni_daily")
        c.execute("INSERT INTO ni_daily SELECT m.company_id,a.day,p.model,round(avg(p.score),2),count(*) FROM ni_articles a JOIN ni_matches m ON m.article_id=a.id JOIN ni_predictions p ON p.article_id=a.id WHERE a.date_basis='publication' GROUP BY m.company_id,a.day,p.model")

def save_article(title,url,source,published,ids,probs,date_basis="publication"):
    if source=="api.gdeltproject.org":date_basis="discovery"
    if not ids:return
    day=published.astimezone(IST).date().isoformat(); fingerprint=hashlib.sha256((day+' '+normalize(title)).encode()).hexdigest()
    with connect() as c:
        c.execute('INSERT OR IGNORE INTO ni_articles(title,url,fingerprint,source,published,day,risk,date_basis) VALUES(?,?,?,?,?,?,?,?)',(title,url,fingerprint,source,published.isoformat(),day,', '.join(sorted(set(x.lower() for x in RISK.findall(title)))),date_basis))
        a,day=c.execute('SELECT id,day FROM ni_articles WHERE url=? OR fingerprint=? ORDER BY (url=?) DESC LIMIT 1',(url,fingerprint,url)).fetchone()
        # Upgrade discovery metadata when the same article has a publisher date.
        if date_basis=='publication':
            c.execute("UPDATE ni_articles SET published=?,day=?,date_basis='publication',source=? WHERE id=? AND url=? AND date_basis='discovery'",(published.isoformat(),published.astimezone(IST).date().isoformat(),source,a,url))
        day=c.execute('SELECT day FROM ni_articles WHERE id=?',(a,)).fetchone()[0]
        for i in ids:c.execute('INSERT OR IGNORE INTO ni_matches VALUES(?,?)',(a,i))
        # Multi-company headlines are not scored: overall sentiment may not apply to each company.
        if probs is not None and c.execute('SELECT count(*) FROM ni_matches WHERE article_id=?',(a,)).fetchone()[0]==1:
            c.execute('INSERT OR REPLACE INTO ni_predictions VALUES(?,?,?,?)',(a,MODEL,positivity(probs),json.dumps(probs)))
        elif c.execute('SELECT count(*) FROM ni_matches WHERE article_id=?',(a,)).fetchone()[0]!=1:c.execute('DELETE FROM ni_predictions WHERE article_id=? AND model=?',(a,MODEL))
        c.execute('DELETE FROM ni_daily WHERE day=? AND model=?',(day,MODEL))
        c.execute('''INSERT INTO ni_daily SELECT m.company_id,a.day,p.model,round(avg(p.score),2),count(*) FROM ni_articles a JOIN ni_matches m ON m.article_id=a.id JOIN ni_predictions p ON p.article_id=a.id WHERE a.day=? AND p.model=? AND a.date_basis='publication' GROUP BY m.company_id,a.day,p.model''',(day,MODEL))

class NewsEngine:
    def __init__(self):self.lock=threading.Lock();self.stop=threading.Event();self.worker=None;self.scheduler=None;self.model=None;self.model_status='Not loaded in backend';self.model_test=None
    def configured(self):
        feeds=[x.strip() for x in os.getenv('NEWS_FEEDS','').split(',') if x.strip()][:8]
        if os.getenv('NEWS_GDELT_ENABLED','').lower()=='true':
            query='(stock OR shares OR earnings OR company OR bank) sourcecountry:india sourcelang:english'
            feeds.append('https://api.gdeltproject.org/api/v2/doc/doc?'+urlencode({'query':query,'mode':'artlist','format':'rss','timespan':'7d','maxrecords':100,'sort':'datedesc'}))
        if os.getenv('NEWS_MARKETAUX_TOKEN','').strip():feeds.append('https://api.marketaux.com/v1/news/all')
        return feeds
    def seed(self):
        path=Path(__file__).parent/'data/security_directory.json'; items=json.loads(path.read_text(encoding='utf-8'))['items'];self.companies,self.aliases=company_index(items)
        with connect() as c:c.executemany('INSERT INTO ni_companies VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,listings=excluded.listings',[(i,v['name'],json.dumps(v['listings'])) for i,v in self.companies.items()])
    def start(self,company_id=None,model_test=False):
        with self.lock:
            if self.stop.is_set() or (self.worker and self.worker.is_alive()):return None
            if not model_test and not self.configured():raise HTTPException(400,'Configure permitted NEWS_FEEDS in backend/.env and restart.')
            with connect() as c:i=c.execute("INSERT INTO ni_runs(started,status) VALUES(?,'Running')",(now(),)).lastrowid
            self.worker=threading.Thread(target=self.run,args=(i,company_id,model_test),daemon=True);self.worker.start();return i
    def classify(self,title):
        if self.model is None:
            from transformers import pipeline
            self.model=pipeline('text-classification',model=MODEL,device=-1,trust_remote_code=False)
        out=self.model(title,top_k=None,truncation=True)
        if out and isinstance(out[0],list):out=out[0]
        p={x['label'].lower():float(x['score']) for x in out}
        if set(p)!= {'positive','negative','neutral'} or not all(math.isfinite(x) and 0<=x<=1 for x in p.values()) or abs(sum(p.values())-1)>.01:raise ValueError('Unexpected model labels')
        self.model_status='Ready';return p
    def quota(self):
        # Conservative rolling-by-UTC-day cap for requests made by this application only.
        day=datetime.now(timezone.utc).date().isoformat()
        with connect() as c:
            c.execute('INSERT OR IGNORE INTO ni_quota VALUES(?,0)',(day,))
            if c.execute('UPDATE ni_quota SET used=used+1 WHERE day=? AND used<50',(day,)).rowcount!=1:raise RuntimeError('Local Marketaux daily request cap reached')
    def fetch(self,url,params=None):
        source=urlsplit(url).hostname
        for attempt in range(2 if source=='api.gdeltproject.org' else 1):
            try:
                if source=='api.marketaux.com':self.quota()
                with httpx.Client(timeout=httpx.Timeout(35,connect=15),follow_redirects=False) as client:
                    with client.stream('GET',url,params=params,headers={'User-Agent':'ScripVigil academic local reader/2.0'}) as r:
                        r.raise_for_status();buf=bytearray()
                        for chunk in r.iter_bytes():
                            buf.extend(chunk)
                            if len(buf)>2_000_000:raise ValueError('Feed exceeds size limit')
                return bytes(buf)
            except (httpx.ConnectTimeout,httpx.ReadTimeout,httpx.ConnectError):
                if attempt or source!='api.gdeltproject.org' or self.stop.wait(5):raise
    def run(self,i,company_id=None,model_test=False):
        detail={'target_company':company_id,'matched':0,'scored':0,'sources':[],'model_error':None,'downloaded':0,'valid':0,'unmatched':0,'invalid':0,'filtered':0};status='Completed'
        try:
            if model_test:
                self.model_test=self.classify('Example only: a company reports strong quarterly profit growth.');detail['test']=self.model_test;detail['model_test']=True
                return
            import feedparser
            if not company_id:
                for old in rows("SELECT a.*,m.company_id FROM ni_articles a JOIN ni_matches m ON m.article_id=a.id WHERE a.date_basis='discovery' AND NOT EXISTS(SELECT 1 FROM ni_predictions p WHERE p.article_id=a.id AND p.model=?) AND (SELECT count(*) FROM ni_matches mm WHERE mm.article_id=a.id)=1 ORDER BY a.id DESC LIMIT 100",(MODEL,)):
                    if self.stop.is_set():break
                    if not relevant(old['title']) or match(old['title'],self.aliases)!={old['company_id']}:continue
                    try:save_article(old['title'],old['url'],old['source'],datetime.fromisoformat(old['published']),{old['company_id']},self.classify(old['title']))
                    except Exception as e:detail['model_error']=type(e).__name__;self.model_status='Error: '+type(e).__name__;break
                    else:detail['rescored_existing']=detail.get('rescored_existing',0)+1
            from scanner import UNIVERSE
            for url in self.configured():
                if self.stop.is_set():status='Interrupted';break
                source=urlsplit(url).hostname or 'invalid'; info={'source':source,'matched':0,'downloaded':0,'valid':0,'unmatched':0,'invalid':0,'scored':0,'filtered':0,'rejections':{}};detail['sources'].append(info)
                def count(key):info[key]+=1;detail[key]+=1
                def reject(reason):count('invalid');info['rejections'][reason]=info['rejections'].get(reason,0)+1
                try:
                    if urlsplit(url).scheme!='https':raise ValueError('HTTPS feeds only')
                    if source=='api.marketaux.com':
                        if company_id:
                            symbols=[x.split(':',1)[1] for x in self.companies[company_id]['listings']];groups=[symbols] if symbols else [[]]
                        else:
                            symbols=[x[0] for x in UNIVERSE];groups=[symbols[j:j+10] for j in range(0,len(symbols),10)]
                        entries=[]
                        for group in groups:
                            if self.stop.is_set():break
                            params={'api_token':os.getenv('NEWS_MARKETAUX_TOKEN'),'countries':'in','language':'en','limit':3,'must_have_entities':'true','published_after':(datetime.now(timezone.utc)-timedelta(days=7)).strftime('%Y-%m-%d')}
                            if group:params['symbols']=','.join(group)
                            elif company_id:params['search']='BYJUS'
                            try:raw=json.loads(self.fetch(url,params))
                            except httpx.HTTPStatusError as e:
                                info['error']='HTTP '+str(e.response.status_code);status='Partial';break
                            except Exception as e:info['error']=type(e).__name__;status='Partial';break
                            for a in raw.get('data',[]):entries.append({'title':a.get('title'),'link':a.get('url'),'published_at':a.get('published_at'),'entities':a.get('entities',[])})
                    elif company_id:
                        info['note']='Skipped for targeted search';continue
                    else:entries=feedparser.parse(self.fetch(url)).entries[:100]
                    for entry in entries:
                        if self.stop.is_set():status='Interrupted';break
                        count('downloaded');title=str(entry.get('title') or '').strip()[:1000];link=str(entry.get('link') or '');published=date_of(entry)
                        if not title:reject('Missing headline');continue
                        if urlsplit(link).scheme not in ('http','https') or not urlsplit(link).hostname:reject('Invalid link');continue
                        if not published:reject('Missing or unsupported publication date');continue
                        if published>datetime.now(timezone.utc)+timedelta(minutes=5):reject('Future timestamp');continue
                        count('valid')
                        if not relevant(title):count('filtered');continue
                        title_ids=match(title,self.aliases);meta_ids=entity_matches(entry.get('entities'),self.companies)
                        # Exact uppercase ticker mentions confirmed by Indian provider metadata.
                        for cid in meta_ids:
                            for listing in self.companies[cid]['listings']:
                                ticker=listing.split(':',1)[1]
                                if len(ticker)>=3 and re.search(r'(?<!\w)'+re.escape(ticker)+r'(?!\w)',title):title_ids.add(cid)
                        ids=title_ids|meta_ids
                        if not ids or (company_id and company_id not in ids):count('unmatched');continue
                        # Metadata-only matches are evidence, but headline sentiment is not necessarily about that entity.
                        probs=None
                        if len(ids)==1 and title_ids==ids and not detail['model_error']:
                            try:probs=self.classify(title)
                            except Exception as e:self.model_status='Error: '+type(e).__name__;detail['model_error']=self.model_status
                        save_article(title,link,source,published,ids,probs);count('matched')
                        if probs is not None:count('scored')
                    if not entries and not info.get('error'):info['note']='No returned entries'
                except Exception as e:info['error']='HTTP '+str(e.response.status_code) if isinstance(e,httpx.HTTPStatusError) else type(e).__name__;status='Partial'
            if self.stop.is_set():status='Interrupted'
            elif detail['model_error'] and status=='Completed':status='Partial'
        except Exception as e:
            status='Failed';detail['error']=type(e).__name__
            if model_test:self.model_status='Error: '+type(e).__name__;detail['model_test']=True
        finally:
            with connect() as c:c.execute('UPDATE ni_runs SET finished=?,status=?,details=? WHERE id=?',(now(),status,json.dumps(detail),i))
    def schedule(self):
        while not self.stop.wait(60):
            if os.getenv('NEWS_DAILY_ENABLED','').lower()!='true' or not self.configured():continue
            today=datetime.now(IST).date();last=rows("SELECT started FROM ni_runs WHERE details IS NULL OR (coalesce(json_extract(details,'$.model_test'),0)=0 AND json_extract(details,'$.target_company') IS NULL) ORDER BY id DESC LIMIT 1")
            if datetime.now(IST).hour>=18 and (not last or datetime.fromisoformat(last[0]['started']).astimezone(IST).date()!=today):
                try:self.start()
                except Exception:pass

def install(app):
    engine=NewsEngine();router=APIRouter(prefix='/api/news',dependencies=[Depends(local)])
    @app.on_event('startup')
    def startup():
        if os.getenv('SURVEILLANCE_LOCAL_ENABLED','').lower()=='true':
            init_news();engine.seed();engine.scheduler=threading.Thread(target=engine.schedule,daemon=True);engine.scheduler.start()
    @app.on_event('shutdown')
    def shutdown():engine.stop.set()
    @router.post('/scan',status_code=202)
    def scan(company_id:str|None=None):
        if company_id and company_id not in engine.companies:raise HTTPException(404,'Unknown company')
        if company_id and not os.getenv('NEWS_MARKETAUX_TOKEN','').strip():raise HTTPException(400,'Marketaux token required for targeted search')
        i=engine.start(company_id)
        if i is None:raise HTTPException(409,'News scan already running')
        return {'run_id':i}
    @router.post('/model-test',status_code=202)
    def model_test():
        i=engine.start(model_test=True)
        if i is None:raise HTTPException(409,'News worker busy')
        return {'run_id':i}
    @router.get('/status')
    def status():return {'universe':rows('SELECT count(*) n FROM ni_companies')[0]['n'],'feeds':[urlsplit(x).hostname for x in engine.configured()],'daily_enabled':os.getenv('NEWS_DAILY_ENABLED','').lower()=='true','run':next(iter(rows('SELECT * FROM ni_runs ORDER BY id DESC LIMIT 1')),None),'model':MODEL,'model_status':engine.model_status,'model_test':engine.model_test,'marketaux_used':next(iter(rows('SELECT used FROM ni_quota WHERE day=?',(datetime.now(timezone.utc).date().isoformat(),))),{}).get('used',0)}
    def bounds(day,days):
        try: end=datetime.strptime(day,'%Y-%m-%d').date() if day else datetime.now(IST).date()
        except ValueError:raise HTTPException(400,'Invalid date')
        return (end-timedelta(days=max(1,min(30,days))-1)).isoformat(),end.isoformat()
    def enrich(items):
        for a in items:
            ids={x['company_id'] for x in rows('SELECT company_id FROM ni_matches WHERE article_id=?',(a['id'],))}
            title_ids=match(a['title'],getattr(engine,'aliases',{}))
            ok=relevant(a['title'])
            a['assessment']=assess(a,ids,title_ids,ok)
            a['score_reason']=None if a['score'] is not None else ('Generic quote page' if QUOTE_PAGE.search(a['title']) else 'Outside financial relevance filter' if not ok else 'Multiple company matches' if len(ids)>1 else 'Headline attribution not confirmed' if title_ids!=ids else 'No stored model prediction; run collection again')
        return items
    @router.get('/risk')
    def risk(company_id:str='',day:str='',days:int=30):
        lo,hi=bounds(day,days)
        items=enrich(rows("""SELECT DISTINCT a.id,a.title,a.url,a.source,a.published,a.day,a.date_basis,p.score,p.probabilities FROM ni_articles a JOIN ni_matches m ON m.article_id=a.id LEFT JOIN ni_predictions p ON p.article_id=a.id AND p.model=? WHERE a.day BETWEEN ? AND ? AND (?='' OR m.company_id=?) ORDER BY a.published DESC LIMIT 300""",(MODEL,lo,hi,company_id,company_id)))
        for a in items:
            a['companies']=rows('SELECT c.id,c.name FROM ni_companies c JOIN ni_matches m ON m.company_id=c.id WHERE m.article_id=?',(a['id'],))
        return {'items':[a for a in items if a['assessment']['events']], 'examined':len(items),'market':market_context(company_id) if company_id else [],'notice':'Latest saved daily market screen is context only, not an event-aligned correlation. Discovery dates are not publication dates.'}
    @router.get('/companies')
    def companies(q:str='',day:str='',days:int=1,limit:int=100,offset:int=0,sentiment:str='all'):
        lo,hi=bounds(day,days);limit=max(1,min(200,limit));offset=max(0,offset)
        condition={'positive':'chosen_score>=65','negative':'chosen_score<40','neutral':'chosen_score>=40 AND chosen_score<65','scored':'chosen_score IS NOT NULL','all':'1'}.get(sentiment,'1')
        return {'day':hi,'items':rows('''SELECT *,coalesce(score,discovery_score) chosen_score FROM (SELECT c.*,d.score,d.article_count,(SELECT avg(p.score) FROM ni_matches m JOIN ni_articles a ON a.id=m.article_id JOIN ni_predictions p ON p.article_id=a.id WHERE m.company_id=c.id AND a.date_basis='discovery' AND a.day BETWEEN ? AND ? AND p.model=?) discovery_score,(SELECT count(*) FROM ni_matches m JOIN ni_articles a ON a.id=m.article_id WHERE m.company_id=c.id AND a.day BETWEEN ? AND ?) matched FROM ni_companies c LEFT JOIN (SELECT company_id, sum(score*article_count)/sum(article_count) score,sum(article_count) article_count FROM ni_daily WHERE day BETWEEN ? AND ? AND model=? GROUP BY company_id) d ON d.company_id=c.id WHERE c.name LIKE ? OR c.listings LIKE ?  ) WHERE '''+condition+''' ORDER BY chosen_score IS NULL, matched DESC,chosen_score ASC,name LIMIT ? OFFSET ?''',(lo,hi,MODEL,lo,hi,lo,hi,MODEL,'%'+q+'%','%'+q+'%',limit,offset))}
    @router.get('/sectors')
    def sectors(day:str='',days:int=7):
        lo,hi=bounds(day,days)
        return rows("""SELECT sector,date_basis,round(avg(company_score),2) score,count(*) companies FROM (
            SELECT s.sector,a.date_basis,m.company_id,avg(p.score) company_score FROM securities s JOIN ni_matches m ON m.company_id=s.isin JOIN ni_articles a ON a.id=m.article_id JOIN ni_predictions p ON p.article_id=a.id WHERE a.day BETWEEN ? AND ? AND p.model=? GROUP BY s.sector,a.date_basis,m.company_id
            ) GROUP BY sector,date_basis ORDER BY sector,date_basis""",(lo,hi,MODEL))
    @router.get('/articles')
    def articles(company_id:str,day:str='',days:int=1):
        lo,hi=bounds(day,days);return enrich(rows('''SELECT a.id,a.title,a.url,a.source,a.published,a.date_basis,a.risk,p.score,p.probabilities FROM ni_articles a JOIN ni_matches m ON m.article_id=a.id LEFT JOIN ni_predictions p ON p.article_id=a.id AND p.model=? WHERE m.company_id=? AND a.day BETWEEN ? AND ? ORDER BY a.published DESC LIMIT 100''',(MODEL,company_id,lo,hi)))
    @router.get('/latest')
    def latest():return enrich(rows('''SELECT a.id,a.title,a.url,a.source,a.published,a.date_basis,a.risk,p.score,p.probabilities FROM ni_articles a LEFT JOIN ni_predictions p ON p.article_id=a.id AND p.model=? ORDER BY a.published DESC LIMIT 30''',(MODEL,)))
    @router.get('/history')
    def history(company_id:str):return rows("SELECT day,score,article_count,'publication' date_basis FROM ni_daily WHERE company_id=? AND model=? UNION ALL SELECT a.day,round(avg(p.score),2),count(*),'discovery' FROM ni_articles a JOIN ni_matches m ON m.article_id=a.id JOIN ni_predictions p ON p.article_id=a.id WHERE m.company_id=? AND p.model=? AND a.date_basis='discovery' GROUP BY a.day ORDER BY day DESC LIMIT 180",(company_id,MODEL,company_id,MODEL))
    app.include_router(router)

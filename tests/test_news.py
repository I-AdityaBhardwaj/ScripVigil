import sys, tempfile, unittest
from pathlib import Path
from datetime import datetime, timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import database as db
from news_intelligence import company_index,match,init_news,save_article,positivity,MODEL
class NewsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.old=db.DB;db.DB=Path(self.temp.name)/'test.db';init_news()
        self.c,self.a=company_index([{'isin':'INE467B01029','company_name':'Tata Consultancy Services Limited','exchange':x,'symbol':'TCS'} for x in ['NSE','BSE']])
        import json
        with db.connect() as c:c.executemany('INSERT INTO ni_companies VALUES(?,?,?)',[(i,v['name'],json.dumps(v['listings'])) for i,v in self.c.items()])
    def tearDown(self):db.DB=self.old;self.temp.cleanup()
    def test_match(self):
        self.assertEqual(match('TCS profit rises',self.a),{'INE467B01029'});self.assertEqual(len(self.c['INE467B01029']['listings']),2);self.assertFalse(match('ETCS rises',self.a));self.assertEqual(match("BYJU'S faces insolvency",self.a),{'UNLISTED:BYJUS'})
    def test_score(self):
        self.assertEqual(positivity({'positive':.8,'negative':.1,'neutral':.1}),85)
    def test_duplicate_and_missing(self):
        d=datetime(2026,12,5,tzinfo=timezone.utc);ids={'INE467B01029'};p={'positive':.8,'negative':.1,'neutral':.1}
        for url,pr in [('https://example.com/a',p),('https://example.com/b',p),('https://example.com/a',None)]:save_article('TCS profit rises',url,'example.com',d,ids,pr)
        self.assertEqual(db.rows('SELECT score,article_count FROM ni_daily'),[{'score':85,'article_count':1}])
    def test_multi(self):
        save_article('TCS and BYJUS', 'https://example.com/c','example.com',datetime.now(timezone.utc),set(self.c),{'positive':.8,'negative':.1,'neutral':.1});self.assertFalse(db.rows('SELECT * FROM ni_daily'))
if __name__=='__main__':unittest.main()

class V2Tests(NewsTests):
    def test_discovery_separation(self):
        d=datetime(2026,12,5,tzinfo=timezone.utc);p={'positive':.8,'negative':.1,'neutral':.1};ids={'INE467B01029'}
        save_article('TCS profit rises','https://example.com/g','api.gdeltproject.org',d,ids,p)
        self.assertFalse(db.rows('SELECT * FROM ni_daily'))
        self.assertEqual(db.rows('SELECT score FROM ni_predictions'),[{'score':85}])
        init_news()
        self.assertFalse(db.rows('SELECT * FROM ni_daily'))
        save_article('TCS profit rises','https://example.com/g','api.marketaux.com',d,ids,p)
        self.assertEqual(db.rows('SELECT score FROM ni_daily'),[{'score':85}])
    def test_entities_dates_filter(self):
        from news_intelligence import entity_matches,date_of,relevant
        self.assertEqual(entity_matches([{'symbol':'TCS.NS','exchange':'NSE','country':'in'}],self.c),{'INE467B01029'})
        self.assertFalse(entity_matches([{'symbol':'TCS','exchange':'NSE','country':'us'}],self.c))
        self.assertIsNotNone(date_of({'published':'Fri, 04 Dec 2026 12:00:00 GMT'}))
        self.assertFalse(relevant('TCS Share Price Today'))
        self.assertTrue(relevant('TCS reports profit growth'))
    def test_api(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from news_intelligence import install,local
        app=FastAPI();install(app);app.dependency_overrides[local]=lambda:None
        db.initialize()
        save_article('TCS profit rises','https://example.com/g','api.gdeltproject.org',datetime(2026,12,5,tzinfo=timezone.utc),{'INE467B01029'},{'positive':.8,'negative':.1,'neutral':.1})
        client=TestClient(app)
        result=client.get('/api/news/companies',params={'q':'TCS','day':'2026-12-05'}).json()['items'][0]
        self.assertEqual(result['discovery_score'],85);self.assertIsNone(result['score'])
        self.assertEqual(client.get('/api/news/history',params={'company_id':'INE467B01029'}).json()[0]['date_basis'],'discovery')
        self.assertEqual(client.get('/api/news/sectors').status_code,200)

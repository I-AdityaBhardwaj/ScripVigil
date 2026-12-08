import unittest,sys,tempfile,json
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import database as db
from corporate_risk import events,assess,market_context
from news_intelligence import init_news,save_article,install,local
from fastapi import FastAPI
from fastapi.testclient import TestClient
class RiskTests(unittest.TestCase):
 def test_rules(self):
  self.assertEqual(events('SpiceJet financial crisis deepens')[0]['priority'],'High')
  self.assertEqual(events('Company raises funds via debentures')[0]['priority'],'Context')
  self.assertFalse(events('Company opens office'))
  self.assertEqual(assess({'title':'fraud allegations'}, {'a','b'},{'a'},True)['attribution'],'uncertain')
  self.assertFalse(assess({'title':'financial crisis'},{'a'},{'a'},False)['events'])
 def test_endpoint(self):
  with tempfile.TemporaryDirectory() as tmp:
   old=db.DB;db.DB=Path(tmp)/'test.db'
   try:
    db.initialize();init_news()
    with db.connect() as c:c.execute('INSERT INTO ni_companies VALUES(?,?,?)',('a','Example','[]'))
    save_article('Example financial crisis','https://example.org/a','api.gdeltproject.org',datetime(2026,12,5,tzinfo=timezone.utc),{'a'},{'positive':.049,'negative':.044,'neutral':.907})
    app=FastAPI();install(app);app.dependency_overrides[local]=lambda:None
    d=TestClient(app).get('/api/news/risk',params={'company_id':'a','day':'2026-12-06'}).json()
    self.assertEqual(d['items'][0]['assessment']['events'][0]['priority'],'High');self.assertEqual(d['items'][0]['score'],50.25);self.assertEqual(d['market'],[])
   finally:db.DB=old

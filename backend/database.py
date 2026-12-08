"""Local SQLite store; no raw market candles or news bodies are persisted."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
import json

DB = Path(__file__).resolve().parent / 'data' / 'scripvigil.db'

def now():
    return datetime.now(timezone.utc).isoformat()

@contextmanager
def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c: yield c
    finally: c.close()

def initialize():
    with connect() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS securities(symbol TEXT PRIMARY KEY, exchange TEXT NOT NULL, name TEXT NOT NULL, sector TEXT NOT NULL, isin TEXT);
        CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY, started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL, total INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, scan_id INTEGER NOT NULL REFERENCES scans(id), symbol TEXT NOT NULL REFERENCES securities(symbol), as_of TEXT, provider TEXT, score INTEGER, classification TEXT NOT NULL, z REAL, volume_ratio REAL, flags TEXT, error TEXT, UNIQUE(scan_id,symbol));
        CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, symbol TEXT NOT NULL REFERENCES securities(symbol), as_of TEXT NOT NULL, model TEXT NOT NULL, result_id INTEGER NOT NULL REFERENCES results(id), severity TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Open', UNIQUE(symbol,as_of,model));
        CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, alert_id INTEGER NOT NULL REFERENCES alerts(id), created TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS news(id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL UNIQUE, published TEXT, title TEXT);
        CREATE TABLE IF NOT EXISTS news_companies(news_id INTEGER REFERENCES news(id), symbol TEXT REFERENCES securities(symbol), PRIMARY KEY(news_id,symbol));
        CREATE TABLE IF NOT EXISTS corporate_events(id INTEGER PRIMARY KEY, symbol TEXT REFERENCES securities(symbol), event_at TEXT, category TEXT, source_url TEXT, description TEXT);
        CREATE TABLE IF NOT EXISTS daily_sentiment(symbol TEXT REFERENCES securities(symbol), day TEXT, score REAL, article_count INTEGER, model TEXT, PRIMARY KEY(symbol,day,model));
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS results_scan ON results(scan_id);
        ''')
        c.execute("UPDATE scans SET status='Interrupted',finished=? WHERE status='Running'",(now(),))

def record(scan_id,symbol,data=None,error=None):
    a=data or {}; classification=a.get('classification','Unavailable') if not error else 'Unavailable'
    with connect() as c:
        cur=c.execute('INSERT INTO results(scan_id,symbol,as_of,provider,score,classification,z,volume_ratio,flags,error) VALUES(?,?,?,?,?,?,?,?,?,?)', (scan_id,symbol,a.get('as_of'),a.get('provider'),a.get('anomaly_score'),classification,a.get('return_z_score'),a.get('volume_ratio'),json.dumps(a.get('surveillance_flags',[])),error))
        if classification in ('Watch','High') and a.get('as_of') and a.get('anomaly_score') is not None:
            c.execute('''INSERT INTO alerts(symbol,as_of,model,result_id,severity) VALUES(?,?,?,?,?) ON CONFLICT(symbol,as_of,model) DO UPDATE SET result_id=excluded.result_id,severity=excluded.severity''',(symbol,a['as_of'],'daily-z-volume-v1-20',cur.lastrowid,classification))

def rows(sql,args=()):
    with connect() as c: return [dict(r) for r in c.execute(sql,args)]

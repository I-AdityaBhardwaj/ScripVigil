"""Single-process, rate-spaced backend scanner. Opt-in local scheduler."""
import threading
import time
from datetime import datetime, timedelta, timezone
from database import connect, now, record, rows

# Curated starting universe; sector labels are broad project classifications.
GROUPS={
 'IT':'TCS INFY WIPRO HCLTECH TECHM LTM',
 'Banking':'HDFCBANK ICICIBANK SBIN AXISBANK KOTAKBANK INDUSINDBK',
 'Finance':'BAJFINANCE BAJAJFINSV SHRIRAMFIN CHOLAFIN',
 'Energy':'RELIANCE ONGC BPCL IOC NTPC POWERGRID',
 'Auto':'MARUTI M&M TMPV EICHERMOT BAJAJ-AUTO HEROMOTOCO',
 'Pharma':'SUNPHARMA CIPLA DRREDDY DIVISLAB APOLLOHOSP',
 'Consumer':'ITC HINDUNILVR NESTLEIND BRITANNIA TATACONSUM',
 'Metals':'TATASTEEL JSWSTEEL HINDALCO COALINDIA',
 'Infrastructure':'LT ULTRACEMCO GRASIM ADANIPORTS',
 'Telecom':'BHARTIARTL', 'Insurance':'SBILIFE HDFCLIFE', 'Retail':'TRENT'}
UNIVERSE=[(s,sector) for sector,symbols in GROUPS.items() for s in symbols.split()]

class Scanner:
    def __init__(self, analyze):
        self.analyze=analyze; self.lock=threading.Lock(); self.stop=threading.Event(); self.worker=None; self.scheduler=None
    def seed(self,items):
        by={r['symbol']:r for r in items if r.get('exchange')=='NSE'}
        with connect() as c:
            for symbol,sector in UNIVERSE:
                item=by.get(symbol,{})
                c.execute('INSERT OR REPLACE INTO securities VALUES(?,?,?,?,?)',(symbol,'NSE',item.get('company_name') or symbol,sector,item.get('isin'))) if not c.execute('SELECT 1 FROM securities WHERE symbol=?',(symbol,)).fetchone() else None
    def start(self):
        with self.lock:
            if self.stop.is_set(): raise RuntimeError('Scanner is shutting down')
            if self.worker and self.worker.is_alive(): return None
            with connect() as c:
                scan_id=c.execute("INSERT INTO scans(started,status,total) VALUES(?,'Running',?)",(now(),len(UNIVERSE))).lastrowid
            self.worker=threading.Thread(target=self.run,args=(scan_id,),daemon=True);self.worker.start();return scan_id
    def run(self,scan_id):
        status='Completed'
        try:
            for symbol,_ in UNIVERSE:
                if self.stop.is_set(): status='Interrupted';break
                try: a=self.analyze(symbol,'NSE',20)
                except Exception as e: record(scan_id,symbol,error=f'{type(e).__name__}: historical analysis unavailable')
                else: record(scan_id,symbol,a)
                if self.stop.wait(1): status='Interrupted';break
        except Exception: status='Failed'
        finally:
            with connect() as c: c.execute('UPDATE scans SET finished=?,status=? WHERE id=?',(now(),status,scan_id))
    def scheduling(self):
        return bool(rows("SELECT value FROM settings WHERE key='daily_scan' AND value='true'"))
    def set_schedule(self,enabled):
        with connect() as c: c.execute("INSERT INTO settings VALUES('daily_scan',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",('true' if enabled else 'false',))
    def schedule_loop(self):
        ist=timezone(timedelta(hours=5,minutes=30))
        while not self.stop.wait(30):
            try:
                local=datetime.now(ist); day=local.date().isoformat()
                # Daily completed-session screening at 06:00 IST or later, weekdays only.
                if self.scheduling() and local.weekday()<5 and local.hour>=6:
                    last=rows("SELECT value FROM settings WHERE key='last_scheduled_day'")
                    if not last or last[0]['value']!=day:
                        if self.start() is not None:
                            with connect() as c:c.execute("INSERT INTO settings VALUES('last_scheduled_day',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(day,))
            except Exception:
                import logging;logging.exception('ScripVigil scheduler error')
    def launch(self):
        self.scheduler=threading.Thread(target=self.schedule_loop,daemon=True);self.scheduler.start()
    def shutdown(self): self.stop.set()

"""Optional local synchronization of Upstox's official beginning-of-day files."""
import gzip, json, re
from pathlib import Path
from datetime import datetime, timezone
import httpx

PATH = Path(__file__).resolve().parent / 'data' / 'upstox_master.json'


def refresh():
    records = []
    for exchange in ('NSE','BSE'):
        url = f'https://assets.upstox.com/market-quote/instruments/exchange/{exchange}.json.gz'
        response = httpx.get(url, timeout=45, follow_redirects=True)
        response.raise_for_status()
        raw = response.content
        rows = json.loads(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
        selected = []
        for row in rows:
            key = row.get('instrument_key','')
            if row.get('segment') == exchange+'_EQ' and re.fullmatch(exchange+r'_EQ\|[A-Z0-9]{12}',key):
                selected.append({k:row.get(k) for k in ('instrument_key','isin','trading_symbol','exchange','name')})
        if not selected: raise ValueError(f'Empty {exchange} master; retaining previous cache')
        records.extend(selected)
    data = {'updated_at':datetime.now(timezone.utc).isoformat(),'records':records}
    PATH.parent.mkdir(exist_ok=True)
    tmp=PATH.with_suffix('.tmp'); tmp.write_text(json.dumps(data),encoding='utf-8'); tmp.replace(PATH)
    return data


def load():
    return json.loads(PATH.read_text(encoding='utf-8')) if PATH.exists() else None

if __name__ == '__main__':
    data=refresh(); print(f"Updated {len(data['records'])} records at {data['updated_at']}")

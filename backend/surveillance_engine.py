"""Provider-independent screening of daily candles. A score is not evidence of misconduct."""
import math
import statistics as st
from indicators import indicators


def screen(candles, days=20):
    # Never silently use malformed prices or missing volume as zero.
    by_date = {}
    for c in candles:
        day = str(c.get('date') or c.get('timestamp') or '')[:10]
        try:
            price = float(c['close'])
        except (KeyError, ValueError, TypeError):
            continue
        if not day or not math.isfinite(price) or price <= 0: continue
        try: volume = float(c['volume'])
        except (KeyError, TypeError, ValueError): volume = None
        if volume is not None and (not math.isfinite(volume) or volume < 0): volume = None
        by_date[day] = {'date':day,'close':price,'volume':volume}
    rows = [by_date[d] for d in sorted(by_date)]
    if len(rows)<3: raise ValueError('Insufficient historical records for analysis.')
    window = rows[-(days+1):]
    closes = [c['close'] for c in rows]
    returns = [(b['close']/a['close']-1)*100 for a,b in zip(window,window[1:])]
    prior = returns[:-1]
    sd = st.stdev(prior) if len(prior)>=2 else 0
    z = (returns[-1]-st.mean(prior))/sd if sd>0 else None
    volumes = [c['volume'] for c in window[:-1] if c['volume'] is not None and c['volume']>0]
    av = st.mean(volumes) if volumes else None
    latest = window[-1]['volume']
    ratio = latest/av if av and latest is not None else None
    flags = []
    if z is not None and abs(z)>=2: flags.append('Unusual daily price movement')
    if ratio is not None and ratio>=1.5: flags.append('Elevated trading volume')
    complete = z is not None and ratio is not None and len(window)>=days+1 and len(volumes)>=days
    score = round(min(abs(z)/4,1)*50 + min(max(ratio-1,0)/3,1)*50) if complete else None
    classification = ('High' if len(flags)==2 else 'Watch' if flags else 'Normal') if complete else 'Insufficient data'
    def r(v): return round(v,2) if v is not None else None
    return dict(**indicators(closes), records_used=len(returns), latest_close=r(closes[-1]),
        daily_change_percent=r(returns[-1]), return_z_score=r(z), latest_volume=latest,
        average_previous_volume=r(av), volume_ratio=r(ratio), anomaly_score=score,
        classification=classification, surveillance_flags=flags, as_of=rows[-1]['date'],
        candles=rows[-days:], method='Daily return Z-score and relative volume; latest session excluded from baseline.',
        warning='Screening signals are not probabilities of insider trading or evidence of wrongdoing.')

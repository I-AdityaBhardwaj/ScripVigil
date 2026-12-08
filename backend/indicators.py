"""Daily close indicators; no simulated values or future observations."""
import statistics as st


def ema(values, period):
    if len(values) < period:
        return []
    out = [st.mean(values[:period])]
    alpha = 2 / (period + 1)
    for value in values[period:]:
        out.append(alpha * value + (1 - alpha) * out[-1])
    return out


def indicators(closes):
    n = len(closes)
    def r(x): return round(x, 4) if x is not None else None
    sma20 = st.mean(closes[-20:]) if n >= 20 else None
    sd = st.pstdev(closes[-20:]) if n >= 20 else None
    rsi = None
    if n >= 15:
        changes = [b-a for a,b in zip(closes, closes[1:])]
        gain = st.mean(max(x,0) for x in changes[:14])
        loss = st.mean(max(-x,0) for x in changes[:14])
        for x in changes[14:]:
            gain = (gain*13 + max(x,0))/14
            loss = (loss*13 + max(-x,0))/14
        rsi = 50 if gain == loss == 0 else 100 if loss == 0 else 100-100/(1+gain/loss)
    e12,e26 = ema(closes,12),ema(closes,26)
    macds = [a-b for a,b in zip(e12[14:],e26)] if e26 else []
    signal = ema(macds,9)
    returns = [(b/a-1)*100 for a,b in zip(closes,closes[1:])]
    return {k:r(v) for k,v in dict(sma_5=st.mean(closes[-5:]) if n>=5 else None,
        sma_20=sma20, sma_50=st.mean(closes[-50:]) if n>=50 else None, rsi_14=rsi,
        macd=macds[-1] if macds else None, macd_signal=signal[-1] if signal else None,
        macd_histogram=macds[-1]-signal[-1] if signal else None,
        bollinger_upper=sma20+2*sd if sd is not None else None,
        bollinger_lower=sma20-2*sd if sd is not None else None,
        volatility_20=st.stdev(returns[-20:]) if len(returns)>=20 else None).items()}

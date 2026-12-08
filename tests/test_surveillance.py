import sys, unittest
from pathlib import Path
from datetime import date, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from surveillance_engine import screen
from indicators import indicators


def rows():
    return [{'date':str(date(2025,1,1)+timedelta(days=i)), 'close':100+i*.1+(-1)**i*.5,'volume':1000} for i in range(70)]

class ScreeningTests(unittest.TestCase):
    def test_high(self):
        data=rows();data[-1]['close']*=1.2;data[-1]['volume']=5000
        result=screen(data,20)
        self.assertEqual(result['classification'],'High');self.assertEqual(result['anomaly_score'],100)
        self.assertEqual(result['volume_ratio'],5);self.assertEqual(len(result['candles']),20)
    def test_normal(self):
        self.assertEqual(screen(rows(),20)['classification'],'Normal')
    def test_missing_volume(self):
        data=rows();data[-1]['volume']=None
        result=screen(data,20);self.assertEqual(result['classification'],'Insufficient data');self.assertIsNone(result['anomaly_score'])
    def test_short(self):
        self.assertEqual(screen(rows()[:5],20)['classification'],'Insufficient data')
    def test_constant(self):
        data=rows();[c.update(close=100) for c in data]
        self.assertEqual(screen(data,20)['classification'],'Insufficient data')
    def test_indicator_warmup(self):
        self.assertIsNone(indicators([1,2])['rsi_14']); self.assertEqual(indicators(list(range(1,71)))['rsi_14'],100)
        result=indicators([100]*70);self.assertEqual(result['macd'],0);self.assertEqual(result['rsi_14'],50);self.assertEqual(result['bollinger_upper'],100)
    def test_provider_shapes(self):
        data=rows();other=[{**r,'timestamp':r['date']+'T00:00:00+05:30','date':None} for r in data]
        self.assertEqual(screen(data),screen(other))

if __name__=='__main__':unittest.main()

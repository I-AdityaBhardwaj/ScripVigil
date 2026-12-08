import sys, tempfile, unittest, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import database as db
import scanner

class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=db.DB;db.DB=Path(self.tmp.name)/'test.db';db.initialize()
        self.old_universe=scanner.UNIVERSE;scanner.UNIVERSE=[('TCS','IT'),('INFY','IT')]
        self.s=scanner.Scanner(lambda *a: {'classification':'High','anomaly_score':83,'as_of':'2026-12-04','provider':'Mock','surveillance_flags':['Price','Volume']});self.s.seed([])
    def tearDown(self):
        self.s.shutdown();scanner.UNIVERSE=self.old_universe;db.DB=self.old;self.tmp.cleanup()
    def test_persistence_and_duplicates(self):
        for _ in range(2):
            self.assertIsNotNone(self.s.start());self.s.worker.join(8)
        self.assertEqual(len(db.rows('SELECT * FROM results')),4)
        self.assertEqual(len(db.rows('SELECT * FROM alerts')),2)
        self.assertEqual(db.rows('SELECT status FROM scans')[0]['status'],'Completed')
    def test_failure_and_overlap(self):
        def fail(*a):raise ValueError('Unavailable')
        self.s.analyze=fail;self.s.start();self.assertIsNone(self.s.start());self.s.worker.join(8)
        self.assertEqual([r['classification'] for r in db.rows('SELECT * FROM results')],['Unavailable']*2)
        self.assertEqual(db.rows('SELECT * FROM alerts'),[])
    def test_schedule_and_restart(self):
        self.assertFalse(self.s.scheduling());self.s.set_schedule(True);self.assertTrue(self.s.scheduling())
        with db.connect() as c:c.execute("INSERT INTO scans(started,status,total) VALUES('test','Running',50)")
        db.initialize();self.assertEqual(db.rows('SELECT status FROM scans')[0]['status'],'Interrupted')
if __name__=='__main__':unittest.main()

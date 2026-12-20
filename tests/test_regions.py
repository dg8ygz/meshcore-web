import asyncio
import hashlib
import hmac
import json
import sqlite3
import unittest
from unittest.mock import patch
from regions import decode_region
from region_stats import RegionStatistics
from decoder import decode


def scoped(name='de-nw', path=b'\xab', route=0):
    body=b'example routing payload'
    key=hashlib.sha256(('#'+name).encode()).digest()[:16]
    tag=int.from_bytes(hmac.digest(key,b'\x05'+body,'sha256')[:2],'little')
    tag=max(1,min(65534,tag))
    return (bytes([0x14|route])+tag.to_bytes(2,'little')+b'\0\0'+bytes([len(path)])+path+body).hex()


class RegionDecodeTests(unittest.TestCase):
    def test_public_region_direct_and_flood(self):
        for route in (0,3):
            value=decode(scoped(route=route))['region']
            self.assertEqual(value['status'],'known')
            self.assertEqual(value['names'],['de-nw'])
        self.assertEqual(decode_region(scoped('de'))['names'],['de'])

    def test_unscoped_unknown_and_invalid(self):
        for wire in ('1500abcd','1600abcd','140000000000abcd'):
            self.assertEqual(decode_region(wire)['status'],'unscoped')
        self.assertEqual(decode_region('14ffff000000abcd')['status'],'unknown')
        for wire in ('','1400','14abcd000001','1503abcd','5500abcd',None,[],'zz'*8):
            self.assertEqual(decode_region(wire)['status'],'unavailable')

    def test_path_does_not_change_region_or_packet_hash(self):
        a,b=decode(scoped(path=b'\xab')),decode(scoped(path=b'\xab\xcd'))
        self.assertEqual(a['region'],b['region'])
        self.assertEqual(a['packet_hash'],b['packet_hash'])
        self.assertNotEqual(a['path'],b['path'])

    def test_cache_is_not_mutable_and_private_regions_not_guessed(self):
        wire=scoped();decode_region(wire)['names'].clear()
        self.assertEqual(decode_region(wire)['names'],['de-nw'])
        self.assertEqual(decode_region(scoped('not-configured'))['status'],'unknown')


class RegionStatsTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.db.execute('CREATE TABLE packets(id INTEGER PRIMARY KEY,received REAL,direction TEXT,data TEXT)')
        self.stats=RegionStatistics(self.db)

    def tearDown(self):self.db.close()

    def add(self,id,stamp,wire,direction='rx'):
        self.db.execute('INSERT INTO packets VALUES(?,?,?,?)',(id,stamp,direction,json.dumps(dict(raw=wire))))
        self.db.commit()

    def test_live_and_backfill_do_not_double_count_after_restart(self):
        self.add(1,1000,scoped());self.add(2,1001,scoped(),'tx')
        self.stats.record(2,1001,'tx',decode_region(scoped()));self.db.commit()
        self.assertFalse(self.stats.seed_batch(now=2000,limit=1))
        self.stats=RegionStatistics(self.db)
        while not self.stats.seed_batch(now=2000,limit=1):pass
        result=self.stats.summary('hour',2000)
        self.assertTrue(result['backfill_complete']);self.assertEqual(result['total'],2)
        self.assertEqual(result['items'],[dict(label='de-nw',rx=1,tx=1,total=2)])
        self.db.execute('DELETE FROM packets');self.db.commit()
        self.stats=RegionStatistics(self.db);self.stats.seed_batch(now=2000)
        self.assertEqual(self.stats.summary('hour',2000)['total'],2)

    def test_periods_sorting_and_missing_regions(self):
        now=1000000
        for i,(age,wire) in enumerate([(10,scoped()),(20,scoped()),(30,'1500abcd'),(4000,scoped('de')),(90000,'14ffff000000abcd'),(610000,scoped())],1):
            self.add(i,now-age,wire)
        self.stats.seed_batch(now=now)
        self.assertEqual(self.stats.summary('hour',now)['total'],3)
        self.assertEqual(self.stats.summary('day',now)['total'],4)
        self.assertEqual(self.stats.summary('week',now)['total'],5)
        self.assertEqual(self.stats.summary('week',now)['items'][0]['label'],'de-nw')
        self.assertEqual(self.stats.summary('hour',now)['items'][1]['label'],'Ohne Region')
        with self.assertRaises(ValueError):self.stats.summary('bad',now)
        self.stats.seed_batch(now=now+604801)
        self.assertEqual(self.stats.summary('week',now+604801)['total'],0)

    def test_archive_bad_data_and_async_seed(self):
        self.db.execute('INSERT INTO packets VALUES(1,1000,\'rx\',\'broken\')');self.db.commit()
        with patch('region_stats.time.time',return_value=2000):asyncio.run(self.stats.seed())
        self.assertEqual(self.stats.summary('hour',2000)['items'][0]['label'],'Nicht auswertbar')

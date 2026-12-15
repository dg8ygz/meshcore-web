import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import AioHTTPTestCase
from board_stats import Statistics
from radio_stats import RadioStats
from app import Board, create_app


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.execute('CREATE TABLE packets(received REAL,direction TEXT,kind INTEGER)')
        self.stats = Statistics(self.db)

    def tearDown(self):
        self.db.close()

    def test_counts_types_and_buckets_agree_at_boundaries(self):
        self.db.executemany('INSERT INTO packets VALUES(?,?,?)', [(0,'rx',0),(1,'rx',0),
            (3600,'tx',5),(3601,'rx',4),(-1,'rx',0),(100,'rx',-1),(200,'rx',14)])
        result=self.stats.summary('hour',3600)
        self.assertEqual(result['counts'],{'rx':4,'tx':1})
        self.assertEqual(sum(p['rx']+p['tx'] for p in result['series']),result['total'])
        self.assertEqual(sum(t['total'] for t in result['types']),result['total'])
        self.assertEqual(result['series'][0]['rx'],2)
        self.assertEqual(result['series'][-1]['tx'],1)
        self.assertIn('Nicht dekodierbar',[t['label'] for t in result['types']])
        self.assertIn('Unbekannt',[t['label'] for t in result['types']])

    def test_empty_unknown_and_partial_history(self):
        result=self.stats.summary('day',100000)
        self.assertIsNone(result['radio_history_since'])
        self.assertIsNone(result['packet_history_since'])
        self.assertEqual(result['total'],0)
        self.assertTrue(all(p['noise'] is None and p['tx_percent'] is None for p in result['series']))
        with self.assertRaises(ValueError):self.stats.summary("day' OR 1=1")
        self.db.execute('INSERT INTO packets VALUES(99990,\'rx\',4)')
        self.stats.cache.clear()
        self.assertEqual(self.stats.summary('day',100000)['packet_history_since'],99990)

    def test_top_four_hourly_history_and_ties(self):
        now=1000000
        for kind,count in [(0,8),(2,6),(4,5),(5,5),(8,3),(-1,20),(14,30)]:
            for i in range(count):self.stats.record_packet(now-3600-i,kind,'tx' if i%2 else 'rx')
        result=self.stats.type_history(now)
        self.assertEqual(len(result['series']),169)
        self.assertEqual([t['kind'] for t in result['types']],[0,2,4,5])
        for item in result['types']:
            self.assertEqual(sum(p['type_'+str(item['kind'])] for p in result['series']),item['total'])
        self.assertTrue(all('type_8' not in p for p in result['series']))
        self.assertEqual(self.stats.summary('hour',now)['type_history'],self.stats.summary('week',now)['type_history'])

    def test_hourly_seed_restart_and_raw_retention(self):
        self.db.executemany('INSERT INTO packets VALUES(?,?,?)',[(100000,'rx',0),(100020,'tx',0),(200000,'rx',2)])
        self.db.execute("DELETE FROM stats_meta WHERE key='hourly_seeded'")
        seeded=Statistics(self.db)
        self.assertEqual(seeded.type_history(201000)['types'][0]['total'],2)
        self.db.execute('DELETE FROM packets');self.db.commit()
        reopened=Statistics(self.db)
        self.assertEqual(sum(t['total'] for t in reopened.type_history(201000)['types']),3)
        reopened.record_packet(201000,5,'rx');self.db.commit()
        reopened.type_cache=None
        self.assertEqual(sum(t['total'] for t in reopened.type_history(201000)['types']),4)
        reopened.record_packet(1000000,5,'rx')
        self.assertEqual(self.db.execute('SELECT SUM(count) FROM packet_hourly').fetchone()[0],1)

    def sample(self, when, boot=1, tx=10, rx=20, noise=-110, window=None, txp=None, rxp=None):
        return dict(updated=when,boot=boot,tx_air_secs=tx,rx_air_secs=rx,noise_floor=noise,
                    window_seconds=window,tx_percent=txp,rx_percent=rxp)

    def test_weighted_intervals_noise_and_missing_samples(self):
        self.stats.record(self.sample(30,window=60,txp=10,rxp=20))
        self.stats.record(self.sample(90,noise=-100,window=60,txp=30,rxp=40))
        self.stats.record(self.sample(150,noise=0))
        result=self.stats.summary('hour',3600)['series']
        self.assertEqual(result[0]['tx_percent'],20)
        self.assertEqual(result[0]['measured_seconds'],60)
        self.assertEqual(result[1]['tx_percent'],30)
        self.assertEqual(result[1]['measured_seconds'],30)
        self.assertEqual(result[0]['noise'],-110)
        self.assertIsNone(result[2]['noise'])
        self.assertIsNone(result[2]['tx_percent'])

    def test_restart_boot_reset_and_outage_do_not_create_spikes(self):
        radio=RadioStats()
        radio.record(dict(tx_air_secs=0,rx_air_secs=0,noise_floor=-110),1,1000)
        self.stats.record(radio.current)
        restored=RadioStats();restored.previous=self.stats.latest()
        restored.record(dict(tx_air_secs=6,rx_air_secs=12,noise_floor=-110),1,1060)
        self.assertEqual(restored.current['tx_percent'],10)
        for when,boot,tx in [(1120,2,1),(1180,2,0),(1500,2,30)]:
            restored.record(dict(tx_air_secs=tx,rx_air_secs=tx,noise_floor=-110),boot,when)
            self.assertIsNone(restored.current['tx_percent'])

    def test_retention_and_bad_noise(self):
        for n in (float('nan'),float('inf'),0,'bad',None,-201):
            self.stats.record(self.sample(100,noise=n))
            self.assertIsNone(self.stats.latest()['noise_floor'])
        self.stats.record(self.sample(1000000,noise=-113))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM radio_history').fetchone()[0],1)
        self.assertEqual(self.stats.latest()['noise_floor'],-113)

    def test_real_board_records_heartbeat_and_reopens_history(self):
        with tempfile.TemporaryDirectory() as directory,patch('app.DB_PATH',Path(directory)/'db'),patch('app.NODE_ID','A'*64):
            board=Board()
            heartbeat=dict(v=1,type='heartbeat',boot=1,seq=0,node='A'*64,uptime_ms=1,dropped=0,queued=0,
                           radio=dict(tx_air_secs=0,rx_air_secs=0,noise_floor=-115))
            with patch('app.time.time',return_value=1000):board.receive(heartbeat)
            heartbeat['radio'].update(tx_air_secs=6,rx_air_secs=12)
            with patch('app.time.time',return_value=1060):board.receive(heartbeat)
            self.assertEqual(board.statistics.latest()['tx_percent'],10)
            packet=dict(v=1,type='packet',boot=1,seq=1,dir='rx',ts=0,uptime_ms=1,rssi=-100,snr=5,raw='15001234')
            with patch('app.time.time',return_value=1070):
                board.receive(packet);board.receive(packet)
            self.assertEqual(board.db.execute('SELECT SUM(count) FROM packet_hourly').fetchone()[0],1)
            board.db.close()
            board=Board()
            self.assertEqual(board.radio.previous['noise_floor'],-115)
            board.db.close()


class StatsHTTPTests(AioHTTPTestCase):
    async def get_application(self):
        self.directory=tempfile.TemporaryDirectory()
        with patch('app.DB_PATH',Path(self.directory.name)/'db'):
            self.board=Board()
        app=create_app();app.cleanup_ctx.clear();app['board']=self.board
        return app

    async def tearDownAsync(self):
        await super().tearDownAsync()
        self.board.db.close();self.directory.cleanup()

    async def test_stats_api_and_page(self):
        response=await self.client.get('/api/stats?period=day')
        self.assertEqual(response.status,200)
        value=await response.json();self.assertEqual(len(value['series']),288)
        self.assertEqual(value['total'],0)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        response=await self.client.get('/api/stats?period=invalid')
        self.assertEqual(response.status,400)
        response=await self.client.get('/stats')
        self.assertEqual(response.status,200)
        self.assertIn('Rauschpegel',await response.text())

if __name__=='__main__':unittest.main()

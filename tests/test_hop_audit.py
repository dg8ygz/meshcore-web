import hashlib
import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from api_limits import api_limit_middleware
from app import save_hop_preference,hop_captcha,events
from live_updates import LiveUpdates
from hop_audit import hop_audit_middleware,ip_block_middleware,record_bad_captcha,blocked_until,write_audit
from hop_preferences import Captchas,Preferences,infer_route
from test_hop_preferences import fixtures,HOME,A,B

IP='198.51.100.77'

class AuditHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.nodes,self.base,self.prefs=fixtures(self.db)
        self.db.execute('CREATE TABLE packets(id INTEGER PRIMARY KEY)');self.db.execute('INSERT INTO packets VALUES(1)');self.db.commit()
        self.captchas=Captchas()
        self.board=SimpleNamespace(db=self.db,preferences=self.prefs,display_cache={},publish=lambda *args:None,
            listeners=set(),live_updates=LiveUpdates(),status=lambda:{'healthy':True},
            decorate=lambda row,raw:{'display_route':infer_route(self.base,self.nodes,HOME,{'AA':[self.nodes[A],self.nodes[B]]},self.prefs)})
        trusted={'127.0.0.1','192.0.2.2'}
        app=web.Application(client_max_size=1024,middlewares=[hop_audit_middleware(trusted),ip_block_middleware,api_limit_middleware(trusted=trusted)])
        app['board']=self.board;app['captchas']=self.captchas;app['editor_digest']=hashlib.sha256(b'T'*32).digest()
        async def ok(request):return web.json_response({'ok':True})
        app.router.add_get('/',ok);app.router.add_get('/api/state',ok)
        app.router.add_get('/api/events',events);app.router.add_get('/api/hop-captcha',hop_captcha)
        app.router.add_post('/api/hop-preferences',save_hop_preference)
        self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):await self.client.close();self.db.close()
    def headers(self,ip=IP):
        return {'X-MeshCore-Edit':'1','X-MeshCore-Editor-Key':'T'*32,'X-Forwarded-Proto':'https','X-Forwarded-For':'203.0.113.99,'+ip+',192.0.2.2','Cookie':'meshcore-edit-session=testsession'}
    def challenge(self):
        with patch('hop_preferences.secrets.randbelow',return_value=9):key=self.captchas.issue('testsession')
        return dict(packet_id=1,hop_index=1,node_id=B,revision=self.prefs.revision,captcha_id=key,captcha_answer='99999')
    async def post(self,data,ip=IP):return await self.client.post('/api/hop-preferences',json=data,headers=self.headers(ip))
    def rows(self):return [dict(r) for r in self.db.execute('SELECT * FROM hop_preference_audit ORDER BY id')]
    async def test_wrong_editor_password_is_audited_and_banned_without_secrets(self):
        headers=self.headers();headers['X-MeshCore-Editor-Key']='wrong-editor-secret'
        data=self.challenge()
        for _ in range(5):
            r=await self.client.post('/api/hop-preferences',json=data,headers=headers)
            self.assertEqual(r.status,403)
        self.assertIn('Retry-After',r.headers)
        self.assertTrue(blocked_until(self.db,IP))
        self.assertNotIn('wrong-editor-secret',str(self.rows()))
        self.assertTrue(all(row['reason']=='editor_wrong' for row in self.rows()))

    async def test_success_reset_real_ip_and_no_secrets(self):
        data=self.challenge();self.assertEqual((await self.post(data)).status,200)
        data2=self.challenge();data2['node_id']=None;self.assertEqual((await self.post(data2)).status,200)
        first,last=self.rows();self.assertEqual(first['client_ip'],IP);self.assertEqual(first['new_node'],B)
        self.assertIsNone(first['old_node']);self.assertEqual(last['old_node'],B);self.assertIsNone(last['new_node'])
        self.assertEqual(last['reason'],'reset');self.assertEqual(last['packet_id'],1);self.assertEqual(last['hop_index'],1)
        self.assertTrue(last['context']);self.assertEqual(last['outcome'],'accepted')
        self.assertEqual(self.db.execute('SELECT client_ip FROM hop_preference_history LIMIT 1').fetchone()[0],IP)
        serialized=json.dumps(self.rows())
        for secret in ('testsession','99999',data['captcha_id'],data2['captcha_id']):self.assertNotIn(secret,serialized)
    async def test_rejections_have_reason_and_no_success_history(self):
        data=self.challenge();data['captcha_answer']='00000';self.assertEqual((await self.post(data)).status,403)
        data=self.challenge();data['node_id']=HOME;self.assertEqual((await self.post(data)).status,400)
        data=self.challenge();data['revision']=999;self.assertEqual((await self.post(data)).status,409)
        r=await self.client.post('/api/hop-preferences',data='not-json-secret',headers={**self.headers(),'Content-Type':'application/json'})
        self.assertEqual(r.status,400)
        self.assertEqual([x['reason'] for x in self.rows()],['captcha_wrong','candidate_not_allowed','revision_conflict','invalid_json'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM hop_preference_history').fetchone()[0],0)
        self.assertNotIn('not-json-secret',json.dumps(self.rows()))
    async def test_large_body_and_rate_limit_are_audited(self):
        data=self.challenge();data['captcha_answer']='secret'*300;self.assertEqual((await self.post(data)).status,413)
        for _ in range(29):await self.client.get('/api/state',headers=self.headers())
        r=await self.post({});self.assertEqual(r.status,429)
        self.assertEqual([x['reason'] for x in self.rows()],['payload_too_large','rate_limit'])
        self.assertNotIn('secret',json.dumps(self.rows()))
    async def test_five_wrong_captchas_block_ip_one_hour_and_close_stream(self):
        stream=await self.client.get('/api/events',headers=self.headers())
        self.assertEqual(stream.status,200)
        await stream.content.readuntil(b'\n\n')
        with patch('hop_audit.time.time',return_value=1000):
            for i in range(5):
                data=self.challenge();data['captcha_answer']='00000';r=await self.post(data)
                self.assertEqual(r.status,403)
                if i<4:self.assertIsNone(blocked_until(self.db,IP))
            self.assertEqual((await r.json())['blocked_until'],4600);self.assertEqual(r.headers['Retry-After'],'3600')
            for path in ('/','/api/state','/api/hop-captcha'):
                self.assertEqual((await self.client.get(path,headers=self.headers())).status,403)
            self.assertEqual((await self.client.get('/',headers=self.headers('198.51.100.78'))).status,200)
            for q in self.board.listeners:q.put_nowait(('status',{'healthy':True},self.board.live_updates.cursor))
            self.assertEqual(await asyncio.wait_for(stream.content.read(),2),b'')
            self.assertEqual(self.rows()[-1]['blocked_until'],4600)
            # Repeated requests do not extend the fixed ban.
            self.assertEqual((await self.post(self.challenge())).status,403)
            self.assertEqual(blocked_until(self.db,IP),4600)
        with patch('hop_audit.time.time',return_value=4599):
            r=await self.client.get('/',headers=self.headers());self.assertEqual(r.headers['Retry-After'],'1')
        with patch('hop_audit.time.time',return_value=4600):
            self.assertEqual((await self.client.get('/',headers=self.headers())).status,200)
    async def test_expired_unknown_and_replayed_captchas_do_not_count_as_wrong(self):
        for _ in range(5):
            data=self.challenge();self.captchas.items[data['captcha_id']]['expires']=0
            self.assertEqual((await self.post(data)).status,403)
        self.assertEqual(self.rows()[-1]['reason'],'captcha_expired')
        data=self.challenge();self.assertEqual((await self.post(data)).status,200)
        self.assertEqual((await self.post(data)).status,403)
        self.assertEqual(self.rows()[-1]['reason'],'captcha_invalid')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM captcha_failures').fetchone()[0],0)
        self.assertIsNone(blocked_until(self.db,IP))

class PersistenceTests(unittest.TestCase):
    def test_existing_history_migration_and_ban_survive_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'audit.sqlite';db=sqlite3.connect(path)
            db.execute('CREATE TABLE hop_preference_history(id INTEGER PRIMARY KEY,context TEXT,old_node TEXT,new_node TEXT,packet_id INTEGER,updated REAL)')
            db.execute("INSERT INTO hop_preference_history VALUES(1,'old',NULL,?,1,100)",(B,));db.commit()
            Preferences(db)
            with patch('hop_audit.time.time',return_value=1000),db:
                for _ in range(5):record_bad_captcha(db,IP)
            db.close();db=sqlite3.connect(path);Preferences(db)
            self.assertEqual(db.execute('SELECT context,client_ip FROM hop_preference_history').fetchone(),('old',None))
            with patch('hop_audit.time.time',return_value=2000):self.assertEqual(blocked_until(db,IP),4600)
            db.close()
    def test_five_minute_sliding_window_boundary(self):
        db=sqlite3.connect(':memory:');Preferences(db)
        with patch('hop_audit.time.time',return_value=1000),db:
            for _ in range(4):self.assertIsNone(record_bad_captcha(db,IP))
        with patch('hop_audit.time.time',return_value=1300),db:
            self.assertIsNone(record_bad_captcha(db,IP))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM captcha_failures').fetchone()[0],1)
            for _ in range(3):self.assertIsNone(record_bad_captcha(db,IP))
            self.assertEqual(record_bad_captcha(db,IP),4900)
        db.close()
    def test_audit_failure_rolls_back_change_and_history(self):
        db=sqlite3.connect(':memory:');nodes,base,prefs=fixtures(db)
        hop=infer_route(base,nodes,HOME,{'AA':[nodes[A],nodes[B]]},prefs)['hops'][1]
        with patch('hop_preferences.write_audit',side_effect=sqlite3.OperationalError('test audit failure')):
            with self.assertRaises(sqlite3.OperationalError):prefs.save(hop,B,1,0,audit={'client_ip':IP})
        self.assertEqual(db.execute('SELECT COUNT(*) FROM hop_preferences').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM hop_preference_history').fetchone()[0],0)
        self.assertEqual(prefs.revision,0);self.assertFalse(prefs.values);db.close()
    def test_bounded_audit_retention(self):
        db=sqlite3.connect(':memory:');Preferences(db)
        with patch('hop_audit.MAX_RECORDS',3),db:
            for i in range(5):write_audit(db,dict(client_ip=IP,outcome='rejected',reason='captcha_wrong',http_status=403,packet_id=i))
        self.assertEqual([r[0] for r in db.execute('SELECT packet_id FROM hop_preference_audit ORDER BY id')],[2,3,4]);db.close()

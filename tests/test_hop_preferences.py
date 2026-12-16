import hashlib
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from hop_preferences import Preferences, Captchas, infer_route
from app import hop_captcha, hop_captcha_image, save_hop_preference

HOME='DB'+'00'*31
FIRST='11'*32
A='AA'+'01'*31
B='AA'+'02'*31


def fixtures(db):
    nodes={key:dict(id=key,name=key[:6],lat=lat,lon=8) for key,lat in [(HOME,52.3),(FIRST,52),(A,52.1),(B,52.2)]}
    base={'hops':[{'hash':'11','node':nodes[FIRST],'state':'signed'}, {'hash':'AA','node':None,'state':'ambiguous','candidates':2},
                  {'hash':'FF','node':None,'state':'unknown'}, {'hash':'DB','node':nodes[HOME],'state':'receiver'}],'segments':[]}
    prefs=Preferences(db)
    return nodes,base,prefs


class HypothesisTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.nodes,self.base,self.prefs=fixtures(self.db)
    def tearDown(self):self.db.close()
    def infer(self,base=None,defaults=None):return infer_route(base or self.base,self.nodes,HOME,{'AA':[self.nodes[B],self.nodes[A]]},self.prefs,defaults)
    def test_default_nearest_deterministic_without_mutating_evidence(self):
        before=copy.deepcopy(self.base);r=self.infer()
        self.assertEqual(r['hops'][1]['node']['id'],A)
        self.assertEqual(r['hops'][1]['state'],'assumed')
        self.assertEqual(len(r['segments']),1)
        self.assertEqual(r['segments'][0]['hop_index'],0)
        self.assertTrue(r['segments'][0]['assumed']);self.assertEqual(self.base,before)
    def test_default_hint_and_manual_priority(self):
        r=self.infer(defaults={'AA':B});self.assertEqual(r['hops'][1]['node']['id'],B)
        self.assertEqual(r['hops'][1]['method'],'automatic_hint')
        self.prefs.save(r['hops'][1],A,1,0)
        self.assertEqual(self.infer(defaults={'AA':B})['hops'][1]['node']['id'],A)
    def test_multibyte_candidates_can_be_saved_without_changing_evidence(self):
        for prefix in ('E253','E253AA'):
            with self.subTest(prefix=prefix):
                base=copy.deepcopy(self.base);base['hops'][1]['hash']=prefix
                candidates=[dict(self.nodes[n],id=prefix+n[len(prefix):]) for n in (A,B)]
                index={prefix:candidates}
                route=infer_route(base,self.nodes,HOME,index,self.prefs)
                hop=route['hops'][1]
                self.assertTrue(hop['editable']);self.assertEqual(len(hop['nearby_candidates']),2)
                chosen=candidates[1]['id'];self.prefs.save(hop,chosen,1,self.prefs.revision)
                saved=infer_route(base,self.nodes,HOME,index,Preferences(self.db))
                self.assertEqual(saved['hops'][1]['node']['id'],chosen)
                self.assertEqual(saved['hops'][1]['method'],'saved_preference')
                self.assertEqual(base['hops'][1]['state'],'ambiguous')

    def test_last_known_fallback_200km_leaves_unknown_gap(self):
        base={'hops':[self.base['hops'][0],{'hash':'FF','node':None,'state':'unknown'},self.base['hops'][1],{'hash':'EE','node':None,'state':'unknown'}],'segments':[]}
        r=self.infer(base,defaults={'AA':B})
        self.assertEqual(r['hops'][2]['node']['id'],A)
        self.assertEqual(r['hops'][2]['method'],'automatic_last_known')
        self.assertEqual(r['hops'][2]['nearby_radius_km'],200)
        self.assertEqual(r['segments'],[])
        self.nodes[A]['lat']=54;self.nodes[B]['lat']=54.1
        r=self.infer(base);self.assertIsNone(r['hops'][2]['node'])
        self.assertEqual(r['hops'][2]['nearby_candidates'],[])

    def test_save_reload_reset_and_stale_write(self):
        hop=self.infer()['hops'][1];self.prefs.save(hop,B,1,0)
        self.prefs=Preferences(self.db);self.assertEqual(self.infer()['hops'][1]['node']['id'],B)
        self.assertEqual(self.infer()['hops'][1]['method'],'saved_preference')
        with self.assertRaises(ValueError):self.prefs.save(hop,A,1,0)
        self.prefs.save(hop,None,1,1);self.assertEqual(self.infer()['hops'][1]['node']['id'],A)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM hop_preference_history').fetchone()[0],2)
    def test_disk_persistence_and_context_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.sqlite';db=sqlite3.connect(path);nodes,base,p=fixtures(db)
            route=infer_route(base,nodes,HOME,{'AA':[nodes[A],nodes[B]]},p);p.save(route['hops'][1],B,1,0);db.close()
            db=sqlite3.connect(path);p=Preferences(db);self.assertEqual(p.values[route['hops'][1]['preference_key']],B);db.close()
        r=self.infer();self.prefs.save(r['hops'][1],B,1,0)
        other=copy.deepcopy(self.base);other['hops'][0]['node']['id']='22'*32
        self.assertNotEqual(self.infer(other)['hops'][1]['method'],'saved_preference')
    def test_unknown_gaps_and_far_hints_not_bridged(self):
        self.nodes[B]['lat']=60
        r=self.infer(defaults={'AA':B});self.assertEqual(r['hops'][1]['node']['id'],A)
        self.assertEqual([s['hop_index'] for s in r['segments']],[0])
    def test_no_anchor_does_not_invent_full_route(self):
        base={'hops':[{'hash':'AA','node':None,'state':'ambiguous','candidates':2}],'segments':[]}
        self.assertIsNone(self.infer(base)['hops'][0]['node'])
    def test_stale_saved_node_is_explicit(self):
        hop=self.infer()['hops'][1];self.prefs.save(hop,B,1,0);self.nodes[B]['lat']=60
        r=self.infer();self.assertIn('preference_warning',r['hops'][1]);self.assertEqual(r['hops'][1]['node']['id'],A)


class CaptchaTests(unittest.TestCase):
    def test_once_wrong_expired_and_session_binding(self):
        c=Captchas()
        with patch('hop_preferences.secrets.randbelow',return_value=1):key=c.issue('s')
        self.assertNotIn('11111',c.image(key,'s'))
        self.assertIsNone(c.image(key,'different'))
        self.assertFalse(c.consume(key,'11111','different'));self.assertTrue(c.consume(key,'11111','s'));self.assertFalse(c.consume(key,'11111','s'))
        with patch('hop_preferences.secrets.randbelow',return_value=1):key=c.issue('s')
        self.assertFalse(c.consume(key,'22222','s'));self.assertFalse(c.consume(key,'11111','s'))
        with patch('hop_preferences.secrets.randbelow',return_value=1):key=c.issue('s')
        c.items[key]['expires']=0;self.assertFalse(c.consume(key,'11111','s'))
    def test_bounded_pending_captchas(self):
        c=Captchas()
        for _ in range(4):c.issue('s')
        with self.assertRaises(ValueError):c.issue('s')


class PreferenceHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.nodes,self.base,self.prefs=fixtures(self.db)
        self.db.execute('CREATE TABLE packets(id INTEGER PRIMARY KEY)');self.db.execute('INSERT INTO packets VALUES(1)')
        self.captchas=Captchas();self.messages=[]
        self.board=SimpleNamespace(db=self.db,preferences=self.prefs,display_cache={},publish=lambda *args:self.messages.append(args),
              decorate=lambda row,raw:{'display_route':infer_route(self.base,self.nodes,HOME,{'AA':[self.nodes[A],self.nodes[B]]},self.prefs)})
        app=web.Application(client_max_size=1024);app['board']=self.board;app['captchas']=self.captchas;app['editor_digest']=hashlib.sha256(b'T'*32).digest()
        app.router.add_get('/meshcore/api/hop-captcha',hop_captcha)
        app.router.add_get('/meshcore/api/hop-captcha/{id}.svg',hop_captcha_image)
        app.router.add_post('/meshcore/api/hop-preferences',save_hop_preference)
        self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):await self.client.close();self.db.close()
    async def challenge(self):
        with patch('hop_preferences.secrets.randbelow',return_value=1):r=await self.client.get('/meshcore/api/hop-captcha')
        d=await r.json();self.assertNotIn('answer',d)
        self.assertIn('HttpOnly',r.headers['Set-Cookie']);self.assertIn('SameSite=Strict',r.headers['Set-Cookie'])
        image=await self.client.get('/meshcore/'+d['image']);self.assertEqual(image.status,200)
        return {'packet_id':1,'hop_index':1,'node_id':B,'revision':self.prefs.revision,'captcha_id':d['id'],'captcha_answer':'11111'}
    async def post(self,data,header=True):return await self.client.post('/meshcore/api/hop-preferences',json=data,headers={'X-MeshCore-Edit':'1','X-MeshCore-Editor-Key':'T'*32,'X-Forwarded-Proto':'https'} if header else {})
    async def test_captcha_required_and_post_without_custom_header_denied(self):
        data=await self.challenge();self.assertEqual((await self.post(data,False)).status,403)
        data['captcha_answer']='00000';self.assertEqual((await self.post(data)).status,403)
        self.assertFalse(self.prefs.values)
    async def test_save_ack_reset_and_replay(self):
        data=await self.challenge();self.assertEqual((await self.post(data)).status,200)
        self.assertEqual(next(iter(self.prefs.values.values())),B);self.assertEqual(len(self.messages),1)
        self.assertEqual((await self.post(data)).status,403)
        data=await self.challenge();data['node_id']=None;self.assertEqual((await self.post(data)).status,200);self.assertFalse(self.prefs.values)
    async def test_reject_foreign_candidate_and_conflicting_revision(self):
        data=await self.challenge();data['node_id']=HOME;self.assertEqual((await self.post(data)).status,400)
        data=await self.challenge();data['revision']=-1;self.assertEqual((await self.post(data)).status,400)
        data['revision']=999;self.assertEqual((await self.post(data)).status,409);self.assertFalse(self.prefs.values)
    async def test_large_id_and_large_body_are_bounded(self):
        data=await self.challenge();data['packet_id']=2**64;self.assertEqual((await self.post(data)).status,400)
        data['captcha_answer']='1'*2000;self.assertEqual((await self.post(data)).status,413)

    async def test_valid_captcha_without_editor_cannot_change_shared_map(self):
        data=await self.challenge()
        for key in ('', 'incorrect'):
            r=await self.client.post('/meshcore/api/hop-preferences',json=data,
                headers={'X-MeshCore-Edit':'1','X-MeshCore-Editor-Key':key})
            self.assertEqual(r.status,403)
            self.assertFalse(self.prefs.values)
        self.assertEqual((await self.post(data)).status,200)

    async def test_http_proxy_cannot_receive_editor_password(self):
        data=await self.challenge()
        r=await self.client.post('/meshcore/api/hop-preferences',json=data,
            headers={'X-MeshCore-Edit':'1','X-MeshCore-Editor-Key':'T'*32,'X-Forwarded-For':'192.0.2.1'})
        self.assertEqual(r.status,403)
        self.assertFalse(self.prefs.values)

    async def test_missing_credential_fails_closed(self):
        self.client.server.app['editor_digest']=None
        self.assertEqual((await self.post(await self.challenge())).status,503)
        self.assertFalse(self.prefs.values)

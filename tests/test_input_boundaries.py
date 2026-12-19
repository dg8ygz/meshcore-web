"""Defensive boundary tests with in-memory requests, fake clocks and local fixtures."""
import asyncio
import unittest
from aiohttp import web
from transport_security import secure_transport, local_editor_transport
from stream_validation import normalize_frame, parse_line, FrameBudget
from work_limits import WorkBudget

class Request(dict):
    def __init__(self, peer, chain=None, proto=None, secure=False):
        super().__init__(trusted_proxy_ips={'127.0.0.1','::1','192.0.2.2'})
        self.remote=peer; self.secure=secure; self.headers={}
        if chain is not None:self.headers['X-Forwarded-For']=chain
        if proto is not None:self.headers['X-Forwarded-Proto']=proto

class TransportTests(unittest.TestCase):
    def test_https_edge_and_direct_http_are_distinct(self):
        self.assertTrue(secure_transport(Request('127.0.0.1','198.51.100.10,192.0.2.2','https')))
        self.assertFalse(secure_transport(Request('127.0.0.1','198.51.100.10','http')))
        self.assertFalse(secure_transport(Request('127.0.0.1','198.51.100.10','https')))
        self.assertFalse(secure_transport(Request('198.51.100.10',None,'https')))
        self.assertTrue(secure_transport(Request('198.51.100.10',secure=True)))
    def test_local_ssh_access_is_explicit(self):
        local=Request('127.0.0.1');self.assertTrue(local_editor_transport(local));self.assertFalse(secure_transport(local))
        self.assertFalse(local_editor_transport(Request('127.0.0.1','198.51.100.10')))
        self.assertFalse(secure_transport(Request('127.0.0.1',None,'https')))

class StreamTests(unittest.TestCase):
    def heartbeat(self):
        return dict(v=1,type='heartbeat',boot=1,seq=1,node='A'*64,uptime_ms=1000,queued=0,dropped=0,
                    radio={'tx_air_secs':2,'rx_air_secs':4,'noise_floor':-100})
    def packet(self):
        return dict(v=1,type='packet',boot=1,seq=2,uptime_ms=1100,ts=0,dir='rx',raw='15001234',rssi=-100,snr=2.0)
    def test_only_defined_fields_leave_boundary(self):
        heartbeat=self.heartbeat();heartbeat['extra']={'value':'ignored'};heartbeat['radio']['extra']='ignored'
        clean=normalize_frame(heartbeat,'A'*64)
        self.assertNotIn('extra',clean);self.assertNotIn('extra',clean['radio'])
        self.assertEqual(normalize_frame(self.packet(),'A'*64)['raw'],'15001234')
        heartbeat['radio']['tx_air_secs']=-1
        self.assertNotIn('radio',normalize_frame(heartbeat,'A'*64))
    def test_strict_numbers_and_raw_type(self):
        for field in ('v','boot','seq','uptime_ms','queued','dropped'):
            h=self.heartbeat();h[field]=True
            with self.subTest(field=field),self.assertRaises(ValueError):normalize_frame(h,'A'*64)
        for value in (None, {}, '01 02', 'GGGGGG'):
            p=self.packet();p['raw']=value
            with self.assertRaises(ValueError):normalize_frame(p,'A'*64)
        p=self.packet();p['rssi']=True
        with self.assertRaises(ValueError):normalize_frame(p,'A'*64)
    def test_json_shape_and_frame_budget(self):
        self.assertEqual(parse_line(b'{"v":1}\n'),{'v':1})
        with self.assertRaises(ValueError):parse_line(b'{"v":1,"v":1}')
        with self.assertRaises(ValueError):parse_line(b'{"value":NaN}')
        now=[0.0];b=FrameBudget(rate=2,burst=3,clock=lambda:now[0])
        self.assertTrue(all(b.admit() for _ in range(3)));self.assertFalse(b.admit())
        now[0]=.5;self.assertTrue(b.admit());self.assertFalse(b.admit())

class CompactRouteTests(unittest.TestCase):
    def test_stats_resolution_matches_detailed_routes(self):
        from decoder import resolve_route
        nodes={k:dict(id=k,name=k,lat=lat,lon=8) for k,lat in
               [('AA00',52),('AA11',56),('AA22',52.4),('BB00',52.1),('BB11',56),('CC00',52.2)]}
        for path in (['AA'],['AA','BB'],['AA','FF','BB'],['BB'],[]):
            for origin in (None,'BB00'):
                packet=dict(route='flood',path=path,origin=origin)
                full=resolve_route(packet,nodes,'CC00','rx')
                compact=resolve_route(packet,nodes,'CC00','rx',details=False,lookup_cache={})
                self.assertEqual(full['segments'],compact['segments'])
                self.assertEqual([(h['state'],h['node']) for h in full['hops']],
                                 [(h['state'],h['node']) for h in compact['hops']])

class WorkTests(unittest.IsolatedAsyncioTestCase):
    async def test_admission_is_bounded_and_cancel_releases_slots(self):
        b=WorkBudget(active=1,waiting=1,wait_seconds=1,run_seconds=2)
        gate=asyncio.Event();started=asyncio.Event()
        async def hold():
            async with b.reserve():started.set();await gate.wait()
        first=asyncio.create_task(hold());await started.wait()
        second=asyncio.create_task(hold());await asyncio.sleep(0)
        with self.assertRaises(web.HTTPServiceUnavailable):
            async with b.reserve():pass
        second.cancel()
        with self.assertRaises(asyncio.CancelledError):await second
        self.assertEqual(b.admitted,1)
        gate.set();await first;self.assertEqual(b.admitted,0)
        async with b.reserve():pass
    async def test_execution_deadline_releases_capacity(self):
        b=WorkBudget(active=1,waiting=0,run_seconds=.01)
        with self.assertRaises(web.HTTPServiceUnavailable):
            async with b.reserve():await asyncio.Event().wait()
        self.assertEqual(b.admitted,0)
        async with b.reserve():pass
    async def test_queue_deadline_and_handler_errors(self):
        b=WorkBudget(active=1,waiting=1,wait_seconds=.01,run_seconds=1)
        async with b.reserve():
            with self.assertRaises(web.HTTPServiceUnavailable):
                async with b.reserve():pass
            self.assertEqual(b.admitted,1)
        with self.assertRaises(RuntimeError):
            async with b.reserve():raise RuntimeError('fixture')
        self.assertEqual(b.admitted,0)

if __name__=='__main__':unittest.main()

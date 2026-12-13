import asyncio
import unittest
from types import SimpleNamespace
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from api_limits import ApiLimiter,api_limit_middleware,client_ip

class LimitTests(unittest.TestCase):
    def test_sliding_window_and_rejections_do_not_extend_it(self):
        now=[100.0];lim=ApiLimiter(clock=lambda:now[0])
        for i in range(30):
            now[0]=100+i/10
            self.assertEqual(lim.admit('one')[:2],(True,29-i))
        now[0]=105
        self.assertEqual(lim.admit('one'),(False,0,5))
        now[0]=109.99;self.assertEqual(lim.admit('one'),(False,0,1))
        now[0]=110;self.assertEqual(lim.admit('one')[:2],(True,0))
        self.assertFalse(lim.admit('one')[0]);self.assertTrue(lim.admit('two')[0])
    def test_memory_bound_does_not_evict_active_limits(self):
        now=[100.0];lim=ApiLimiter(clock=lambda:now[0],max_clients=1)
        for _ in range(30):lim.admit('one')
        self.assertFalse(lim.admit('two')[0]);self.assertFalse(lim.admit('one')[0])
        now[0]+=10;self.assertTrue(lim.admit('two')[0])
    def test_forwarded_headers_are_trusted_only_from_known_proxies(self):
        trusted={'127.0.0.1','192.0.2.2'}
        def ip(peer,xff):return client_ip(SimpleNamespace(remote=peer,headers={'X-Forwarded-For':xff}),trusted)
        self.assertEqual(ip('198.51.100.1','203.0.113.1'),'198.51.100.1')
        for forged in ('203.0.113.1','bad','bad,'*100):
            self.assertEqual(ip('127.0.0.1',forged+',198.51.100.1,192.0.2.2'),'198.51.100.1')
        self.assertEqual(ip('127.0.0.1','2001:0db8::1,192.0.2.2'),'2001:db8::1')
        self.assertEqual(ip('::ffff:198.51.100.1',''),'198.51.100.1')
        self.assertEqual(ip('127.0.0.1','198.51.100.1,192.0.2.3'),'192.0.2.3')

class HttpLimitTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now=100.0;self.calls=0
        async def handler(request):self.calls+=1;return web.json_response({'ok':True})
        app=web.Application(middlewares=[api_limit_middleware(ApiLimiter(clock=lambda:self.now),{'127.0.0.1'})])
        app.router.add_route('*','/{tail:.*}',handler)
        self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):await self.client.close()
    async def test_shared_budget_all_endpoints_methods_and_no_bypass_query(self):
        paths=('state','packets?limit=1','activity','events','hop-captcha/id.svg')
        for i in range(30):
            path=paths[i%len(paths)]
            r=await self.client.get('/api/'+path);self.assertEqual(r.status,200)
            self.assertEqual(r.headers['X-RateLimit-Remaining'],str(29-i))
            self.assertEqual(r.headers['X-RateLimit-Limit'],'30')
        r=await self.client.post('/api/hop-preferences',json={})
        self.assertEqual(r.status,429);self.assertEqual(r.headers['Retry-After'],'10')
        self.assertEqual((await r.json())['error'],'rate_limit_exceeded');self.assertEqual(self.calls,30)
        for _ in range(6):self.assertEqual((await self.client.get('/static/app.js')).status,200)
        self.now+=10;self.assertEqual((await self.client.get('/api/state')).status,200)
    async def test_parallel_requests_cannot_exceed_thirty(self):
        responses=await asyncio.gather(*(self.client.get('/api/state') for _ in range(37)))
        self.assertEqual(sum(r.status==200 for r in responses),30)
        self.assertEqual(sum(r.status==429 for r in responses),7)
    async def test_clients_behind_proxy_have_independent_budgets(self):
        for _ in range(30):await self.client.get('/api/state',headers={'X-Forwarded-For':'198.51.100.1'})
        self.assertEqual((await self.client.get('/api/state',headers={'X-Forwarded-For':'198.51.100.1'})).status,429)
        self.assertEqual((await self.client.get('/api/state',headers={'X-Forwarded-For':'198.51.100.2'})).status,200)

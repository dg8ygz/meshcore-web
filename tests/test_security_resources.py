import asyncio
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from chat_cache import ChatCache
from app import events
from hop_audit import init_audit
from live_updates import LiveUpdates


class ChatCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_shares_work_and_expires(self):
        cache=ChatCache();calls=[];request=SimpleNamespace(query={})
        async def handler(request):
            calls.append(1);await asyncio.sleep(.01);return web.json_response({'total':len(calls)})
        with patch('chat_cache.time',SimpleNamespace(monotonic=lambda:100)):
            results=await asyncio.gather(*(cache.response(request,handler) for _ in range(5)))
        self.assertEqual(len(calls),1);self.assertEqual(len({r.body for r in results}),1)
        with patch('chat_cache.time',SimpleNamespace(monotonic=lambda:116)):await cache.response(request,handler)
        self.assertEqual(len(calls),2)

    async def test_rejects_long_keys_and_bounds_bytes(self):
        cache=ChatCache()
        async def handler(request):return web.Response(body=b'x'*900000)
        with self.assertRaises(web.HTTPBadRequest):await cache.response(SimpleNamespace(query={'period':'x'*65}),handler)
        for i in range(10):await cache.response(SimpleNamespace(query={'before':str(i)}),handler)
        self.assertLessEqual(cache.bytes,4*1024*1024)
        cache.waiters=8
        with self.assertRaises(web.HTTPServiceUnavailable):await cache.response(SimpleNamespace(query={'before':'99'}),handler)


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_per_client_cap_reserves_slots_before_prepare(self):
        db=sqlite3.connect(':memory:');init_audit(db)
        board=SimpleNamespace(db=db,listeners=set(),live_updates=LiveUpdates(),status=lambda:{'healthy':True})
        app=web.Application();app['board']=board;app['sse_clients']={}
        app.router.add_get('/api/events',events)
        async with TestClient(TestServer(app)) as client:
            responses=await asyncio.gather(*(client.get('/api/events') for _ in range(5)))
            self.assertEqual(sorted(r.status for r in responses),[200,200,200,200,429])
            self.assertEqual(len(board.listeners),4)
            with patch('app.blocked_until',return_value=1):
                for queue in list(board.listeners):queue.put_nowait(('status',{},board.live_updates.cursor))
                for response in responses:await asyncio.wait_for(response.read(),2)
            self.assertFalse(board.listeners);self.assertFalse(app['sse_clients'])
        db.close()

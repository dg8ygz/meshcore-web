import json
import unittest
from types import SimpleNamespace
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from app import Board, events, live_updates
from live_updates import LiveUpdates
from api_limits import api_limit_middleware


class ReplayTests(unittest.TestCase):
    def test_initial_and_restart_request_resync(self):
        buffer = LiveUpdates()
        self.assertTrue(buffer.read(None)['resync'])
        self.assertTrue(buffer.read(LiveUpdates().cursor)['resync'])

    def test_sse_cursor_replays_only_unseen_events_in_order(self):
        buffer = LiveUpdates()
        cursor = buffer.publish('packet', {'id': 1})
        buffer.publish('status', {'healthy': True})
        buffer.publish('packet', {'id': 2})
        buffer.publish('route_preferences', {'revision': 3})
        result = buffer.read(cursor)
        self.assertEqual([x['event'] for x in result['events']], ['packet', 'route_preferences'])
        self.assertEqual(result['events'][0]['data'], {'id': 2})
        self.assertEqual(buffer.read(result['cursor'])['events'], [])

    def test_bounded_event_and_byte_retention_resync(self):
        for buffer in (LiveUpdates(max_events=2), LiveUpdates(max_bytes=30)):
            cursor = buffer.cursor
            for i in range(5):
                buffer.publish('packet', {'id': i, 'text': 'x' * 10})
            self.assertTrue(buffer.read(cursor)['resync'])
            self.assertLessEqual(buffer.bytes, buffer.max_bytes)
            self.assertLessEqual(len(buffer.entries), buffer.max_events)

    def test_50_event_pages_without_gaps(self):
        buffer = LiveUpdates()
        cursor = buffer.cursor
        for i in range(120):
            buffer.publish('packet', {'id': i})
        got = []
        while True:
            result = buffer.read(cursor)
            self.assertLessEqual(len(result['events']), 50)
            got.extend(x['data']['id'] for x in result['events'])
            cursor = result['cursor']
            if not result['more']:
                break
        self.assertEqual(got, list(range(120)))

    def test_nodes_invalidate_without_copying_catalogue(self):
        buffer = LiveUpdates()
        cursor = buffer.cursor
        buffer.publish('nodes', [{'id': 'a', 'name': 'large catalogue'}])
        self.assertEqual(buffer.read(cursor)['events'][0]['data'], {})

    def test_payload_is_snapshot_not_mutable_reference(self):
        buffer = LiveUpdates()
        cursor = buffer.cursor
        packet = {'id': 1}
        buffer.publish('packet', packet)
        packet['id'] = 999
        self.assertEqual(buffer.read(cursor)['events'][0]['data']['id'], 1)


class HttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.board = SimpleNamespace(live_updates=LiveUpdates(), listeners=set(),
                                     status=lambda: {'healthy': False, 'connected': False})
        app = web.Application(middlewares=[api_limit_middleware()])
        app['board'] = self.board
        app.router.add_get('/api/live', live_updates)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_poll_has_finite_length_no_cache_and_true_receiver_status(self):
        response = await self.client.get('/api/live')
        self.assertEqual(response.status, 200)
        body = await response.read()
        self.assertEqual(int(response.headers['Content-Length']), len(body))
        self.assertNotIn('Transfer-Encoding', response.headers)
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertFalse(json.loads(body)['status']['healthy'])

    async def test_invalid_cursor_is_400_not_500(self):
        for cursor in ('bad', '-1', 'a' * 100, '1234567890abcdef:99999999999999999999'):
            response = await self.client.get('/api/live', params={'cursor': cursor})
            self.assertEqual(response.status, 400)

    async def test_publish_queue_and_poll_use_same_id(self):
        import asyncio
        q = asyncio.Queue(maxsize=64)
        self.board.listeners.add(q)
        cursor = self.board.live_updates.cursor
        Board.publish(self.board, 'packet', {'id': 42})
        kind, data, event_id = q.get_nowait()
        response = await self.client.get('/api/live', params={'cursor': cursor})
        entry = (await response.json())['events'][0]
        self.assertEqual(entry, {'id': event_id, 'event': kind, 'data': data})

    async def test_poll_still_rate_limited(self):
        for _ in range(30):
            response = await self.client.get('/api/live')
            self.assertEqual(response.status, 200)
            await response.read()
        response = await self.client.get('/api/live')
        self.assertEqual(response.status, 429)
        self.assertIn('Retry-After', response.headers)


if __name__ == '__main__':
    unittest.main()

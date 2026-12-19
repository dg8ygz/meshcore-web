import json
import sqlite3
import time
import unittest
from types import SimpleNamespace
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from app import packets, NODE_ID
from packet_filter import normalize_filter, packet_matches


A = {'id': 'ABCD12' + '00' * 29, 'name': 'Bergstation Ähre'}
B = {'id': 'ABEF34' + '00' * 29, 'name': 'Andere Station'}
HOME = {'id': NODE_ID, 'name': 'Empfänger'}


def packet(path, assigned=None):
    hops = [{'hash': value, 'node': assigned if index == 0 else None}
            for index, value in enumerate(path)]
    hops.append({'hash': NODE_ID[:2], 'node': HOME, 'state': 'receiver'})
    return {'path': path, 'route': 'flood', 'display_route': {'hops': hops},
            'origin': None, 'advert': None}


class MatchingTests(unittest.TestCase):
    def test_hash_widths_names_and_unknown_hops(self):
        p = packet(['AB', '7788', '556677'], A)
        for value in ('ab', 'ab:cd', 'ab cd 12', '7788', '556677', 'BERGSTATION', 'ÄHRE'):
            self.assertTrue(packet_matches(p, *normalize_filter(value)), value)
        for value in ('CD12', '556688', 'Andere Station', 'abcd13'):
            self.assertFalse(packet_matches(p, *normalize_filter(value)), value)

    def test_short_unresolved_hash_does_not_prove_longer_identity(self):
        self.assertFalse(packet_matches(packet(['AB']), *normalize_filter('ABCD')))
        self.assertFalse(packet_matches(packet(['AB'], B), *normalize_filter('ABCD')))
        self.assertTrue(packet_matches(packet(['AB'], B), *normalize_filter('AB')))

    def test_unknown_direct_path_and_trace_ids(self):
        p = {'path': ['123456'], 'route': 'direct', 'trace': {'route': ['7788']}}
        self.assertTrue(packet_matches(p, *normalize_filter('1234')))
        self.assertTrue(packet_matches(p, *normalize_filter('7788')))
        self.assertFalse(packet_matches(p, *normalize_filter('Station')))

    def test_empty_and_limit(self):
        self.assertTrue(packet_matches({}, *normalize_filter('  ')))
        with self.assertRaises(ValueError):
            normalize_filter('x' * 81)


class PacketSearchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.execute('CREATE TABLE packets(id INTEGER PRIMARY KEY, received REAL, direction TEXT, data TEXT)')
        now = time.time()
        # Older matches must still be found beyond the first 100 and batch of 256.
        rows = [(1, now - 90000, 'rx', packet(['AB'], A)),
                (2, now - 100, 'rx', packet(['AB'], A)),
                (3, now - 90, 'tx', packet(['AB'], A)),
                (4, now - 80, 'rx', packet(['AB'], B))]
        rows += [(i, now - 10, 'rx', packet(['7788'])) for i in range(5, 310)]
        self.db.executemany('INSERT INTO packets VALUES(?,?,?,?)',
                            [(i, t, d, json.dumps(p)) for i, t, d, p in rows])
        self.board = SimpleNamespace(db=self.db, route_nodes={n['id']: n for n in (A, B, HOME)})
        self.board.decorate = lambda row: dict(json.loads(row['data']), id=row['id'], direction=row['direction'])
        app = web.Application()
        app['board'] = self.board
        app.router.add_get('/api/packets', packets)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.db.close()

    async def ids(self, **params):
        response = await self.client.get('/api/packets', params=params)
        self.assertEqual(response.status, 200)
        return [p['id'] for p in (await response.json())['packets']]

    async def test_history_filtered_before_limit_and_direction(self):
        self.assertEqual(await self.ids(station='ÄHRE', period='all', limit=2), [3, 2])
        self.assertEqual(await self.ids(station='abcd12', period='all', direction='rx'), [2, 1])
        self.assertEqual(await self.ids(station='Ähre', period='hour', direction='rx'), [2])
        self.assertEqual(await self.ids(station='Andere Station', period='all'), [4])

    async def test_reset_no_match_and_literal_search(self):
        self.assertEqual(len(await self.ids(station='', period='all')), 100)
        self.assertEqual(await self.ids(station='Not present'), [])
        self.assertEqual(await self.ids(station='%_'), [])
        self.assertEqual(self.board.packet_searches, 0)

    async def test_length_and_concurrency_limits(self):
        response = await self.client.get('/api/packets', params={'station': 'x' * 81})
        self.assertEqual(response.status, 400)
        self.board.packet_searches = 2
        response = await self.client.get('/api/packets', params={'station': 'AB'})
        self.assertEqual(response.status, 429)
        # Unfiltered lists remain available while searches run.
        self.assertEqual(len(await self.ids()), 100)


if __name__ == '__main__':
    unittest.main()

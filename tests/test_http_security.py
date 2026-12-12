"""Echte HTTP-Aufrufe gegen eine isolierte Anwendung mit eigener Testdatenbank.

Der Test startet weder den Funk-Collector noch externe Katalogabrufe.
Er prüft die Grenze zwischen einer URL-Zeichenfolge und einer SQLite-ID.
"""
import sqlite3
import unittest
from types import SimpleNamespace
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from app import detail


class PacketIdTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.execute('CREATE TABLE packets(id INTEGER PRIMARY KEY)')
        self.db.executemany('INSERT INTO packets VALUES (?)', [(1,), (9223372036854775807,)])
        app = web.Application()
        app['board'] = SimpleNamespace(db=self.db, decorate=lambda row, raw: dict(row))
        app.router.add_get('/api/packet/{id}', detail)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.db.close()

    async def test_invalid_ids_never_reach_sqlite_as_overflow(self):
        for value in ('99999999999999999999', '9223372036854775808', '-1', '0',
                      'invalid', '1 OR 1=1', '+1', '1.0', '١', '01'):
            with self.subTest(value=value):
                response = await self.client.get('/api/packet/' + value)
                self.assertEqual(response.status, 404)

    async def test_existing_ids_and_upper_boundary(self):
        for value in (1, 9223372036854775807):
            response = await self.client.get('/api/packet/' + str(value))
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.json(), {'id': value})

    async def test_missing_id_is_not_found(self):
        response = await self.client.get('/api/packet/2')
        self.assertEqual(response.status, 404)

    async def test_post_cannot_mutate_packet(self):
        response = await self.client.post('/api/packet/1', json={'id': 2})
        self.assertEqual(response.status, 405)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM packets').fetchone()[0], 2)

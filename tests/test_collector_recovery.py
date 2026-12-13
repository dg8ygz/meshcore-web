"""Regression: active chat cursors must not kill the Ethernet collector."""
import asyncio
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from app import Board

class CleanupTests(unittest.TestCase):
    def test_active_reader_defers_checkpoint_without_losing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            db=sqlite3.connect(str(Path(directory)/'test.sqlite'))
            db.executescript('PRAGMA journal_mode=WAL; CREATE TABLE packets(id INTEGER PRIMARY KEY,received REAL); CREATE TABLE observed_hashes(hash TEXT PRIMARY KEY,last_seen REAL);')
            now=time.time()
            db.executemany('INSERT INTO packets VALUES (?,?)',[(i,now) for i in range(1,5)])
            db.commit()
            reader=db.execute('SELECT * FROM packets');reader.fetchone()
            with self.assertRaises(sqlite3.OperationalError):db.execute('PRAGMA wal_checkpoint(PASSIVE)')
            board=SimpleNamespace(db=db,last_cleanup=0,observed={'AB':now})
            Board.cleanup(board)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM packets').fetchone()[0],4)
            self.assertEqual(db.execute('SELECT hash FROM observed_hashes').fetchone()[0],'AB')
            reader.close();board.last_cleanup=0;Board.cleanup(board)
            db.close()

class CollectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_unexpected_error_is_logged_and_reconnects(self):
        reader=SimpleNamespace(readline=AsyncMock(return_value=b'{}\n'))
        writer=SimpleNamespace(close=Mock(),wait_closed=AsyncMock())
        attempts=0
        async def connect(*args,**kwargs):
            nonlocal attempts
            attempts+=1
            if attempts==2:raise asyncio.CancelledError
            return reader,writer
        board=SimpleNamespace(watchdog=Mock(),connected=False,heartbeat={},last_heartbeat=time.time(),
            publish=Mock(),status=lambda:{},cleanup=Mock(side_effect=RuntimeError('test failure')))
        board.receive=lambda obj:setattr(board,'last_heartbeat',time.time())
        with patch('app.asyncio.open_connection',side_effect=connect),patch('app.asyncio.sleep',new=AsyncMock()),self.assertLogs('meshcore',level='ERROR'):
            with self.assertRaises(asyncio.CancelledError):await Board.collector(board)
        self.assertEqual(attempts,2);writer.close.assert_called_once()
        self.assertFalse(board.connected)

class StreamIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_tcp_stream_recovers_after_watchdog_timeout(self):
        from collector_watchdog import CollectorWatchdog
        now=[1000.0];connections=[];second=asyncio.Event()
        async def handler(reader,writer):
            connections.append(writer)
            heartbeat={'v':1,'type':'heartbeat','boot':1,'seq':0,'node':'A'*64,
                       'uptime_ms':1,'queued':0,'dropped':0}
            writer.write((json.dumps(heartbeat)+'\n').encode());await writer.drain()
            if len(connections)==2:second.set()
            try:await reader.read()
            finally:writer.close();await writer.wait_closed()
        server=await asyncio.start_server(handler,'127.0.0.1',0)
        with tempfile.TemporaryDirectory() as directory,patch('app.DB_PATH',Path(directory)/'db.sqlite'),patch('app.NODE_ID','A'*64),patch('app.RAK_HOST','127.0.0.1'),patch('app.RAK_PORT',server.sockets[0].getsockname()[1]),patch('collector_watchdog.notify_systemd'):
            board=Board();board.watchdog=CollectorWatchdog(interval=.005,clock=lambda:now[0])
            task=asyncio.create_task(board.watchdog.run(board.collector))
            try:
                async def healthy():
                    while not board.status()['healthy']:await asyncio.sleep(.005)
                await asyncio.wait_for(healthy(),1)
                now[0]+=301
                await asyncio.wait_for(second.wait(),1)
                await asyncio.wait_for(healthy(),1)
                self.assertEqual(board.watchdog.restarts,1)
                self.assertEqual(board.watchdog.status()['idle_seconds'],0)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
                board.db.close()
                for writer in connections:writer.close()
                server.close();await server.wait_closed()

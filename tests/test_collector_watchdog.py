import asyncio
import unittest
from unittest.mock import patch
from collector_watchdog import CollectorWatchdog

class TimerTests(unittest.TestCase):
    def test_only_first_connection_arms_and_valid_data_feeds(self):
        now=[0.0];w=CollectorWatchdog(clock=lambda:now[0])
        now[0]=10000;w.data();self.assertFalse(w.expired());self.assertFalse(w.status()['armed'])
        w.connected();now[0]+=300;self.assertFalse(w.expired())
        now[0]+=.01;w.connected();self.assertTrue(w.expired())
        w.retry_after=now[0]+300;self.assertFalse(w.expired())
        self.assertEqual(w.status()['idle_seconds'],300.0)
        now[0]+=301;self.assertTrue(w.expired())
        w.data();self.assertFalse(w.expired());self.assertEqual(w.status()['idle_seconds'],0)

class SupervisorTests(unittest.IsolatedAsyncioTestCase):
    async def test_stalled_reader_is_cancelled_and_restarted(self):
        w=CollectorWatchdog(timeout=.03,interval=.005)
        calls=0;cancelled=asyncio.Event();restarted=asyncio.Event()
        async def collect():
            nonlocal calls
            calls+=1;w.connected()
            if calls>1:restarted.set()
            try:await asyncio.Event().wait()
            finally:cancelled.set()
        with patch('collector_watchdog.notify_systemd') as notify:
            task=asyncio.create_task(w.run(collect))
            try:
                await asyncio.wait_for(restarted.wait(),1)
                self.assertTrue(cancelled.is_set());self.assertEqual(w.restarts,1)
                self.assertTrue(notify.called)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
    async def test_unarmed_silent_reader_does_not_restart(self):
        w=CollectorWatchdog(timeout=.01,interval=.005)
        async def collect():await asyncio.Event().wait()
        task=asyncio.create_task(w.run(collect))
        try:
            await asyncio.sleep(.05);self.assertEqual(w.restarts,0)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
    async def test_crashed_task_restarts_immediately_without_waiting_five_minutes(self):
        w=CollectorWatchdog(interval=.005);restarted=asyncio.Event();calls=0
        async def collect():
            nonlocal calls
            calls+=1
            if calls==1:raise RuntimeError('test crash')
            restarted.set();await asyncio.Event().wait()
        task=asyncio.create_task(w.run(collect))
        try:
            await asyncio.wait_for(restarted.wait(),1);self.assertEqual(w.restarts,1)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task

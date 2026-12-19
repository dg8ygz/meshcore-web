"""Global, bounded admission and deadlines for expensive read-only requests."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager
from aiohttp import web

log = logging.getLogger('meshcore')
HEAVY_PATHS = {'/api/state', '/api/activity', '/api/groups', '/api/packets', '/api/stats'}


class WorkBudget:
    def __init__(self, active=2, waiting=4, wait_seconds=2, run_seconds=30):
        self.slots = asyncio.Semaphore(active)
        self.capacity = active + waiting
        self.admitted = 0
        self.wait_seconds = wait_seconds
        self.run_seconds = run_seconds
        self.rejected = self.timed_out = 0
        self.last_log = 0

    def notice(self, reason):
        if reason == 'busy': self.rejected += 1
        else: self.timed_out += 1
        now = time.monotonic()
        if now - self.last_log >= 30:
            log.warning('API-Arbeitslimit: Grund=%s, abgewiesen=%d, Zeitlimit=%d',
                        reason, self.rejected, self.timed_out)
            self.last_log = now

    @asynccontextmanager
    async def reserve(self):
        if self.admitted >= self.capacity:
            self.notice('busy')
            raise web.HTTPServiceUnavailable(text='Auswertung ausgelastet. Bitte kurz warten.',
                                             headers={'Retry-After': '5', 'Cache-Control': 'no-store'})
        self.admitted += 1
        acquired = False
        try:
            try:
                async with asyncio.timeout(self.wait_seconds):
                    await self.slots.acquire()
                acquired = True
            except TimeoutError:
                self.notice('busy')
                raise web.HTTPServiceUnavailable(text='Auswertung ausgelastet. Bitte kurz warten.',
                                                 headers={'Retry-After': '5', 'Cache-Control': 'no-store'}) from None
            deadline = asyncio.timeout(self.run_seconds)
            try:
                async with deadline:
                    yield
            except TimeoutError:
                if not deadline.expired():
                    raise
                self.notice('timeout')
                raise web.HTTPServiceUnavailable(text='Auswertung hat das Zeitlimit erreicht. Bitte den Zeitraum verkleinern.',
                                                 headers={'Retry-After': '5', 'Cache-Control': 'no-store'}) from None
        finally:
            if acquired: self.slots.release()
            self.admitted -= 1


def work_limit_middleware(budget=None):
    budget = budget if budget is not None else WorkBudget()

    @web.middleware
    async def middleware(request, handler):
        heavy = request.path in HEAVY_PATHS or request.path.startswith('/api/packet/')
        if request.method not in ('GET', 'HEAD') or not heavy:
            return await handler(request)
        async with budget.reserve():
            return await handler(request)
    return middleware

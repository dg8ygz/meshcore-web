"""Bound aggregate chat scans and share short-lived responses across readers."""
import asyncio
import time
from collections import OrderedDict
from aiohttp import web


class ChatCache:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.waiters = 0
        self.values = OrderedDict()
        self.bytes = 0

    async def response(self, request, handler):
        keys = ('period','direction','show_encrypted','channel','limit','snapshot','before')
        key = tuple(request.query.get(k, '') for k in keys)
        if any(len(value)>64 for value in key):
            raise web.HTTPBadRequest(text='Ungültiger Filter')
        now = time.monotonic()
        for old in list(self.values):
            if self.values[old][0]<=now:
                self.bytes -= len(self.values.pop(old)[1])
        if key in self.values:
            return self.make_response(self.values[key][1])
        if self.waiters>=8:
            raise web.HTTPServiceUnavailable(text='Chat-Auswertung ausgelastet.',headers={'Retry-After':'15'})
        self.waiters += 1
        try:
            async with self.lock:
                cached = self.values.get(key)
                if cached and cached[0]>time.monotonic():
                    return self.make_response(cached[1])
                response = await handler(request)
                body = response.body
                if response.status==200 and body is not None and len(body)<=1024*1024:
                    previous = self.values.pop(key, None)
                    if previous:self.bytes-=len(previous[1])
                    self.values[key]=(time.monotonic()+15,body)
                    self.bytes+=len(body)
                    while len(self.values)>32 or self.bytes>4*1024*1024:
                        self.bytes-=len(self.values.popitem(last=False)[1][1])
                return response
        finally:
            self.waiters-=1

    @staticmethod
    def make_response(body):
        return web.Response(body=body,content_type='application/json',headers={'Cache-Control':'no-store'})

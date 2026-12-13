"""Per-client sliding-window API limit; only configured proxies may forward IPs."""
from collections import deque
import ipaddress
import math
import os
import time
from aiohttp import web

LIMIT=30
WINDOW=10.0

def address(value):
    try:
        ip=ipaddress.ip_address(value.strip())
        return str(ip.ipv4_mapped) if isinstance(ip,ipaddress.IPv6Address) and ip.ipv4_mapped else str(ip)
    except (ValueError,AttributeError):return None

def trusted_proxies():
    values=os.environ.get('MESHCORE_TRUSTED_PROXIES','127.0.0.1,::1').split(',')
    result=set()
    for value in values:
        ip=address(value)
        if ip is None:raise ValueError('MESHCORE_TRUSTED_PROXIES benötigt einzelne gültige IP-Adressen')
        result.add(ip)
    return result

def client_ip(request,trusted):
    peer=address(request.remote) or 'unknown'
    if peer not in trusted:return peer
    forwarded=request.headers.get('X-Forwarded-For','')
    if not forwarded:return peer
    # Ignore anything left of the first untrusted hop, including forged garbage.
    for value in reversed(forwarded.rsplit(',',32)):
        if peer not in trusted:break
        hop=address(value)
        if hop is None:break
        peer=hop
    return peer

class ApiLimiter:
    def __init__(self,clock=time.monotonic,max_clients=10000):
        self.clock=clock;self.max_clients=max_clients;self.clients={};self.last_sweep=0
    def admit(self,ip):
        now=self.clock()
        if now-self.last_sweep>=WINDOW or len(self.clients)>=self.max_clients:
            self.clients={key:q for key,q in self.clients.items() if q and q[-1]>now-WINDOW}
            self.last_sweep=now
        q=self.clients.get(ip)
        if q is None:
            if len(self.clients)>=self.max_clients:return False,0,10
            q=self.clients[ip]=deque()
        while q and q[0]<=now-WINDOW:q.popleft()
        if len(q)>=LIMIT:return False,0,max(1,math.ceil(q[0]+WINDOW-now))
        q.append(now)
        return True,LIMIT-len(q),max(1,math.ceil(q[0]+WINDOW-now))

def api_limit_middleware(limiter=None,trusted=None):
    limiter=limiter if limiter is not None else ApiLimiter()
    trusted=trusted if trusted is not None else trusted_proxies()
    @web.middleware
    async def middleware(request,handler):
        if request.path!='/api' and not request.path.startswith('/api/'):
            return await handler(request)
        allowed,remaining,retry=limiter.admit(client_ip(request,trusted))
        headers={'X-RateLimit-Limit':str(LIMIT),'X-RateLimit-Remaining':str(remaining),
                 'X-RateLimit-Window':'10'}
        if not allowed:
            headers.update({'Retry-After':str(retry),'Cache-Control':'no-store'})
            return web.json_response({'error':'rate_limit_exceeded','message':f'Maximal {LIMIT} API-Anfragen pro 10 Sekunden je IP-Adresse.','retry_after':retry},status=429,headers=headers)
        response=await handler(request)
        # SSE sends headers inside the handler; don't mutate prepared responses.
        if not response.prepared:response.headers.update(headers)
        return response
    return middleware

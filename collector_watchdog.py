"""Supervise the stream task; systemd covers a stalled event loop/supervisor."""
import asyncio
import contextlib
import logging
import os
import socket
import time

log=logging.getLogger('meshcore')

def notify_systemd():
    address=os.environ.get('NOTIFY_SOCKET')
    if not address:return
    if address.startswith('@'):address='\0'+address[1:]
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(b'WATCHDOG=1',address)
    except OSError:
        log.warning('systemd-Watchdog konnte nicht benachrichtigt werden',exc_info=True)

class CollectorWatchdog:
    def __init__(self,timeout=300,interval=5,clock=time.monotonic):
        self.timeout=timeout;self.interval=interval;self.clock=clock
        self.last_progress=None;self.retry_after=None;self.restarts=0;self.last_reason=None
    def connected(self):
        # Only the FIRST connection arms the timer. Reconnects do not feed it.
        if self.last_progress is None:self.last_progress=self.clock()
    def data(self):
        if self.last_progress is not None:
            self.last_progress=self.clock();self.retry_after=None
    def expired(self):
        now=self.clock()
        return (self.last_progress is not None and now-self.last_progress>self.timeout
                and (self.retry_after is None or now>=self.retry_after))
    def status(self):
        return {'armed':self.last_progress is not None,'timeout_seconds':self.timeout,
                'idle_seconds':None if self.last_progress is None else round(max(0,self.clock()-self.last_progress),1),
                'restarts':self.restarts,'last_reason':self.last_reason}
    async def stop(self,task):
        task.cancel()
        done,_=await asyncio.wait({task},timeout=5)
        if not done:
            # Stop feeding systemd: process restart is needed if cancellation hangs.
            raise RuntimeError('Collector reagiert nicht auf Abbruch; Prozess-Watchdog übernimmt')
        with contextlib.suppress(asyncio.CancelledError,Exception):task.result()
    async def run(self,factory):
        task=asyncio.create_task(factory(),name='meshcore-stream')
        try:
            while True:
                notify_systemd()
                await asyncio.wait({task},timeout=self.interval)
                if not task.done() and not self.expired():continue
                if task.done():
                    reason='Empfangsschleife unerwartet beendet'
                    try:task.result()
                    except asyncio.CancelledError:pass
                    except Exception:log.exception(reason)
                else:reason='Seit mehr als fünf Minuten keine gültigen Streamdaten'
                log.error('Collector-Watchdog: %s; Empfangsschleife wird neu gestartet',reason)
                await self.stop(task)
                self.restarts+=1;self.last_reason=reason
                # Limit recovery attempts to one per timeout even while offline.
                self.retry_after=self.clock()+self.timeout
                await asyncio.sleep(min(3,self.interval))
                task=asyncio.create_task(factory(),name='meshcore-stream')
        finally:
            await self.stop(task)

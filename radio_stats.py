"""Radio airtime counters carried in the existing RAK heartbeat."""
import time

class RadioStats:
    def __init__(self):self.current={};self.error=None;self.previous=None
    def record(self,value,boot,now=None):
        now=time.time() if now is None else now
        result=dict(value,updated=now,boot=boot,window_seconds=None,tx_percent=None,rx_percent=None)
        old=self.previous
        if old and boot is not None and old['boot']==boot and 30<=now-old['updated']<=180:
            elapsed=now-old['updated'];tx=value['tx_air_secs']-old['tx_air_secs'];rx=value['rx_air_secs']-old['rx_air_secs']
            if 0<=tx<=elapsed+2 and 0<=rx<=elapsed+2:
                result.update(window_seconds=elapsed,tx_percent=round(100*tx/elapsed,1),rx_percent=round(100*rx/elapsed,1))
        self.previous=result;self.current=result;self.error=None
    def status(self):return dict(self.current,error=self.error,stale=not self.current or time.time()-self.current['updated']>150)

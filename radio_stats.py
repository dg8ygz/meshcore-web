# DIE FUNKZEIT: aus Gerätezählern einen Anteil berechnen
# Der Heartbeat enthält aufsummierte Sende- und Empfangssekunden des eigenen RAK.
# Beispiel: 6 zusätzliche Sendesekunden in 60 Sekunden ergeben 10 % TX-Airtime.
# Das misst die Aktivität dieses Geräts, NICHT die gesamte Kanalbelegung.
# Nach Neustart, Rücksprung oder ungeeignetem Messabstand gibt es keinen Prozentwert.

"""Radio airtime counters carried in the existing RAK heartbeat."""
import time

class RadioStats:
    # Mit einem leeren Messstand beginnen; es gibt noch keinen Vergleichswert.
    def __init__(self):self.current={};self.error=None;self.previous=None
    # Den neuen Zählerstand mit dem vorherigen desselben Gerätestarts vergleichen.
    # Nur Abstände zwischen 30 und 180 Sekunden und plausible Differenzen verwenden.
    def record(self,value,boot,now=None):
        now=time.time() if now is None else now
        result=dict(value,updated=now,boot=boot,window_seconds=None,tx_percent=None,rx_percent=None)
        old=self.previous
        if old and boot is not None and old['boot']==boot and 30<=now-old['updated']<=180:
            elapsed=now-old['updated'];tx=value['tx_air_secs']-old['tx_air_secs'];rx=value['rx_air_secs']-old['rx_air_secs']
            if 0<=tx<=elapsed+2 and 0<=rx<=elapsed+2:
                result.update(window_seconds=elapsed,tx_percent=round(100*tx/elapsed,1),rx_percent=round(100*rx/elapsed,1))
        self.previous=result;self.current=result;self.error=None
    # Den letzten Messstand samt Alter ausgeben. Nach 150 Sekunden
    # gilt er als veraltet und soll nicht als aktueller Messwert erscheinen.
    def status(self):return dict(self.current,error=self.error,stale=not self.current or time.time()-self.current['updated']>150)

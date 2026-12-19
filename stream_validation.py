"""Bound and normalize telemetry before it reaches storage, health or browsers.

This validates data, not the identity of the TCP peer. Device-side IP restrictions
and network isolation remain necessary for the unencrypted device stream.
"""
import json
import math
import re
import time

MAX_LINE = 4096
UINT32 = 0xffffffff


def unsigned(value, maximum=UINT32):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('Ungültiger Stream-Zähler')
    return value


def reject_constant(value):
    raise ValueError('Nicht endlicher JSON-Wert im Gerätestream')


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Doppeltes Feld im Gerätestream')
        result[key] = value
    return result


def parse_line(line):
    if not isinstance(line, bytes) or len(line) > MAX_LINE:
        raise ValueError('Gerätezeile zu lang')
    try:
        return json.loads(line, parse_constant=reject_constant, object_pairs_hook=unique_fields)
    except RecursionError:
        raise ValueError('Gerätezeile zu tief verschachtelt') from None


def normalize_frame(obj, node_id):
    if not isinstance(obj, dict) or type(obj.get('v')) is not int or obj['v'] != 1:
        raise ValueError('Unbekanntes Streamformat')
    kind = obj.get('type')
    if kind not in ('heartbeat', 'packet'):
        raise ValueError('Unbekannter Streamtyp')
    result = dict(v=1, type=kind, boot=unsigned(obj.get('boot')),
                  seq=unsigned(obj.get('seq')), uptime_ms=unsigned(obj.get('uptime_ms')))
    if kind == 'heartbeat':
        if obj.get('node') != node_id:
            raise ValueError('Geräteidentität stimmt nicht überein')
        result.update(node=node_id, queued=unsigned(obj.get('queued'), 64), dropped=unsigned(obj.get('dropped')))
        if 'reset_reason' in obj:
            result['reset_reason'] = unsigned(obj['reset_reason'])
        radio = obj.get('radio')
        if isinstance(radio, dict):
            try:
                clean = {k: unsigned(radio.get(k), 4294967) for k in ('tx_air_secs', 'rx_air_secs')}
            except ValueError:
                clean = None  # Bad optional measurements do not invalidate a heartbeat.
            if clean is not None:
                noise = radio.get('noise_floor')
                clean['noise_floor'] = (noise if type(noise) in (int, float) and math.isfinite(noise)
                                        and -200 <= noise < 0 else None)
                result['radio'] = clean
        watchdog = obj.get('watchdog')
        if isinstance(watchdog, dict) and type(watchdog.get('armed')) is bool:
            try:
                timeout = unsigned(watchdog.get('timeout_secs'), 3600)
                idle = unsigned(watchdog.get('idle_ms'))
                if timeout:
                    result['watchdog'] = dict(armed=watchdog['armed'], timeout_secs=timeout, idle_ms=idle)
            except ValueError:
                pass
        return result
    if obj.get('dir') not in ('rx', 'tx'):
        raise ValueError('Ungültige Richtung')
    raw = obj.get('raw')
    if not isinstance(raw, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}){3,255}', raw):
        raise ValueError('Ungültige Rohpaketdarstellung')
    result.update(dir=obj['dir'], ts=unsigned(obj.get('ts')), raw=raw.upper())
    for key in ('rssi', 'snr'):
        value = obj.get(key)
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or not -250 <= value <= 100):
            raise ValueError('Ungültiger Signalwert')
        result[key] = value
    return result


class FrameBudget:
    """Allow the 64-record device backlog, cap sustained parsing/database work."""
    def __init__(self, rate=50, burst=128, clock=time.monotonic):
        self.rate = rate; self.burst = burst; self.clock = clock
        self.tokens = float(burst); self.previous = clock()

    def admit(self):
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + max(0, now - self.previous) * self.rate)
        self.previous = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True

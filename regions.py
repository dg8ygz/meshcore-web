"""Display publicly configured MeshCore routing regions; no private key lookup.

Matches RegionMap/TransportKeyStore in the installed repeater source. These are
routing labels, not chat channels or evidence of a sender's geographic location.
"""
import hashlib
import hmac
import re
from functools import lru_cache

PUBLIC_REGIONS = ('de', 'de-mi', 'de-mitte', 'de-ni', 'de-ni-os',
                  'de-nord', 'de-nw', 'de-nw-owl', 'de-west')
PUBLIC_KEYS = tuple((name, hashlib.sha256(('#'+name).encode()).digest()[:16])
                    for name in PUBLIC_REGIONS)


def region_label(region):
    status = region.get('status')
    if status == 'known':
        return region['names'][0]
    return {'unscoped': 'Ohne Region', 'unknown': 'Unbekannt',
            'ambiguous': 'Mehrdeutig'}.get(status, 'Nicht auswertbar')


@lru_cache(maxsize=4096)
def _decode_region(raw_hex):
    unavailable = ('unavailable', (), None)
    if not isinstance(raw_hex, str) or not re.fullmatch(r'(?:[0-9a-fA-F]{2}){3,255}', raw_hex):
        return unavailable
    raw = bytes.fromhex(raw_hex)
    header = raw[0]
    if header >> 6:
        return unavailable
    route = header & 3
    kind = (header >> 2) & 15
    pos = 5 if route in (0, 3) else 1
    if len(raw) <= pos:
        return unavailable
    plen = raw[pos]
    width = (plen >> 6) + 1
    size = plen if kind == 9 and route in (2, 3) else width * (plen & 63)
    offset = pos + 1 + size
    if width == 4 or size > 64 or not offset < len(raw) <= offset + 184:
        return unavailable
    if route in (1, 2):
        return ('unscoped', (), None)
    code = int.from_bytes(raw[1:3], 'little')
    if code == 0:
        return ('unscoped', (), '0000')
    message = bytes([kind]) + raw[offset:]
    matches = []
    for name, key in PUBLIC_KEYS:
        candidate = int.from_bytes(hmac.digest(key, message, 'sha256')[:2], 'little')
        candidate = 1 if candidate == 0 else 65534 if candidate == 65535 else candidate
        if candidate == code:
            matches.append(name)
    return ('known' if len(matches) == 1 else 'ambiguous' if matches else 'unknown',
            tuple(matches), f'{code:04X}')


def decode_region(raw_hex):
    # Return fresh containers so callers cannot mutate cached values.
    if not isinstance(raw_hex, str):
        return dict(status='unavailable', names=[], code=None)
    status, names, code = _decode_region(raw_hex)
    return dict(status=status, names=list(names), code=code)

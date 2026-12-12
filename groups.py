"""Read-only group-message archive; only known public channels are decoded."""
import hashlib
import hmac
import json
import os
import re
import struct
import time
from functools import lru_cache
from aiohttp import web
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from decoder import decode

# MeshCore's documented PUBLIC channel key, not a device/private identity.
PUBLIC_KEY=bytes.fromhex('8b3387e9c5cdea6ac9e5edbaa115cd72')

def public_channels():
    channels=[('Public',PUBLIC_KEY)]
    for name in dict.fromkeys(os.environ.get('MESHCORE_PUBLIC_CHANNELS','').split(',')):
        name=name.strip().lower()
        if re.fullmatch(r'#[a-z0-9_-]{1,31}',name) and name not in {n for n,k in channels}:
            channels.append((name,hashlib.sha256(name.encode()).digest()[:16]))
        if len(channels)>=33:break
    return tuple(channels)

@lru_cache(maxsize=2048)
def group_content(raw,channels):
    result={'status':'encrypted','channel_hash':None,'channel':None,'sender':None,'text':None,'sent_at':None}
    try:
        packet=decode(raw)
        if packet['kind']!=5:return dict(result,status='invalid')
        data=bytes.fromhex(raw);offset=5 if data[0]&3 in (0,3) else 1
        path=data[offset];payload=data[offset+1+((path>>6)+1)*(path&63):]
        if len(payload)<19 or (len(payload)-3)%16:return dict(result,status='invalid')
        result['channel_hash']=payload[:1].hex().upper()
        mac,ciphertext=payload[1:3],payload[3:]
        matches=[]
        for name,key in channels:
            if hashlib.sha256(key).digest()[0]!=payload[0]:continue
            expected=hmac.digest(key.ljust(32,b'\0'),ciphertext,'sha256')[:2]
            if not hmac.compare_digest(mac,expected):continue
            ctx=Cipher(algorithms.AES(key),modes.ECB()).decryptor()
            plain=ctx.update(ciphertext)+ctx.finalize()
            if len(plain)<5 or plain[4]>>2:continue
            body=plain[5:].rstrip(b'\0')
            try:text=body.decode('utf-8')
            except UnicodeError:continue
            if not text or any(ord(c)<32 and c not in '\n\r\t' for c in text):continue
            sender,sep,message=text.partition(': ')
            matches.append(dict(result,status='decoded',channel=name,sender=sender if sep else None,
                                text=message if sep else text,sent_at=struct.unpack_from('<I',plain)[0]))
        # A channel hash/MAC collision must not silently choose an identity.
        if len(matches)==1:return matches[0]
        return result
    except (ValueError,TypeError,UnicodeError,IndexError):return dict(result,status='invalid')

def positive_int(query,key,default,maximum=9223372036854775807):
    value=query.get(key,str(default))
    if not re.fullmatch(r'[1-9][0-9]{0,18}',value) or int(value)>maximum:
        raise web.HTTPBadRequest(text='Ungültiger Parameter: '+key)
    return int(value)

async def groups_api(request):
    b=request.app['board'];q=request.query
    period=q.get('period','hour');direction=q.get('direction','all')
    if period not in ('hour','day','week','all') or direction not in ('all','rx','tx'):
        raise web.HTTPBadRequest(text='Ungültiger Filter')
    limit=positive_int(q,'limit',50,100)
    latest=b.db.execute('SELECT COALESCE(MAX(id),0) FROM packets').fetchone()[0]
    snapshot=positive_int(q,'snapshot',max(1,latest))
    before=positive_int(q,'before',9223372036854775807)
    duration={'hour':3600,'day':86400,'week':604800,'all':None}[period]
    clauses=['kind=5','id<=?'];args=[snapshot]
    if duration:clauses.append('received>=?');args.append(time.time()-duration)
    if direction!='all':clauses.append('direction=?');args.append(direction)
    where=' AND '.join(clauses)
    rows=b.db.execute('SELECT hash,MAX(id) last_id,MIN(received) first_seen,MAX(received) last_seen,'
        'COUNT(*) copies,SUM(direction="rx") rx,SUM(direction="tx") tx '
        'FROM packets WHERE '+where+' GROUP BY hash HAVING MAX(id)<? ORDER BY last_id DESC LIMIT ?',
        args+[before,limit+1]).fetchall()
    more=len(rows)>limit;messages=[];channels=public_channels()
    for row in rows[:limit]:
        row=dict(row);saved=b.db.execute('SELECT data,direction FROM packets WHERE id=?',(row['last_id'],)).fetchone()
        packet=json.loads(saved['data'])
        row.update(group_content(packet.get('raw',''),channels))
        row.update(direction=saved['direction'],rssi=packet.get('rssi'),snr=packet.get('snr'),hops=len(packet.get('path',[])))
        messages.append(row)
    totals=b.db.execute('SELECT COUNT(*) copies,COUNT(DISTINCT hash) messages FROM packets WHERE '+where,args).fetchone()
    return web.json_response({'messages':messages,'total_messages':totals['messages'],'total_copies':totals['copies'],
        'snapshot':snapshot,'next_before':messages[-1]['last_id'] if more else None,
        'public_channels':[name for name,key in channels],'healthy':b.status()['healthy']})

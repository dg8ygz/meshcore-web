"""MeshCore v1 wire decoder, matching repeater-v1.19.0 (a292187)."""
import hashlib
import math
import struct
from functools import lru_cache
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
TYPES={0:'Anfrage',1:'Antwort',2:'Direktnachricht',3:'Bestätigung',4:'Knoteninfo',5:'Gruppennachricht',6:'Gruppendaten',7:'Anonyme Anfrage',8:'Pfadantwort',9:'Trace',10:'Mehrteilig',11:'Steuerung',15:'Benutzerdefiniert'}
MAP_RADIUS_KM=1000
HOP_RADIUS_KM=300

def distance_km(a,b):
    """Great-circle distance; missing/invalid coordinates are not a zero distance."""
    if not a or not b:return None
    coords=[a.get('lat'),a.get('lon'),b.get('lat'),b.get('lon')]
    if any(type(v) not in (int,float,type(None)) for v in coords):return None
    return coordinate_distance(*coords)

@lru_cache(maxsize=65536)
def coordinate_distance(lat_a,lon_a,lat_b,lon_b):
    coords=(lat_a,lon_a,lat_b,lon_b)
    if any(v is None or not math.isfinite(v) for v in coords):return None
    if any(abs(v)>limit for v,limit in zip(coords,(90,180,90,180))):return None
    lat1,lon1,lat2,lon2=map(math.radians,coords)
    h=math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371.0088*2*math.asin(math.sqrt(max(0,min(1,h))))

def outside_map_radius(node,receiver):
    distance=distance_km(node,receiver)
    return distance is not None and distance>MAP_RADIUS_KM

def decode(raw_hex):
    if not isinstance(raw_hex,str) or len(raw_hex)>510 or len(raw_hex)%2:
        raise ValueError('Ungültige Paketlänge')
    try: raw=bytes.fromhex(raw_hex)
    except ValueError: raise ValueError('Ungültige Hexdaten') from None
    if len(raw)<3: raise ValueError('Paket zu kurz')
    header=raw[0]; route=header&3; kind=(header>>2)&15; version=header>>6
    result={'kind':kind,'label':TYPES.get(kind,'Unbekannt'),'route':'flood' if route in (0,1) else 'direct','version':version,'encrypted':kind in (0,1,2,5,6,7,8),'path':[],'advert':None,'origin':None}
    if version: raise ValueError('Noch nicht unterstützte Paketversion')
    pos=5 if route in (0,3) else 1
    if len(raw)<=pos: raise ValueError('Transportkopf unvollständig')
    plen=raw[pos]; pos+=1
    width=(plen>>6)+1; count=plen&63; size=width*count
    if width==4 or size>64 or len(raw)<=pos+size: raise ValueError('Ungültiger oder abgeschnittener Pfad')
    result['path']=[raw[pos+i:pos+i+width].hex().upper() for i in range(0,size,width)]
    payload=raw[pos+size:]
    if len(payload)>184: raise ValueError('Nutzdaten zu lang')
    # Group RX/TX copies by type and payload, independent of growing flood path.
    result['packet_hash']=hashlib.sha256(bytes([kind])+payload).hexdigest()[:24]
    if kind==4:
        if len(payload)<101: raise ValueError('Knoteninfo unvollständig')
        key=payload[:32]; stamp=struct.unpack_from('<I',payload,32)[0]; sig=payload[36:100]; app=payload[100:]
        try: Ed25519PublicKey.from_public_bytes(key).verify(sig,key+payload[32:36]+app)
        except (InvalidSignature,ValueError):
            result['advert_error']='Signatur ungültig';return result
        flags=app[0]; i=1; lat=lon=None
        if flags&0x10:
            if len(app)<i+8: raise ValueError('Koordinaten unvollständig')
            lat,lon=struct.unpack_from('<ii',app,i);lat/=1e6;lon/=1e6;i+=8
            if not (-90<=lat<=90 and -180<=lon<=180): raise ValueError('Koordinaten außerhalb des Wertebereichs')
            if lat==0 and lon==0: lat=lon=None
        if flags&0x20: i+=2
        if flags&0x40: i+=2
        if i>len(app): raise ValueError('Knotenmerkmale unvollständig')
        name=app[i:].decode('utf-8',errors='replace') if flags&0x80 else key.hex()[:12]
        name=''.join(c for c in name if c.isprintable())[:80]
        result['origin']=key.hex().upper()
        result['advert']={'id':result['origin'],'name':name,'lat':lat,'lon':lon,'role':flags&15,'advert_ts':stamp,'verified':True}
    return result

def resolve_route(packet,nodes,receiver_id,direction,index=None):
    """Never bridge missing/ambiguous hops; direct routes are not RX history."""
    if packet.get('route')!='flood': return {'hops':[], 'segments':[], 'note':'Direktroute: keine beobachtete Wegstrecke'}
    hops=[];receiver=nodes.get(receiver_id);short_candidates={}
    if packet.get('origin'):
        n=nodes.get(packet['origin'])
        hops.append({'hash':packet['origin'][:8],'node':n,'state':'signed' if n else 'unknown'})
    for prefix in packet.get('path',[]):
        candidates=index.get(prefix,[]) if index is not None else [n for k,n in nodes.items() if k.startswith(prefix)]
        known=prefix in index if index is not None else bool(candidates)
        # Restrict known locations before resolving. Unknown locations remain
        # candidates: without coordinates they cannot be ruled out geographically.
        found=[n for n in candidates if not outside_map_radius(n,receiver)]
        state='probable' if len(found)==1 else 'ambiguous' if len(found)>1 else 'out_of_range' if known else 'unknown'
        hops.append({'hash':prefix,'node':found[0] if len(found)==1 else None,'state':state,'candidates':len(found)})
        if len(prefix)==2 and len(found)>1:
            short_candidates[len(hops)-1]=found
    for hop in hops:
        if outside_map_radius(hop.get('node'),receiver):
            hop.update(node=None,state='out_of_range')
    if direction=='rx': hops.append({'hash':receiver_id[:8],'node':nodes.get(receiver_id),'state':'receiver'})
    # Bound one-byte hypotheses by immediately adjacent located hops only.
    # Ambiguous alternatives never become anchors or bridge unknown gaps.
    for _ in range(len(hops)):
        changed=False
        for i,candidates in short_candidates.items():
            hop=hops[i]
            if hop['node']:continue
            anchors=[hops[j]['node'] for j in (i-1,i+1) if 0<=j<len(hops)
                     and distance_km(hops[j].get('node'),receiver) is not None]
            if not anchors:continue
            nearby=[]
            for n in candidates:
                distances=[distance_km(n,a) for a in anchors]
                if all(d is not None and d<=HOP_RADIUS_KM for d in distances) and all(n['id']!=a['id'] for a in anchors):
                    nearby.append(n)
            hop.update(nearby_radius_km=HOP_RADIUS_KM,
                       anchors=[{'id':a['id'],'name':a.get('name',a['id'])} for a in anchors],
                       unlocated_candidates=sum(distance_km(n,receiver) is None for n in candidates),
                       nearby_candidates=[{'id':n['id'],'name':n.get('name',n['id']),'lat':n['lat'],'lon':n['lon'],
                           'distances_km':[round(distance_km(n,a),1) for a in anchors]} for n in sorted(nearby,key=lambda n:min(distance_km(n,a) for a in anchors))])
            if len(nearby)==1:
                hop.update(node=nearby[0],state='probable',method='nearby_300km');changed=True
        if not changed:break
    segments=[]
    for hop_index,(left,right) in enumerate(zip(hops,hops[1:])):
        a,b=left.get('node'),right.get('node')
        if a and b and a['id']!=b['id'] and a.get('lat') is not None and b.get('lat') is not None:
            segments.append({'hop_index':hop_index,'from_id':a['id'],'to_id':b['id'],'from':[a['lat'],a['lon']],'to':[b['lat'],b['lon']],'probable':left['state']=='probable' or right['state']=='probable'})
    return {'hops':hops,'segments':segments,'note':'Regional vermutete Zuordnung innerhalb 1.000 km um Empfänger. Mehrdeutige 1-Byte-Hops: Kandidaten bis 300 km vom unmittelbar benachbarten zugeordneten Hop; ohne Position nicht räumlich prüfbar. ≈ ist eine Vermutung, kein Identitätsnachweis.'}

# DAS NAMENS- UND STANDORTVERZEICHNIS
# Öffentliche Kataloge ergänzen Namen und Positionen zu vollständigen Schlüsseln.
# Sie liefern keine fremden Funkpakete für unsere Historie. Vorrang hat der
# MeshCore-Katalog; DM0MAX ergänzt fehlende Einträge oder Angaben. Eigene
# Funk-Knoteninfos erhalten ihren Vorrang anschließend in app.py.
#
# Cache bedeutet eine gespeicherte Kopie: bei einem Ausfall der Quelle bleibt
# der letzte gültige Stand nutzbar. Dessen Alter und Abruffehler bleiben sichtbar.
# Katalogwissen allein beweist weder einen eigenen Empfang noch einen Funkweg.

"""Public node metadata only. External packets/messages are never imported."""
import asyncio
import json
import math
import re
import time
import aiohttp
import msgpack

SOURCE_NAME='DM0MAX'
SOURCE_URL='https://dm0max.de/live/meshcore/karte'
WS_URL='wss://live.dm0max.de/mesh/karte'
REFRESH_SECONDS=3600
MAX_NODES=100000
OFFICIAL_NAME='MeshCore'
OFFICIAL_URL='https://map.meshcore.io/'
OFFICIAL_API='https://map.meshcore.io/api/v1/nodes?binary=1&short=1'
ROLE_NAMES={1:'chat',2:'repeater',3:'room',4:'sensor'}

# Fremde Katalogfelder vereinheitlichen und ungültige Einträge aussortieren.
# Der vollständige 32-Byte-Schlüssel ist die Identität, nicht der Anzeigename.
def normalize_nodes(items,source='dm0max'):
    name,url=(OFFICIAL_NAME,OFFICIAL_URL) if source=='meshcore' else (SOURCE_NAME,SOURCE_URL)
    if not isinstance(items,list) or len(items)>MAX_NODES:raise ValueError('Ungültiger Knotenkatalog')
    result={}
    for item in items:
        if not isinstance(item,dict):continue
        key=item.get('id','')
        if not isinstance(key,str) or not re.fullmatch('[0-9a-fA-F]{64}',key):continue
        lat,lon=item.get('lat'),item.get('lon')
        if lat is not None or lon is not None:
            if any(not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) for v in (lat,lon)):continue
            if not (-90<=lat<=90 and -180<=lon<=180):continue
            if lat==0 and lon==0:lat=lon=None
        node_name=item.get('name')
        if not isinstance(node_name,str):node_name=key[:12]
        node_name=''.join(c for c in node_name if c.isprintable())[:80]
        role={'chat':1,'repeater':2,'room':3,'sensor':4}.get(str(item.get('art')),0)
        seen=item.get('zuletzt')
        seen=seen/1000 if isinstance(seen,(int,float)) and math.isfinite(seen) and 0<=seen<=time.time()*1000+86400000 else None
        result[key.upper()]={'id':key.upper(),'name':node_name,'lat':lat,'lon':lon,'role':role,'verified':False,'source':'reference','position_source':'reference','reference_name':name,'reference_url':url,'reference_last_seen':seen}
    if not result:raise ValueError('Knotenkatalog enthält keine gültigen Einträge')
    return result

# Die letzte gespeicherte Katalogkopie lesen und Größe/Zeitpunkt prüfen.
def load_cache(path,source='dm0max'):
    if not path.exists():return {},0
    if path.stat().st_size>40_000_000:raise ValueError('Knotencache zu groß')
    data=json.loads(path.read_text())
    if not isinstance(data,dict):raise ValueError('Ungültiger Knotencache')
    stamp=data.get('fetched_at')
    if not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or not 0<stamp<time.time()+300:raise ValueError('Ungültiger Cachezeitpunkt')
    return normalize_nodes(data.get('nodes'),source),stamp

# Aus dem öffentlichen DM0MAX-Datenstrom nur die Knotenliste übernehmen.
# Andere Nachrichten im Datenstrom werden nicht in unser Archiv importiert.
async def fetch_catalog(path):
    timeout=aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout,headers={'User-Agent':'MeshCore-Web/1.0 (public node metadata; HAMNET)'}) as session:
        async with session.ws_connect(WS_URL,origin='https://dm0max.de',max_msg_size=4_000_000) as ws:
            for _ in range(10):
                msg=await asyncio.wait_for(ws.receive(),timeout=20)
                if msg.type!=aiohttp.WSMsgType.TEXT:continue
                payload=json.loads(msg.data)
                if not isinstance(payload,dict) or not isinstance(payload.get('knoten'),list):continue
                nodes=normalize_nodes(payload['knoten'])
                stamp=time.time()
                await asyncio.to_thread(save_cache,path,nodes,stamp)
                return nodes,stamp
    raise ValueError('Keine Knotenliste im öffentlichen Datenstrom')


# Nur Schlüssel, Name, Position, Rolle und Referenzzeit speichern.
# Erst eine neue Datei schreiben, dann die alte ersetzen: kein halber Cache.
def save_cache(path,nodes,stamp):
    # Persist only minimal metadata. Never retain messages, adverts or packet feeds.
    minimal=[{'id':n['id'],'name':n['name'],'lat':n['lat'],'lon':n['lon'],
              'art':ROLE_NAMES.get(n['role'],'unknown'),
              'zuletzt':n['reference_last_seen']*1000 if n['reference_last_seen'] is not None else None}
             for n in nodes.values()]
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'fetched_at':stamp,'nodes':minimal},ensure_ascii=False,separators=(',',':')))
    tmp.replace(path)


# Die kurzen Feldnamen des offiziellen Katalogs in unser Format übersetzen.
def official_node(item):
    if not isinstance(item,dict):return None
    key=item.get('pk')
    if isinstance(key,bytes):key=key.hex()
    stamp=item.get('la')
    row={'id':key,'name':item.get('n'),'lat':item.get('lat'),'lon':item.get('lon'),
         'art':ROLE_NAMES.get(item.get('t')) if isinstance(item.get('t'),int) else None,
         'zuletzt':stamp*1000 if isinstance(stamp,(int,float)) else None}
    try:return next(iter(normalize_nodes([row],'meshcore').values()))
    except ValueError:return None


# Den offiziellen Katalog portionsweise lesen. Das Binärformat MessagePack
# spart Übertragungsgröße; Größenlimits begrenzen den Speicherbedarf.
async def fetch_official(path):
    # Stream MessagePack entries to avoid holding the global raw catalogue in RAM.
    nodes={};count=None;seen=0;size=0
    unpacker=msgpack.Unpacker(raw=False,timestamp=1,max_buffer_size=2_000_000)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90),headers={'User-Agent':'MeshCore-Web/1.0'}) as session:
        async with session.get(OFFICIAL_API) as response:
            response.raise_for_status()
            async for chunk in response.content.iter_chunked(65536):
                size+=len(chunk)
                if size>64_000_000:raise ValueError('MeshCore-Katalog zu groß')
                unpacker.feed(chunk)
                if count is None:
                    try:count=unpacker.read_array_header()
                    except msgpack.OutOfData:continue
                    if not 0<count<=MAX_NODES:raise ValueError('Ungültige MeshCore-Knotenanzahl')
                while seen<count:
                    try:item=unpacker.unpack()
                    except msgpack.OutOfData:break
                    node=official_node(item);seen+=1
                    if node:nodes[node['id']]=node
                await asyncio.sleep(0)
    if count is None or seen!=count or not nodes:raise ValueError('Unvollständiger MeshCore-Katalog')
    stamp=time.time()
    await asyncio.to_thread(save_cache,path,nodes,stamp)
    return nodes,stamp


# Die primäre Quelle bevorzugen; die zweite füllt fehlende Angaben.
# Es wird immer nach dem vollständigen Schlüssel zusammengeführt.
def merge_catalogs(primary,secondary):
    merged=dict(secondary)
    for key,node in primary.items():
        fallback=secondary.get(key)
        if fallback and (node['name'] in ('',key[:12]) or node['lat'] is None):
            node=dict(node)
            if node['name'] in ('',key[:12]):node['name']=fallback['name']
            if node['lat'] is None and fallback['lat'] is not None:
                for field in ('lat','lon','reference_name','reference_url','reference_last_seen'):node[field]=fallback[field]
        merged[key]=node
    return merged


class ReferenceCatalog:
    # Beide Quellen unabhängig laden, damit der Ausfall einer Quelle
    # den brauchbaren Stand der anderen nicht verdrängt.
    def __init__(self,directory):
        self.sources={}
        for key,name,url,file in [('meshcore',OFFICIAL_NAME,OFFICIAL_URL,'reference-meshcore.json'),('dm0max',SOURCE_NAME,SOURCE_URL,'reference-nodes.json')]:
            path=directory/file;nodes={};stamp=0;error=None
            try:nodes,stamp=load_cache(path,key)
            except (OSError,ValueError,TypeError) as exc:error=str(exc)
            self.sources[key]={'name':name,'url':url,'path':path,'nodes':nodes,'updated':stamp,'error':error,'next_attempt':stamp+REFRESH_SECONDS if stamp else 0}

    # Die beiden Katalogstände mit ihrer festgelegten Priorität zusammenführen.
    def merged(self):return merge_catalogs(self.sources['meshcore']['nodes'],self.sources['dm0max']['nodes'])

    # Alter, Fehler und Anzahl der Einträge je Quelle für die Anzeige melden.
    def status(self):
        return [{'id':key,'name':s['name'],'url':s['url'],'count':len(s['nodes']),
                 'updated':s['updated'] or None,'error':s['error'],
                 'stale':bool(s['updated'] and time.time()-s['updated']>86400)}
                for key,s in self.sources.items()]

    # Fällige Quellen abrufen: nach Erfolg in einer Stunde, nach Fehler
    # in 15 Minuten erneut versuchen. Fehler löschen den letzten gültigen Stand nicht.
    async def refresh(self):
        async def one(key,s):
            if time.time()<s['next_attempt']:return False
            try:
                nodes,stamp=await (fetch_official(s['path']) if key=='meshcore' else fetch_catalog(s['path']))
                s.update(nodes=nodes,updated=stamp,error=None,next_attempt=stamp+REFRESH_SECONDS)
                return True
            except asyncio.CancelledError:raise
            except Exception as exc:
                s.update(error=str(exc) or type(exc).__name__,next_attempt=time.time()+900)
                return False
        return any(await asyncio.gather(*(one(key,s) for key,s in self.sources.items())))

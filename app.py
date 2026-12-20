# DIE ZENTRALE: vom eigenen Funkgerät zur Webseite
# Lesereihenfolge: app.py -> decoder.py -> reference.py -> activity.py -> static/app.js.
# 1. collector liest den laufenden Datenstrom des eigenen RAK-Funkgeräts.
# 2. receive prüft die Angaben und speichert Pakete in einer SQLite-Datenbank
#    (einer Datei mit durchsuchbaren Tabellen). decoder übersetzt die Funkdaten.
# 3. Die Funktionen am Dateiende beantworten die Leseanfragen des Browsers.
# 4. events liefert neue Ereignisse sofort; ein Neuladen der Seite ist unnötig.
#
# Begriffe: RX = hier empfangen, TX = hier gesendet; Hop = eine Zwischenstation.
# Ein Heartbeat ist das regelmäßige Lebenszeichen des Geräts. boot bezeichnet
# seinen aktuellen Start, seq die laufende Paketnummer. None bedeutet unbekannt,
# nicht null gemessen. Ein Knoten ist eine Station, seine id der volle Schlüssel.
# Ein empfangenes Paket kann weitergeleitet sein: RX beweist keinen Direktkontakt.
# Die Webseite steuert weder Sender noch Firmware. Sie liest Funkdaten und
# speichert mit Bearbeiter-Zugang ausschließlich gemeinsame Anzeige-Vermutungen.

import asyncio
import contextlib
import json
import logging
import math
import os
import sqlite3
import time
import re
from collections import Counter, OrderedDict
import secrets
from hop_preferences import Preferences, Captchas, infer_route
from editor_auth import load_editor_digest, require_editor
import reference
from groups import groups_api
from chat_cache import ChatCache
from collector_watchdog import CollectorWatchdog
from api_limits import api_limit_middleware
from transport_security import secure_transport
from work_limits import work_limit_middleware
from stream_validation import normalize_frame, parse_line, FrameBudget, MAX_LINE
from hop_audit import hop_audit_middleware, ip_block_middleware, blocked_until
from activity import Activity
from radio_stats import RadioStats
from regions import decode_region
from region_stats import RegionStatistics
from board_stats import Statistics
from live_updates import LiveUpdates
from packet_filter import normalize_filter, filtered_packets
from pathlib import Path
from aiohttp import web
from decoder import decode,resolve_route,outside_map_radius

ROOT=Path(__file__).parent
DB_PATH=Path(os.environ.get('MESHCORE_DB','/var/lib/meshcore-web/packets.sqlite3'))
RAK_HOST=os.environ.get('RAK_HOST','127.0.0.1')
RAK_PORT=int(os.environ.get('RAK_PORT','5001'))
NODE_ID=os.environ.get('RAK_NODE_ID','0000000000000000000000000000000000000000000000000000000000000000')
# Betreiberhinweise sind bevorzugte Vermutungen, keine gesicherten Identitäten.
DEFAULT_HINTS=json.loads(os.environ.get('HOP_DEFAULT_HINTS','{}'))
if not isinstance(DEFAULT_HINTS,dict) or any(not re.fullmatch(r'[0-9A-F]{2}',k) or not isinstance(v,str) or not re.fullmatch(k+r'[0-9A-F]{62}',v) for k,v in DEFAULT_HINTS.items()):
    raise ValueError('Ungültige HOP_DEFAULT_HINTS-Konfiguration')
RETENTION_DAYS=7
MAX_ROWS=100000
MAX_NODES=5000
log=logging.getLogger('meshcore')

# Gerätezeit einordnen: fehlende Uhr und bekannte Ersatzuhr erkennen.
# Eine plausible Zeit wird nur als ungeprüft bezeichnet, nicht als synchronisiert.
def device_time_status(packet):
    """Detect the receiver's unset RTC; other timestamps remain unverified."""
    stamp=packet.get('device_ts')
    if not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or stamp<=1577836800:
        return 'unset'
    uptime=packet.get('uptime_ms')
    if isinstance(uptime,int) and 0<=uptime<=0xffffffff:
        # MeshCore VolatileRTCClock starts at this fixed epoch. millis() wraps
        # every 2**32 ms, while the RTC keeps accumulating seconds.
        delta_ms=(stamp-1715770351)*1000-uptime
        wraps=round(delta_ms/(2**32))
        if wraps>=0 and abs(delta_ms-wraps*(2**32))<=5000:
            return 'fallback'
    return 'unverified'

class Board:
    # Arbeitsstand öffnen: Tabellen, eigene Station und letzte Sequenz laden.
    # Dadurch bleibt das Paketarchiv bei einem Dienstneustart erhalten.
    def __init__(self):
        DB_PATH.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(DB_PATH)
        self.db.row_factory=sqlite3.Row
        # Tabellen als Ablagefächer: packets = einzelne Funkereignisse,
        # nodes = gelernte Stationsinfos, meta = interner Verwaltungsstand,
        # observed_hashes = im eigenen Empfang beobachtete Wegkürzel.
        # (boot, seq) verhindert, dass dieselbe Gerätezeile doppelt gespeichert wird.
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
        PRAGMA journal_size_limit=8388608;
        CREATE TABLE IF NOT EXISTS packets(id INTEGER PRIMARY KEY AUTOINCREMENT, received REAL NOT NULL,boot INTEGER NOT NULL,seq INTEGER NOT NULL,direction TEXT NOT NULL,kind INTEGER NOT NULL,hash TEXT NOT NULL,data TEXT NOT NULL,UNIQUE(boot,seq));
        CREATE INDEX IF NOT EXISTS packets_time ON packets(received);
        CREATE INDEX IF NOT EXISTS packets_hash ON packets(hash);
        CREATE INDEX IF NOT EXISTS packets_group ON packets(kind,received,hash);
        CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY,data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS observed_hashes(hash TEXT PRIMARY KEY,last_seen REAL NOT NULL);''')
        self.preferences=Preferences(self.db);self.display_cache=OrderedDict()
        self.nodes={r['id']:json.loads(r['data']) for r in self.db.execute('SELECT * FROM nodes')}
        self.nodes[NODE_ID]={'id':NODE_ID,'name':os.environ.get('RAK_NODE_NAME','Mein MeshCore'),'lat':float(os.environ.get('RAK_LAT','52')),'lon':float(os.environ.get('RAK_LON','8')),'role':2,'verified':True,'source':'local','last_seen':time.time()}
        self.watchdog=CollectorWatchdog()
        self.listeners=set(); self.live_updates=LiveUpdates(); self.connected=False; self.last_frame=0; self.last_heartbeat=0; self.last_packet=0
        self.heartbeat={}; self.error='Verbindung wird aufgebaut';self.gaps=0;self.duplicates=0;self.invalid=0;self.boot=None;self.last_seq=None
        latest=self.db.execute('SELECT boot,seq,received FROM packets ORDER BY id DESC LIMIT 1').fetchone()
        if latest:
            self.boot,self.last_seq=latest['boot'],latest['seq']
            self.last_packet=latest['received']
        self.last_cleanup=0
        self.activity_cache={};self.activity_lock=asyncio.Lock();self.radio=RadioStats()
        self.statistics=Statistics(self.db)
        self.region_statistics=RegionStatistics(self.db)
        previous=self.statistics.latest()
        if previous:self.radio.previous=previous;self.radio.current=previous
        self.observed={r['hash']:r['last_seen'] for r in self.db.execute('SELECT * FROM observed_hashes')}
        if not self.db.execute("SELECT 1 FROM meta WHERE key='rx_visibility_v2'").fetchone():
            # Rebuild from actual RX records; legacy metadata and TX are not evidence.
            self.observed={}
            for node in self.nodes.values():node.pop('last_rx',None)
            for row in self.db.execute("SELECT received,data FROM packets WHERE direction='rx'"):
                packet=json.loads(row['data'])
                if packet.get('route')=='flood':
                    for prefix in packet.get('path',[]):
                        if re.fullmatch(r'(?:[0-9A-F]{2}){1,3}',prefix):self.observed[prefix]=max(self.observed.get(prefix,0),row['received'])
                advert=packet.get('advert')
                if advert and advert['id'] in self.nodes:
                    node=self.nodes[advert['id']];node['last_rx']=max(node.get('last_rx',0),row['received'])
            self.db.execute('DELETE FROM observed_hashes')
            self.db.executemany('INSERT INTO observed_hashes VALUES(?,?)',self.observed.items())
            self.db.executemany('UPDATE nodes SET data=? WHERE id=?',((json.dumps(n),k) for k,n in self.nodes.items() if k!=NODE_ID))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('rx_visibility_v2','1')");self.db.commit()
        self.references=reference.ReferenceCatalog(DB_PATH.parent)
        self.catalog=self.references.merged()
        self.rebuild_node_index()
    # Funkwissen und externe Referenzen zusammenführen.
    # Ein Nachschlageverzeichnis für 1–3 Byte kurze Schlüssel spart wiederholte Vollsuchen.
    def rebuild_node_index(self):
        self.activity_cache.clear();self.display_cache.clear()
        self.route_nodes=dict(self.catalog)
        for key,node in self.nodes.items():
            merged=dict(node);merged['position_source']=node.get('source','radio')
            ref=self.catalog.get(key)
            if merged.get('lat') is None and ref and ref.get('lat') is not None:
                for field in ('lat','lon','reference_name','reference_url','reference_last_seen'):merged[field]=ref[field]
                merged['position_source']='reference'
            self.route_nodes[key]=merged
        self.node_index={}
        for key,node in self.route_nodes.items():
            eligible=not outside_map_radius(node,self.route_nodes[NODE_ID])
            for length in (2,4,6):
                # Empty entries retain the distinction between an unknown hash
                # and a known hash whose candidates are all outside the radius.
                candidates=self.node_index.setdefault(key[:length],[])
                if eligible:candidates.append(node)
    # Nur Stationen mit Empfangsbezug im gewählten Zeitraum anzeigen;
    # die eigene Station bleibt sichtbar. Ein reiner Katalogeintrag reicht nicht.
    def visible_nodes(self,period='hour',route_observations=None):
        duration={'hour':3600,'day':86400,'week':604800,'all':604800}.get(period,3600)
        cutoff=time.time()-duration
        evidence={NODE_ID:{'kind':'receiver','last_seen':None}}
        for key,node in self.nodes.items():
            if key!=NODE_ID and node.get('last_rx',0)>=cutoff:
                evidence[key]={'kind':'received_advert','last_seen':node['last_rx']}
        for prefix,seen in self.observed.items():
            if seen<cutoff:continue
            matches=self.node_index.get(prefix,[])
            if len(matches)==1:
                key=matches[0]['id']
                if key not in evidence:evidence[key]={'kind':'rx_hop','last_seen':seen}
                elif evidence[key]['kind']=='rx_hop':evidence[key]['last_seen']=max(evidence[key]['last_seen'],seen)
        for key,seen in (route_observations or {}).items():
            if seen>=cutoff and key not in evidence:evidence[key]={'kind':'rx_hop','last_seen':seen}
        return [dict(self.route_nodes[k],observation=evidence[k]) for k in sorted(evidence) if k in self.route_nodes and not outside_map_radius(self.route_nodes[k],self.route_nodes[NODE_ID])]
    # Merken, welche Wegkürzel tatsächlich in eigenen RX-Paketen vorkamen.
    # Das Kürzel selbst ist noch keine eindeutige Stationsidentität.
    def remember_path(self,path,now):
        changed=False
        for prefix in set(path):
            if not re.fullmatch(r'(?:[0-9A-F]{2}){1,3}',prefix):continue
            if prefix not in self.observed and self.node_index.get(prefix):changed=True
            self.observed[prefix]=now
            self.db.execute('INSERT OR REPLACE INTO observed_hashes VALUES(?,?)',(prefix,now))
        return changed
    # Unter den letzten Paketen zählen, welche RX-Wegkürzel zugeordnet
    # werden können und welche fehlen oder mehrdeutig bleiben.
    def coverage(self,rows):
        counts=Counter();resolved=ambiguous=total=0
        for row in rows:
            if row['direction']!='rx':continue
            packet=json.loads(row['data'])
            route=resolve_route(packet,self.route_nodes,NODE_ID,'rx',self.node_index)
            for hop in route['hops']:
                if hop['state'] in ('signed','receiver') or len(hop['hash'])>6:continue
                total+=1
                if hop.get('node') and hop['node'].get('lat') is not None:resolved+=1
                elif hop['state']=='ambiguous':ambiguous+=1
                else:counts[hop['hash']]+=1
        return {'total':total,'resolved':resolved,'ambiguous':ambiguous,'missing':[{'hash':h,'count':n} for h,n in counts.most_common(12)]}
    # Im Hintergrund nach fälligen Katalogaktualisierungen sehen.
    # Diese Aufgabe ergänzt Stationswissen, nicht den eigenen Funkverkehr.
    async def reference_loop(self):
        while True:
            if await self.references.refresh():
                self.catalog=self.references.merged();self.rebuild_node_index()
                self.publish('nodes',self.visible_nodes())
                log.info('Knotenkatalog: %d Referenzen; Quellen %s',len(self.catalog),self.references.status())
            self.publish('status',self.status())
            await asyncio.sleep(60)
    # Die gespeicherten RX-Pakete des Zeitraums auswerten. Kleine Portionen
    # lassen zwischendurch andere Anfragen zu; Ergebnisse gelten 30 Sekunden als Cache.
    async def activity(self,period):
        if period not in ('hour','day','week','all'):period='hour'
        async with self.activity_lock:
            cached=self.activity_cache.get(period)
            if cached and time.time()-cached['generated_at']<30:return cached
            now=time.time();duration={'hour':3600,'day':86400,'week':604800,'all':604800}[period]
            nodes,index=self.route_nodes,self.node_index
            result=Activity(nodes,index,NODE_ID)
            max_id=self.db.execute('SELECT COALESCE(MAX(id),0) FROM packets').fetchone()[0]
            cursor=self.db.execute("SELECT received,direction,data FROM packets WHERE (direction='rx' OR kind=11) AND received>=? AND id<=? ORDER BY received,id",(now-duration,max_id))
            try:
                while rows:=cursor.fetchmany(300):
                    for row in rows:result.add(row)
                    await asyncio.sleep(0)
            finally:cursor.close()
            output=result.finish(period,now)
            if nodes is self.route_nodes:self.activity_cache[period]=output
            return output
    # Ein neues Ereignis an die wartenden Browser verteilen.
    # Ein zu langsamer Browser erhält eine Aufforderung zum erneuten Laden des Zustands.
    def publish(self,kind,data):
        cursor=self.live_updates.publish(kind,data)
        for q in list(self.listeners):
            if q.full():
                # Tell the browser to reload bounded state instead of hiding a gap.
                while not q.empty(): q.get_nowait()
                q.put_nowait(('resync',{},cursor))
            else: q.put_nowait((kind,data,cursor))
    # Momentaufnahme für die Statusanzeige: verbunden reicht nicht allein;
    # auch das letzte Lebenszeichen muss weniger als 20 Sekunden alt sein.
    def status(self):
        now=time.time();healthy=self.connected and self.last_heartbeat>now-20
        return {'collector_watchdog':self.watchdog.status(),'connected':self.connected,'healthy':healthy,'host':RAK_HOST,'port':RAK_PORT,'last_heartbeat':self.last_heartbeat or None,'last_packet':self.last_packet or None,'error':self.error,'heartbeat':self.heartbeat,'sequence_gaps':self.gaps,'duplicates':self.duplicates,'invalid_frames':self.invalid,'retention_days':RETENTION_DAYS,'max_rows':MAX_ROWS,'server_time':now,'radio':self.radio.status(),'reference':{'name':'MeshCore → DM0MAX','url':reference.OFFICIAL_URL,'count':len(self.catalog),'sources':self.references.status()}}
    # Ein gespeichertes Paket für die Anzeige aufbereiten. Die Route wird
    # mit dem heutigen Knotenwissen neu berechnet, auch bei älteren Archivpaketen.
    def decorate(self,row,raw=False):
        p=json.loads(row['data']);p['id']=row['id'];p['received_at']=row['received'];p['direction']=row['direction']
        if p.get('kind') in (9,11):
            try:p.update(decode(p.get('raw','')))
            except ValueError:pass
        if 'region' not in p:p['region']=decode_region(p.get('raw'))
        p['device_time_status']=device_time_status(p)
        p['route_info']=resolve_route(p,self.route_nodes,NODE_ID,row['direction'],self.node_index)
        # Anzeige-Vermutungen separat halten: Heatmap/SNR und gespeicherte
        # Funkpakete verwenden weiterhin die ursprüngliche Zuordnung.
        cache_key=(p.get('route'),p.get('origin'),tuple(p.get('path',[])),p['direction'])
        display=self.display_cache.get(cache_key)
        if display is None:
            display=infer_route(p['route_info'],self.route_nodes,NODE_ID,self.node_index,self.preferences,DEFAULT_HINTS)
            self.display_cache[cache_key]=display
            if len(self.display_cache)>256:self.display_cache.popitem(last=False)
        p['display_route']=display if raw else dict(display,hops=[{k:v for k,v in h.items() if k!='nearby_candidates'} for h in display['hops']])
        if not raw: p.pop('raw',None)
        return p
    # Eine Zeile vom Gerät prüfen: erst passender Heartbeat, dann Pakete.
    # Gültige Pakete speichern, doppelte Sequenzen überspringen, Lücken zählen
    # und neue Knoteninfos sowie Browseranzeigen aktualisieren.
    def receive(self,obj):
        obj=normalize_frame(obj,NODE_ID)
        now=time.time()
        if not isinstance(obj,dict) or obj.get('v')!=1: raise ValueError('Unbekanntes Streamformat')
        boot=obj.get('boot');seq=obj.get('seq')
        if not isinstance(boot,int) or not 0<=boot<=0xffffffff or not isinstance(seq,int) or not 0<=seq<=0xffffffff: raise ValueError('Ungültige Sequenz')
        self.last_frame=now
        if obj.get('type')=='heartbeat':
            if obj.get('node')!=NODE_ID: raise ValueError('Geräteidentität stimmt nicht überein')
            for k in ('uptime_ms','dropped','queued'):
                if not isinstance(obj.get(k),int) or not 0<=obj[k]<=0xffffffff: raise ValueError('Ungültiger Heartbeat')
            self.heartbeat=obj;self.last_heartbeat=now;self.error=None
            radio=obj.get('radio')
            if isinstance(radio,dict) and all(type(radio.get(k)) is int and 0<=radio[k]<=4294967 for k in ('tx_air_secs','rx_air_secs')):
                if not self.radio.current or self.radio.current.get('boot')!=boot or now-self.radio.current['updated']>=55:
                    self.radio.record({k:radio.get(k) for k in ('tx_air_secs','rx_air_secs','noise_floor')},boot,now)
                    self.statistics.record(self.radio.current)
            self.publish('status',self.status());return
        if obj.get('type')!='packet' or self.heartbeat.get('boot')!=boot: raise ValueError('Paket ohne gültigen Geräte-Heartbeat')
        if obj.get('dir') not in ('rx','tx'): raise ValueError('Ungültige Richtung')
        for k in ('rssi','snr'):
            v=obj.get(k)
            if v is not None and (not isinstance(v,(int,float)) or not math.isfinite(v) or not -250<=v<=100): raise ValueError('Ungültiger Signalwert')
        for k in ('ts','uptime_ms'):
            if not isinstance(obj.get(k),int) or not 0<=obj[k]<=0xffffffff: raise ValueError('Ungültige Gerätezeit')
        try: p=decode(obj.get('raw'))
        except ValueError as exc:
            p={'kind':-1,'label':'Nicht dekodierbar','path':[],'route':'unknown','error':str(exc),'packet_hash':'','advert':None}
        p.update({'raw':obj.get('raw'),'seq':seq,'boot':boot,'device_ts':obj['ts'],'uptime_ms':obj['uptime_ms'],'rssi':obj.get('rssi'),'snr':obj.get('snr')})
        cursor=self.db.execute('INSERT OR IGNORE INTO packets(received,boot,seq,direction,kind,hash,data) VALUES(?,?,?,?,?,?,?)',(now,boot,seq,obj['dir'],p['kind'],p['packet_hash'],json.dumps(p,separators=(',',':'))))
        if not cursor.rowcount: self.duplicates+=1;return
        self.statistics.record_packet(now,p['kind'],obj['dir'])
        self.region_statistics.record(cursor.lastrowid,now,obj['dir'],p.get('region') or decode_region(obj['raw']))
        if self.boot==boot and self.last_seq is not None and seq>self.last_seq+1:self.gaps+=seq-self.last_seq-1
        self.boot=boot;self.last_seq=seq;self.last_packet=now
        nodes_changed=self.remember_path(p.get('path',[]) if obj['dir']=='rx' and p.get('route')=='flood' else [],now)
        advert=p.get('advert')
        if advert:
            previous=self.nodes.get(advert['id'],{})
            if advert.get('advert_ts',0)>=previous.get('advert_ts',0) and advert['id']!=NODE_ID:
                advert.update({'last_seen':now,'source':'radio','last_rx':now if obj['dir']=='rx' else previous.get('last_rx',0)})
                self.nodes[advert['id']]=advert
                self.db.execute('INSERT OR REPLACE INTO nodes VALUES(?,?)',(advert['id'],json.dumps(advert)))
                if len(self.nodes)>MAX_NODES:
                    oldest=min((n for n in self.nodes.values() if n['id']!=NODE_ID),key=lambda n:n.get('last_seen',0))
                    del self.nodes[oldest['id']];self.db.execute('DELETE FROM nodes WHERE id=?',(oldest['id'],))
                self.rebuild_node_index();nodes_changed=True
            elif obj['dir']=='rx' and advert['id'] in self.nodes and advert['id']!=NODE_ID:
                # Older signed adverts still prove an RX observation, but cannot overwrite metadata.
                previous['last_rx']=now
                self.db.execute('UPDATE nodes SET data=? WHERE id=?',(json.dumps(previous),advert['id']))
                self.rebuild_node_index();nodes_changed=True
        self.db.commit()
        if nodes_changed:self.publish('nodes',self.visible_nodes())
        self.publish('packet',self.decorate({'data':json.dumps(p),'id':cursor.lastrowid,'received':now,'direction':obj['dir']}))
    # Alle fünf Minuten Alter und Anzahl der Archivpakete begrenzen.
    # Damit wachsen Datenbank und zwischengespeicherte Wegkürzel nicht unbegrenzt.
    def cleanup(self):
        now=time.time()
        if now-self.last_cleanup<300:return
        self.last_cleanup=now
        self.db.execute('DELETE FROM packets WHERE received<?',(now-RETENTION_DAYS*86400,))
        threshold=self.db.execute('SELECT id FROM packets ORDER BY id DESC LIMIT 1 OFFSET ?',(MAX_ROWS-1,)).fetchone()
        if threshold:self.db.execute('DELETE FROM packets WHERE id<?',(threshold[0],))
        self.observed={k:v for k,v in sorted(self.observed.items(),key=lambda x:-x[1])[:8192] if v>=now-RETENTION_DAYS*86400}
        self.db.execute('DELETE FROM observed_hashes')
        self.db.executemany('INSERT INTO observed_hashes VALUES(?,?)',self.observed.items())
        self.db.commit()
        # An active paginated reader on this connection can lock checkpointing.
        # SQLite's automatic WAL checkpoint remains enabled; retry next cleanup.
        try:self.db.execute('PRAGMA wal_checkpoint(PASSIVE)').close()
        except sqlite3.OperationalError as exc:
            if (getattr(exc,'sqlite_errorcode',0)&0xff) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):raise
            log.info('WAL-Checkpoint verschoben: aktiver Datenbankleser')
    # Die Netzwerkverbindung zum RAK lesen. Bei fehlenden Lebenszeichen
    # oder Verbindungsfehlern schließen und nach drei Sekunden erneut verbinden.
    async def collector(self):
        frame_budget=FrameBudget()
        while True:
            writer=None
            try:
                reader,writer=await asyncio.wait_for(asyncio.open_connection(RAK_HOST,RAK_PORT,limit=MAX_LINE),timeout=6)
                self.connected=True;self.heartbeat={};self.last_heartbeat=0
                self.watchdog.connected()
                self.publish('status',self.status());log.info('Stream verbunden: %s:%s',RAK_HOST,RAK_PORT)
                while True:
                    line=await asyncio.wait_for(reader.readline(),timeout=20)
                    if not line:raise ConnectionError('Stream geschlossen')
                    if not frame_budget.admit():raise ConnectionError('Gerätestream überschreitet das Verarbeitungsbudget')
                    try:
                        self.receive(parse_line(line))
                        self.watchdog.data()
                    except (ValueError,TypeError,KeyError) as exc:
                        self.invalid+=1;self.error=str(exc)
                        # Identity/format violation requires a fresh authenticated-by-source session.
                        if self.invalid%20==1:log.warning('Streamdaten verworfen: %s',exc)
                    if time.time()-self.last_heartbeat>20:raise ConnectionError('Heartbeat fehlt')
                    self.cleanup()
            except asyncio.CancelledError:raise
            except (OSError,ValueError,asyncio.TimeoutError) as exc:
                self.error=str(exc) or 'Heartbeat-Timeout';log.warning('Stream getrennt: %s',self.error)
            except Exception as exc:
                self.error='Collectorfehler: '+type(exc).__name__
                log.exception('Collectorfehler; neuer Verbindungsversuch folgt')
            finally:
                self.connected=False;self.publish('status',self.status())
                if writer:
                    writer.close()
                    with contextlib.suppress(Exception):await asyncio.wait_for(writer.wait_closed(),2)
            await asyncio.sleep(3)

# Startzustand für die Webseite: Status, Knoten, jüngste Pakete und Zähler.
async def state(request):
    b=request.app['board'];b.cleanup();now=time.time()
    rows=b.db.execute('SELECT * FROM packets ORDER BY id DESC LIMIT 60').fetchall()
    counts=dict(b.db.execute('SELECT direction,COUNT(*) FROM packets WHERE received>? GROUP BY direction',(now-3600,)).fetchall())
    total=b.db.execute('SELECT COUNT(*) FROM packets').fetchone()[0]
    activity=await b.activity(request.query.get('period','hour'))
    return web.json_response({'status':b.status(),'receiver':b.nodes[NODE_ID],'nodes':b.visible_nodes(request.query.get('period','hour'),activity['observed_nodes']),'packets':[b.decorate(r) for r in rows],'counts_hour':counts,'stored':total,'coverage':b.coverage(rows),'neighbors':activity['neighbors']})
# Die berechneten Heatmap- und Nachbarwerte als Datensammlung ausgeben.
async def activity_api(request):
    return web.json_response(await request.app['board'].activity(request.query.get('period','hour')))
# Die HTML-Seite für die Empfangsqualität ausliefern.
async def quality_page(request):return web.FileResponse(ROOT/'static/quality.html')
# Die HTML-Seite für die Häufigkeitskarte ausliefern.
async def heatmap_page(request):return web.FileResponse(ROOT/'static/heatmap.html')
async def stats_page(request):return web.FileResponse(ROOT/'static/stats.html')
async def stats_api(request):
    b=request.app['board']
    try:payload=b.statistics.summary(request.query.get('period','day'))
    except ValueError as exc:raise web.HTTPBadRequest(text=str(exc))
    return web.json_response(dict(payload,regions=b.region_statistics.summary(request.query.get('period','day')),status=b.status(),receiver=b.nodes[NODE_ID]['name']),headers={'Cache-Control':'no-store'})

async def groups_page(request):return web.FileResponse(ROOT/'static/groups.html')
# Die Paketliste nach Zeitraum und Richtung filtern; maximal 300 pro Abruf.
# SQL-Platzhalter halten eingegebene Werte vom Datenbankbefehl getrennt.
async def packets(request):
    b=request.app['board'];period=request.query.get('period','hour');duration={'hour':3600,'day':86400,'week':604800,'all':None}.get(period,3600)
    try:limit=min(max(int(request.query.get('limit','100')),1),300)
    except ValueError:raise web.HTTPBadRequest(text='Ungültiges Limit')
    clauses=[];args=[]
    if duration:clauses.append('received>=?');args.append(time.time()-duration)
    direction=request.query.get('direction','all')
    if direction in ('rx','tx'):clauses.append('direction=?');args.append(direction)
    try:query_text,is_hex=normalize_filter(request.query.get('station',''))
    except ValueError as exc:raise web.HTTPBadRequest(text=str(exc))
    if query_text:
        # Bound concurrent full-history searches; never block radio collection.
        if getattr(b,'packet_searches',0)>=2:
            raise web.HTTPTooManyRequests(text='Stationssuche ausgelastet. Bitte kurz warten.',headers={'Retry-After':'2'})
        b.packet_searches=getattr(b,'packet_searches',0)+1
        try:
            found=await filtered_packets(b,clauses,args,limit,query_text,is_hex,NODE_ID)
            return web.json_response({'packets':found})
        finally:b.packet_searches-=1
    query='SELECT * FROM packets'+(' WHERE '+' AND '.join(clauses) if clauses else '')+' ORDER BY id DESC LIMIT ?'
    rows=b.db.execute(query,args+[limit]).fetchall()
    return web.json_response({'packets':[b.decorate(r) for r in rows]})
# Ein einzelnes Archivpaket inklusive Rohdaten liefern, z. B. Paket #6432.
async def detail(request):
    # SQLite speichert IDs als vorzeichenbehaftete 64-Bit-Zahl. Zu große oder
    # anders formatierte Angaben vorher ablehnen: sonst entsteht ein Serverfehler.
    raw_id=request.match_info['id']
    if not re.fullmatch(r'[1-9][0-9]{0,18}',raw_id):raise web.HTTPNotFound()
    pid=int(raw_id)
    if pid>9223372036854775807:raise web.HTTPNotFound()
    b=request.app['board'];row=b.db.execute('SELECT * FROM packets WHERE id=?',(pid,)).fetchone()
    if not row:raise web.HTTPNotFound()
    return web.json_response(b.decorate(row,True))

# Lesefunktionen und Captcha sind öffentlich; Speichern benötigt Bearbeiter-Zugang. JSON plus eigener
# Request-Header und SameSite-Cookie verhindern einfache fremde Formular-POSTs.
# Eine erfolgreiche Eingabe ist keine persönliche Identitätsbestätigung.
async def hop_captcha(request):
    session=request.cookies.get('meshcore-edit-session','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{32}',session):session=secrets.token_urlsafe(24)
    try:key=request.app['captchas'].issue(session)
    except ValueError as exc:raise web.HTTPTooManyRequests(text=str(exc))
    response=web.json_response({'id':key,'image':'api/hop-captcha/'+key+'.svg','expires_seconds':180},headers={'Cache-Control':'no-store'})
    response.set_cookie('meshcore-edit-session',session,httponly=True,samesite='Strict',secure=secure_transport(request),max_age=3600,path='/meshcore/')
    return response

async def hop_captcha_image(request):
    image=request.app['captchas'].image(request.match_info['id'],request.cookies.get('meshcore-edit-session',''))
    if image is None:raise web.HTTPNotFound()
    return web.Response(text=image,content_type='image/svg+xml',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

async def save_hop_preference(request):
    require_editor(request)
    audit=request.setdefault('hop_audit', {})
    def reject(error, reason):
        audit['reason']=reason
        raise error
    if request.content_type!='application/json' or request.headers.get('X-MeshCore-Edit')!='1':
        reject(web.HTTPForbidden(text='Nur direkte Änderungen aus der Karte sind erlaubt.'), 'request_not_allowed')
    try:data=await request.json()
    except (ValueError,TypeError):reject(web.HTTPBadRequest(text='Ungültige Eingabe'), 'invalid_json')
    if not isinstance(data,dict):reject(web.HTTPBadRequest(text='Ungültige Eingabe'), 'invalid_json')
    packet_id=data.get('packet_id');hop_index=data.get('hop_index');revision=data.get('revision');node_id=data.get('node_id')
    if (type(packet_id) is not int or not 1<=packet_id<=9223372036854775807 or type(hop_index) is not int or not 0<=hop_index<256
            or type(revision) is not int or revision<0 or (node_id is not None and (not isinstance(node_id,str) or not re.fullmatch(r'[0-9A-F]{64}',node_id)))):
        reject(web.HTTPBadRequest(text='Ungültige Zuordnung'), 'invalid_fields')
    audit.update(packet_id=packet_id,hop_index=hop_index,new_node=node_id)
    key=data.get('captcha_id');answer=data.get('captcha_answer')
    if not isinstance(key,str) or len(key)>64 or not isinstance(answer,str) or len(answer)>16:
        reject(web.HTTPBadRequest(text='Captcha fehlt'), 'captcha_missing')
    captcha_result=request.app['captchas'].check(key,answer.strip(),request.cookies.get('meshcore-edit-session',''))
    if captcha_result!='ok':
        reject(web.HTTPForbidden(text='Captcha falsch oder abgelaufen. Bitte neues Captcha laden.'), 'captcha_'+captcha_result)
    b=request.app['board'];row=b.db.execute('SELECT * FROM packets WHERE id=?',(packet_id,)).fetchone()
    if not row:reject(web.HTTPNotFound(text='Paket nicht mehr im Archiv'), 'packet_missing')
    route=b.decorate(row,True)['display_route'];hops=route['hops']
    if hop_index>=len(hops) or not hops[hop_index].get('editable'):reject(web.HTTPBadRequest(text='Dieser Hop kann nicht geändert werden'), 'hop_not_editable')
    hop=hops[hop_index]
    audit.update(context=hop['preference_key'],old_node=b.preferences.values.get(hop['preference_key']))
    if node_id is not None and node_id not in {n['id'] for n in hop.get('nearby_candidates',[])}:
        reject(web.HTTPBadRequest(text='Station passt nicht zu Kürzel und Bereich'), 'candidate_not_allowed')
    try:b.preferences.save(hop,node_id,packet_id,revision,audit=audit)
    except ValueError as exc:reject(web.HTTPConflict(text=str(exc)), 'revision_conflict')
    b.display_cache.clear();b.publish('route_preferences',{'revision':b.preferences.revision})
    return web.json_response({'saved':True,'revision':b.preferences.revision,'scope':hop['hash']+' bei '+hop['preference_anchor']['name']},headers={'Cache-Control':'no-store'})

# SSE = eine offen gehaltene Webverbindung für laufende Ereignisse.
# Je Browser gibt es eine begrenzte Warteschlange; langsame Verbindungen
# dürfen weder die Aufzeichnung noch andere Browser dauerhaft blockieren.
async def live_updates(request):
    b=request.app['board']
    try:payload=b.live_updates.read(request.query.get('cursor'))
    except ValueError as error:raise web.HTTPBadRequest(text=str(error))
    payload['status']=b.status()
    # A finite response with Content-Length also works through buffering proxies.
    return web.json_response(payload,headers={'Cache-Control':'no-store, max-age=0'})


async def events(request):
    b=request.app['board']
    peer=request.get('client_ip') or request.remote
    connections=request.app.setdefault('sse_clients',{})
    if len(b.listeners)>=50 or connections.get(peer,0)>=4:
        raise web.HTTPTooManyRequests(text='Zu viele Liveverbindungen',headers={'Retry-After':'10'})
    response=web.StreamResponse(headers={'Content-Type':'text/event-stream','Cache-Control':'no-cache','X-Accel-Buffering':'no'})
    q=asyncio.Queue(maxsize=64);b.listeners.add(q)
    connections[peer]=connections.get(peer,0)+1
    try:
        await response.prepare(request)
        await response.write(('id: '+b.live_updates.cursor+'\nevent: status\ndata: '+json.dumps(b.status())+'\n\n').encode())
        while True:
            try:kind,data,cursor=await asyncio.wait_for(q.get(),10)
            except asyncio.TimeoutError:kind,data,cursor='status',b.status(),b.live_updates.cursor
            if blocked_until(b.db,request.get('client_ip','unknown')):break
            await asyncio.wait_for(response.write(('id: '+cursor+'\nevent: '+kind+'\ndata: '+json.dumps(data,separators=(',',':'))+'\n\n').encode()),5)
    except (ConnectionError,asyncio.TimeoutError,asyncio.CancelledError):pass
    finally:
        b.listeners.discard(q)
        connections[peer]-=1
        if connections[peer]==0:del connections[peer]
    return response
# Die HTML-Grundseite ausliefern; JavaScript lädt anschließend ihre Daten.
async def index(request):return web.FileResponse(ROOT/'static/index.html')
# Beim Start Collector und Katalogabruf starten; beim Beenden beide
# Aufgaben stoppen und die Datenbankverbindung schließen.
async def lifecycle(app):
    app['board']=Board();task=asyncio.create_task(app['board'].watchdog.run(app['board'].collector));ref_task=asyncio.create_task(app['board'].reference_loop())
    region_task=asyncio.create_task(app['board'].region_statistics.seed())
    yield
    region_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):await region_task
    task.cancel();ref_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):await task
    with contextlib.suppress(asyncio.CancelledError):await ref_task
    app['board'].db.close()

# Webadressen mit den passenden Lesefunktionen verbinden.
# Der Dienst lauscht lokal; Apache stellt ihn unter /meshcore/ bereit.
def create_app():
    app=web.Application(client_max_size=1024,middlewares=[hop_audit_middleware(),ip_block_middleware,api_limit_middleware(),work_limit_middleware()])
    app['captchas']=Captchas()
    app['editor_digest']=load_editor_digest()
    app['chat_cache']=ChatCache()
    app['sse_clients']={}
    app.cleanup_ctx.append(lifecycle)
    app.router.add_get('/',index)
    app.router.add_get('/groups',groups_page)
    app.router.add_get('/stats',stats_page)
    app.router.add_get('/api/stats',stats_api)
    app.router.add_get('/api/groups',groups_api)
    app.router.add_get('/api/hop-captcha',hop_captcha)
    app.router.add_get('/api/hop-captcha/{id}.svg',hop_captcha_image)
    app.router.add_post('/api/hop-preferences',save_hop_preference)
    app.router.add_get('/quality',quality_page);app.router.add_get('/heatmap',heatmap_page);app.router.add_get('/api/activity',activity_api)
    app.router.add_get('/api/state',state);app.router.add_get('/api/packets',packets);app.router.add_get('/api/packet/{id}',detail);app.router.add_get('/api/events',events);app.router.add_get('/api/live',live_updates)
    app.router.add_static('/static/',ROOT/'static',show_index=False)
    return app
if __name__=='__main__':
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    web.run_app(create_app(),host='127.0.0.1',port=8765,access_log=None,shutdown_timeout=5,handler_cancellation=True)

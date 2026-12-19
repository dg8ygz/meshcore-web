# DIE AUSWERTUNG: welche Abschnitte wurden im eigenen Empfang beobachtet?
# Diese Datei zählt rekonstruierbare Abschnitte aus RX-Paketen für die Heatmap.
# Sie zählt keine Gespräche und ergänzt keine Strecke über unbekannte Hops hinweg.
# Eine weitere empfangene Kopie zählt erneut; eine eigene TX-Kopie zählt nicht.
# RSSI (Empfangspegel) und SNR (Signal/Rausch-Verhältnis) wurden hier am Empfänger
# gemessen. Sie dürfen nur dem zugeordneten letzten Hop vor DB0BI zugerechnet
# werden, nicht jeder weit entfernten Station im gesamten Paketpfad.

"""Observed RX hop frequency; neither end-to-end sessions nor inferred missing hops."""
import json
import math
from collections import OrderedDict
from decoder import resolve_route,distance_km,MAP_RADIUS_KM
from reported_quality import ReportedQuality

class Activity:
    # Leere Zähler für Strecken, Nachbarn und beobachtete Stationen anlegen.
    def __init__(self,nodes,index,receiver):
        self.nodes=nodes;self.index=index;self.receiver=receiver
        self.edges={};self.neighbors={};self.rx_packets=0;self.mapped_packets=0
        self.observed_nodes={}
        self.route_cache=OrderedDict();self.lookup_cache={}
        self.reported_quality=ReportedQuality(nodes,receiver)
    # Ein RX-Paket auswerten. Pro Paket zählt jeder Abschnitt höchstens einmal.
    # Ein fehlender oder mehrdeutiger Hop wird nicht übersprungen.
    def add(self,row):
        p=json.loads(row['data'])
        self.reported_quality.add(p,row['direction'],row['received'])
        if row['direction']!='rx':return
        self.rx_packets+=1
        key=(p.get('route'),p.get('origin'),tuple(p.get('path',[])))
        route=self.route_cache.get(key)
        if route is None:
            route=resolve_route(p,self.nodes,self.receiver,'rx',self.index,details=False,lookup_cache=self.lookup_cache)
            self.route_cache[key]=route
            if len(self.route_cache)>4096:self.route_cache.popitem(last=False)
        else:self.route_cache.move_to_end(key)
        for hop in route['hops']:
            if hop.get('node') and hop['state']=='probable':
                key=hop['node']['id']
                self.observed_nodes[key]=max(self.observed_nodes.get(key,0),row['received'])
        seen=set()
        for segment in route['segments']:
            a,b=segment['from_id'],segment['to_id'];key=tuple(sorted((a,b)))
            if key in seen:continue
            seen.add(key)
            edge=self.edges.setdefault(key,{'a':key[0],'b':key[1],'count':0,'last_seen':0,'probable':False})
            edge['probable']=edge['probable'] or segment['probable']
            edge['count']+=1;edge['last_seen']=max(edge['last_seen'],row['received'])
        if seen:self.mapped_packets+=1
        hops=route['hops']
        if len(hops)>1 and hops[-1]['state']=='receiver':
            n=hops[-2].get('node')
            if n and n['id']!=self.receiver:
                neighbor=self.neighbors.setdefault(n['id'],{'id':n['id'],'name':n['name'],'count':0,'last_seen':0,'probable_count':0})
                neighbor['probable_count']+=hops[-2]['state']=='probable'
                neighbor['count']+=1;neighbor['last_seen']=max(neighbor['last_seen'],row['received'])
                for field in ('snr','rssi'):
                    value=p.get(field)
                    if type(value) not in (int,float) or not math.isfinite(value):continue
                    neighbor[field+'_samples']=neighbor.get(field+'_samples',0)+1
                    neighbor[field+'_sum']=neighbor.get(field+'_sum',0)+value
                    neighbor[field+'_min']=min(neighbor.get(field+'_min',value),value)
                    neighbor[field+'_max']=max(neighbor.get(field+'_max',value),value)
                    if row['received']>=neighbor.get(field+'_last_at',0):
                        neighbor[field+'_last']=value;neighbor[field+'_last_at']=row['received']
    # Zähler in Anzeigedaten umwandeln, Mittelwerte berechnen und
    # maximal die 300 häufigsten Strecken für die Karte bereitstellen.
    def finish(self,period,now):
        def node(key):return {k:self.nodes[key][k] for k in ('id','name','lat','lon')}
        neighbors=[]
        for record in self.neighbors.values():
            record=dict(record,lat=self.nodes[record['id']].get('lat'),lon=self.nodes[record['id']].get('lon'),position_source=self.nodes[record['id']].get('position_source'),reference_name=self.nodes[record['id']].get('reference_name'))
            record['distance_km']=distance_km(self.nodes[record['id']],self.nodes[self.receiver])
            for field in ('snr','rssi'):
                count=record.get(field+'_samples',0)
                record[field+'_avg']=round(record.pop(field+'_sum',0)/count,2) if count else None
            neighbors.append(record)
        ranked=sorted(self.edges.values(),key=lambda e:(-e['count'],e['a'],e['b']))
        return {'receiver':node(self.receiver),'period':period,'generated_at':now,'radius_km':MAP_RADIUS_KM,'rx_packets':self.rx_packets,'mapped_packets':self.mapped_packets,
                'observed_nodes':self.observed_nodes,
                'edge_count':len(ranked),'max_count':ranked[0]['count'] if ranked else 0,
                'edges':[{'from':node(e['a']),'to':node(e['b']),'count':e['count'],'last_seen':e['last_seen'],'probable':e['probable']} for e in ranked[:300]],
                'neighbors':sorted(neighbors,key=lambda n:(-n['count'],n['id'])),
                'reported_quality':self.reported_quality.finish()}

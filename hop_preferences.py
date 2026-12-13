"""Vermutete Stationszuordnungen, getrennt von Funkdaten und Messwerten.

Ein kurzer Hash ist keine Identität. Die Automatik nimmt unter geografisch
passenden Kandidaten den nächstliegenden. Eine gespeicherte Besucherwahl gilt
für dasselbe Kürzel beim selben Bezugsknoten, nicht für das ganze Funknetz.
"""
import copy
import hashlib
import hmac
import math
import secrets
import time
from collections import OrderedDict
from hop_audit import init_audit, write_audit
from decoder import distance_km, outside_map_radius, HOP_RADIUS_KM


class Preferences:
    def __init__(self, db):
        self.db = db
        db.executescript('''
        CREATE TABLE IF NOT EXISTS hop_preferences(context TEXT PRIMARY KEY, prefix TEXT NOT NULL, anchor TEXT NOT NULL, node TEXT NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS hop_preference_history(id INTEGER PRIMARY KEY, context TEXT NOT NULL, old_node TEXT, new_node TEXT, packet_id INTEGER NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS hop_preference_version(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL);
        INSERT OR IGNORE INTO hop_preference_version VALUES(1,0);
        ''')
        if 'client_ip' not in {r[1] for r in db.execute('PRAGMA table_info(hop_preference_history)')}:
            db.execute('ALTER TABLE hop_preference_history ADD COLUMN client_ip TEXT')
        init_audit(db)
        self.values = {r[0]:r[1] for r in db.execute('SELECT context,node FROM hop_preferences')}
        self.revision = db.execute('SELECT revision FROM hop_preference_version WHERE id=1').fetchone()[0]
        db.commit()

    def save(self, hop, node_id, packet_id, expected_revision, audit=None):
        if expected_revision != self.revision:
            raise ValueError('Die Zuordnung wurde inzwischen geändert. Paket neu öffnen.')
        key = hop['preference_key']; now = time.time(); old = self.values.get(key)
        with self.db:
            if node_id is None:
                self.db.execute('DELETE FROM hop_preferences WHERE context=?', (key,))
            else:
                self.db.execute('INSERT OR REPLACE INTO hop_preferences VALUES(?,?,?,?,?)',
                                (key,hop['hash'],hop['preference_anchor']['id'],node_id,now))
            self.db.execute('INSERT INTO hop_preference_history(context,old_node,new_node,packet_id,updated,client_ip) VALUES(?,?,?,?,?,?)',
                            (key,old,node_id,packet_id,now,(audit or {}).get('client_ip')))
            write_audit(self.db, dict(audit or {}, outcome='accepted', reason='reset' if node_id is None else 'saved',
                                     http_status=200, packet_id=packet_id, context=key, old_node=old, new_node=node_id))
            self.db.execute('DELETE FROM hop_preference_history WHERE id NOT IN (SELECT id FROM hop_preference_history ORDER BY id DESC LIMIT 2000)')
            self.db.execute('UPDATE hop_preference_version SET revision=revision+1 WHERE id=1')
        self.revision += 1
        if node_id is None:self.values.pop(key,None)
        else:self.values[key] = node_id


def infer_route(base, nodes, receiver_id, index, preferences, defaults=None):
    """Kopie für die Anzeige bauen; die ursprüngliche Route bleibt unverändert."""
    defaults=defaults or {}
    route = copy.deepcopy(base); hops = route['hops']; home = nodes.get(receiver_id)
    editable = {}
    for i, hop in enumerate(hops):
        # Auch zwei oder drei Bytes können im Katalog mehrdeutig sein.
        if len(hop['hash']) not in (2,4,6) or hop['state'] != 'ambiguous':continue
        candidates = [n for n in index.get(hop['hash'],[]) if distance_km(n,home) is not None and not outside_map_radius(n,home)]
        # Kontext immer aus der ursprünglichen Zuordnung bestimmen. Eigene
        # Vermutungen dürfen ihren Speicherbereich nicht nachträglich verschieben.
        anchors = [(abs(j-i),j,h['node']) for j,h in enumerate(base['hops']) if h.get('node') and distance_km(h['node'],home) is not None]
        previous = next((h['node'] for h in reversed(base['hops'][:i]) if h.get('node') and distance_km(h['node'],home) is not None),None)
        anchor = min(anchors,key=lambda a:(a[0],a[1]))[2] if anchors else home
        if not anchor:continue
        fixed_neighbors = [base['hops'][j]['node'] for j in (i-1,i+1) if 0<=j<len(hops) and base['hops'][j].get('node') and distance_km(base['hops'][j]['node'],home) is not None]
        choices = [n for n in candidates if all(n['id']!=a['id'] and distance_km(n,a)<=HOP_RADIUS_KM for a in fixed_neighbors)]
        if not fixed_neighbors and previous:
            anchor=previous
            choices=[n for n in choices if n['id']!=previous['id'] and distance_km(n,previous)<=200]
        choices.sort(key=lambda n:(distance_km(n,anchor),n['id']))
        key = receiver_id+':'+hop['hash']+':'+anchor['id']
        hop.update(preference_key=key,preference_anchor={'id':anchor['id'],'name':anchor.get('name',anchor['id'])},
                   preference_revision=preferences.revision, saved_node=preferences.values.get(key), editable=True,
                   nearby_radius_km=HOP_RADIUS_KM if fixed_neighbors else 200 if previous else 1000,
                   anchors=[{'id':a['id'],'name':a.get('name',a['id'])} for a in (fixed_neighbors or [anchor])],
                   candidate_note='Bis 300 km zu direkt zugeordneten Nachbarn.' if fixed_neighbors else 'Bis 200 km zum letzten davor bekannten Hop; unbekannte Zwischenhops bleiben Lücken.' if previous else 'Innerhalb des Kartenbereichs; ohne bekannten Vorgänger keine automatische Rückfallzuordnung.',
                   nearby_candidates=[dict(n,distances_km=[round(distance_km(n,a),1) for a in (fixed_neighbors or [anchor])]) for n in choices])
        editable[i] = choices
        chosen = next((n for n in choices if n['id']==hop['saved_node']),None)
        if chosen:hop.update(node=chosen,state='assumed',method='saved_preference')
        elif hop['saved_node']:hop['preference_warning']='Gespeicherte Station passt derzeit nicht zum Katalog oder zur räumlichen Eingrenzung; Automatik wird verwendet.'
    # Von bereits zugeordneten Nachbarn aus schrittweise ergänzen. Unbekannte
    # Kürzel bleiben unbekannt. Bei Gleichstand entscheidet die volle Kennung.
    for _ in range(len(hops)):
        proposals=[]
        for i,candidates in editable.items():
            if hops[i].get('node'):continue
            neighbors=[hops[j]['node'] for j in (i-1,i+1) if 0<=j<len(hops) and hops[j].get('node') and distance_km(hops[j]['node'],home) is not None]
            fallback=False
            if not neighbors:
                previous=next((h['node'] for h in reversed(hops[:i]) if h.get('node') and distance_km(h['node'],home) is not None),None)
                if previous:neighbors=[previous];fallback=True
                else:continue
            radius=200 if fallback else HOP_RADIUS_KM
            valid=[n for n in candidates if all(n['id']!=a['id'] and distance_km(n,a)<=radius for a in neighbors)]
            if valid:
                best=min(valid,key=lambda n:(False if fallback else n['id']!=defaults.get(hops[i]['hash']),sum(distance_km(n,a) for a in neighbors),n['id']))
                proposals.append((-len(neighbors),sum(distance_km(best,a) for a in neighbors),i,best,fallback))
        if not proposals:break
        _,_,i,best,fallback=min(proposals,key=lambda x:(x[0],x[1],x[2],x[3]['id']))
        hops[i].update(node=best,state='assumed',method='automatic_last_known' if fallback else 'automatic_hint' if best['id']==defaults.get(hops[i]['hash']) else 'automatic_nearest')
    segments=[]
    for i,(left,right) in enumerate(zip(hops,hops[1:])):
        a,b=left.get('node'),right.get('node');distance=distance_km(a,b)
        assumed=left['state']=='assumed' or right['state']=='assumed'
        if distance is None or a['id']==b['id'] or (assumed and distance>HOP_RADIUS_KM):continue
        segments.append({'hop_index':i,'from_id':a['id'],'to_id':b['id'],'from':[a['lat'],a['lon']], 'to':[b['lat'],b['lon']],
                         'probable':assumed or left['state']=='probable' or right['state']=='probable','assumed':assumed})
    route.update(segments=segments,note='≈ Automatische oder gespeicherte Vermutung; kein Identitäts- oder Funkwegnachweis. Änderungen gelten für dasselbe Kürzel beim selben Bezugsknoten. Messwerte bleiben davon getrennt.')
    return route


class Captchas:
    """Kurze Einmalaufgaben mit begrenzter Lebensdauer und Speicherbedarf.

    Das ist eine Hürde gegen einfache Bots, keine Benutzeranmeldung. Eine Aufgabe
    ist an das Browser-Cookie gebunden und nach jedem Lösungsversuch verbraucht.
    """
    def __init__(self):
        self.items=OrderedDict();self.secret=secrets.token_bytes(32)

    def issue(self, session):
        now=time.monotonic()
        for key in list(self.items):
            if self.items[key]['expires']<now:del self.items[key]
        if len(self.items)>=128 or sum(v['session']==session for v in self.items.values())>=4:
            raise ValueError('Zu viele offene Captchas. Bitte kurz warten.')
        answer=''.join(str(secrets.randbelow(10)) for _ in range(5));key=secrets.token_urlsafe(24)
        self.items[key]={'session':session,'expires':now+180,'digest':self.digest(answer),'svg':captcha_svg(answer)}
        return key

    def digest(self, answer):return hmac.digest(self.secret,answer.encode(),'sha256')

    def image(self,key,session):
        task=self.items.get(key)
        if not task or task['session']!=session or task['expires']<time.monotonic():return None
        return task['svg']

    def consume(self,key,answer,session):
        return self.check(key,answer,session)=='ok'

    def check(self,key,answer,session):
        task=self.items.get(key)
        if not task or task['session']!=session:return 'invalid'
        del self.items[key]
        if task['expires']<time.monotonic():return 'expired'
        return 'ok' if hmac.compare_digest(task['digest'],self.digest(answer)) else 'wrong'


def captcha_svg(answer):
    # Ziffern als Linienbild, nicht als HTML-Text oder Antwort im JSON liefern.
    segments=[(3,2,17,2),(18,3,18,17),(18,20,18,34),(3,35,17,35),(2,20,2,34),(2,3,2,17),(3,18,17,18)]
    masks=['012345','12','01643','01236','5612','05623','056432','012','0123456','012356']
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="230" height="64" viewBox="0 0 230 64"><rect width="230" height="64" fill="#eef5f7"/>']
    for i,c in enumerate(answer):
        angle=secrets.randbelow(15)-7
        parts.append(f'<g transform="translate({18+i*42} 12) rotate({angle} 10 18)" stroke="#172e42" stroke-width="3" stroke-linecap="round">')
        for s in masks[int(c)]:
            x1,y1,x2,y2=segments[int(s)];parts.append(f'<path d="M{x1} {y1} L{x2} {y2}"/>')
        parts.append('</g>')
    parts.append('</svg>');return ''.join(parts)

// DIE LIVESEITE: Daten anzeigen, nicht selbst Funkwege erfinden.
// Der Server liefert fertige Zuordnungen; dieser Code zeichnet sie mit Leaflet
// (dem Kartenwerkzeug). Die Kartengrundlage kommt von OpenStreetMap.
// Wichtige Daten: nodes = sichtbare Stationen, receiver = eigene Station,
// packets = Paketliste, route_info.hops = Wegpunkte, segments = zeichnbare Strecken.
// ≈ kennzeichnet eine Vermutung. Unbekannte Zwischenstationen bleiben Lücken.
// RX heißt hier empfangen, TX hier gesendet. Eine Animation beweist keinen Empfang
// bei einer anderen Station. Pause stoppt die Ansicht, nicht die Aufzeichnung.
// Die relativen api/-Adressen funktionieren auch hinter dem Proxy unter /meshcore/.

'use strict';
const $=id=>document.getElementById(id);
const nf=new Intl.NumberFormat('de-DE');
const clock=new Intl.DateTimeFormat('de-DE',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
let nodes=[], receiver=null, packets=[], direction='all', paused=false, motion=!matchMedia('(prefers-reduced-motion: reduce)').matches;
let counts={rx:0,tx:0}, stored=0, coverage={}, neighbors=[], status={}, marks=new Map(), effects=[], generation=0, eventSource=null;
const map=L.map('map',{zoomControl:false,preferCanvas:true}).setView([52.0,8.0],10);
L.control.zoom({position:'bottomleft'}).addTo(map);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',updateWhenIdle:true,keepBuffer:1}).addTo(map);
const canvas=$('effects'),ctx=canvas.getContext('2d');
let width=0,height=0,ratio=1;
// Zeichenfläche an Fenstergröße und Bildschirmauflösung anpassen.
function resize(){const box=$('map').getBoundingClientRect();width=box.width;height=box.height;ratio=Math.min(devicePixelRatio||1,2);canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);canvas.style.width=width+'px';canvas.style.height=height+'px';map.invalidateSize();}
new ResizeObserver(resize).observe($('map'));
// Texte als Text einfügen, nicht als HTML ausführen. Das ist bei
// Stationsnamen aus fremden Funkpaketen besonders wichtig.
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
// Aus einem Zeitpunkt die vergangene Zeit für die Anzeige bilden.
function age(t){if(!t)return '—';const s=Math.max(0,Math.floor(Date.now()/1000-t));return s<60?s+' s':s<3600?Math.floor(s/60)+' min':Math.floor(s/3600)+' h';}
// Den vom Server gemeldeten Verbindungszustand sichtbar machen.
function updateStatus(s){status=s;const live=s.healthy;const n=$('status');n.className='status '+(live?'':s.connected?'waiting':'error');n.lastElementChild.textContent=live?'Live verbunden':s.connected?'Warte auf Heartbeat':'Stream getrennt';$('offline').hidden=live;$('maphint').hidden=!live;updateCoverage();updateRadio();tick();}
// Anzeigen, wie viele kurze RX-Wegkennungen zugeordnet werden konnten.
function updateCoverage(){$('maphint').textContent=coverage.total?'Pfadzuordnung: '+coverage.resolved+' / '+coverage.total+' · Details':'Noch keine RX-Pfadkürzel · Details';}
// Airtime anzeigen; fehlende oder veraltete Messwerte nicht als null ausgeben.
function updateRadio(){const r=status.radio||{};$('airtime').textContent=r.stale||r.error?'—':r.tx_percent===null||r.tx_percent===undefined?'…':r.tx_percent.toLocaleString('de-DE')+' %';}
$('neighborinfo').onclick=()=>{showDialog('Erkennbare Nachbarn');$('detailbody').append(el('p','','Regional vermutete letzte Station vor Empfänger in unseren RX-Flood-Pfaden im gewählten Zeitraum. Eine direkt empfangene signierte Knoteninfo ohne Hop zählt ebenfalls. Mehrdeutige oder unbekannte Sender fehlen hier; die Zahl ist daher keine vollständige Nachbarliste.'));for(const n of neighbors)$('detailbody').append(el('p','',(n.probable_count?'≈ ':'')+n.name+' · '+nf.format(n.count)+' RX-Beobachtungen · zuletzt '+new Date(n.last_seen*1000).toLocaleString('de-DE')));};
$('airinfo').onclick=()=>{showDialog('Airtime des RAK');const r=status.radio||{};const dl=el('dl');for(const [k,v]of [['TX gesamt',(r.tx_air_secs??'—')+' s'],['RX gesamt',(r.rx_air_secs??'—')+' s'],['Messintervall',r.window_seconds?Math.round(r.window_seconds)+' s':'Noch keine zweite Messung'],['TX / RX im Intervall',(r.tx_percent??'—')+' % / '+(r.rx_percent??'—')+' %'],['Rauschpegel',(r.noise_floor??'—')+' dBm'],['Aktualisiert',r.updated?new Date(r.updated*1000).toLocaleString('de-DE'):'Noch nicht verfügbar']])dl.append(el('dt','',k),el('dd','',v));$('detailbody').append(dl,el('p','','Gerätezähler seit Neustart bzw. Statistik-Reset, im Ethernet-Heartbeat übertragen und etwa minütlich ausgewertet. Die Prozentwerte entstehen aus der Zählerdifferenz im Messintervall (Auflösung 1 Sekunde). Sie messen die Sende-/Empfangszeit dieses RAK, nicht die gesamte Kanalbelegung. Der Zeitraumfilter ändert diese Live-Messung nicht.'));if(r.error||r.stale)$('detailbody').append(el('p','','Messung gestört oder veraltet: '+(r.error||'keine aktuellen Daten')));};
// Uhr und Altersanzeigen aktualisieren; das erzeugt keine neuen Messungen.
function tick(){ $('clock').textContent=clock.format(new Date());$('lastseen').textContent=age(status.last_packet);$('heartbeat').textContent='Heartbeat: '+age(status.last_heartbeat);$('loss').textContent='Pufferverluste: '+(status.heartbeat?.dropped??'—')+' · Lücken: '+(status.sequence_gaps??0);if(status.healthy&&Date.now()/1000-status.last_heartbeat>20)updateStatus({...status,healthy:false});}
setInterval(tick,1000);
// Die bereits vorliegenden Zähler in die Übersicht schreiben.
function updateCounts(){ $('rxcount').textContent=nf.format(counts.rx||0);$('txcount').textContent=nf.format(counts.tx||0);$('nodecount').textContent=nf.format(nodes.filter(n=>n.lat!==null&&n.lon!==null).length);$('stored').textContent=nf.format(stored)+' Pakete · bis 7 Tage Historie';}
// Stationsmarker aktualisieren und nicht mehr sichtbare entfernen.
// Die Quelle einer Position und der Empfangsbezug stehen im Stationsfenster.
function renderNodes(list){nodes=list;const alive=new Set();for(const n of nodes){if(n.lat===null||n.lon===null)continue;alive.add(n.id);const home=n.id===receiver?.id;let marker=marks.get(n.id);if(!marker){marker=L.marker([n.lat,n.lon],{icon:L.divIcon({className:'station-icon',html:'<span class="station-dot'+(home?' home':'')+'"></span>',iconSize:home?[32,32]:[22,22]}),title:n.name}).addTo(map);marks.set(n.id,marker);}else marker.setLatLng([n.lat,n.lon]);const popup=el('div');popup.append(el('b','',n.name),el('div','',n.lat.toFixed(5)+' / '+n.lon.toFixed(5)),el('small','',home?'Eigener Empfänger · Empfänger':n.position_source==='reference'?'Position: '+(n.reference_name||'Externe Quelle')+' · externe Referenz'+(n.verified?' · Identität per Funk bestätigt':''):'Signierte Knoteninfo · Standort vom Knoten gemeldet'),el('pre','',n.id.slice(0,16)+'…'));if(!home&&n.observation){const evidence=n.observation.kind==='received_advert'?'Knoteninfo im eigenen RX empfangen (ggf. weitergeleitet)':'Regional vermuteter Hop im eigenen RX-Pfad';popup.append(el('div','',evidence),el('small','','Zuletzt beobachtet: '+new Date(n.observation.last_seen*1000).toLocaleString('de-DE')));}marker.bindPopup(popup);const label=el('span','',home?'Empfänger':n.name);marker.bindTooltip(label,{permanent:home,direction:'right',offset:[12,0]});}for(const [id,m]of marks){if(!alive.has(id)){m.remove();marks.delete(id);}}updateCounts();$('maphint').hidden=!status.healthy;}
// Den vom Server bewerteten Weg in Namen, ≈-Vermutungen und Fragezeichen übersetzen.
function pathText(p){const hops=p.route_info?.hops||[];if(!hops.length)return p.route==='direct'?'Direktroute · Weg nicht beobachtbar':'Pfad nicht auflösbar';return hops.map(h=>h.node?(h.state==='probable'?'≈ ':'')+h.node.name:h.hash+(h.state==='ambiguous'?(h.nearby_candidates?.length?' (? '+h.nearby_candidates.map(n=>n.name).join(' / ')+')':' (?)'):h.state==='out_of_range'?' · außerhalb 1.000 km':' · unbekannt')).join(' → ');}
// Die Paketliste neu zeichnen; ein Klick lädt das zugehörige Detail.
function renderFeed(){const feed=$('feed');feed.replaceChildren();if(!packets.length){const empty=el('div','empty','Noch keine Pakete in dieser Auswahl.');empty.append(el('small','','Empfang und Speicherung laufen auch bei pausierter Anzeige weiter.'));feed.append(empty);}for(const p of packets.slice(0,100)){const card=el('button','packet');card.type='button';const top=el('div','packet-top');top.append(el('span','direction '+p.direction,p.direction.toUpperCase()),el('span','packet-type',p.label),el('time','packet-time',clock.format(new Date(p.received_at*1000))));const path=el('div','packet-path',pathText(p));path.title=path.textContent;const signal=el('div','packet-signal');signal.append(el('span','',p.rssi===null?'AUSGESENDET':Math.round(p.rssi)+' dBm'),el('span','',p.snr===null?'':p.snr.toFixed(1)+' dB SNR'),el('span','',p.path?.length?p.path.length+' Pfadkürzel':'ohne Pfadkürzel'));card.append(top,path,signal);card.addEventListener('click',()=>showPacket(p.id));feed.append(card);}$('feedcount').textContent=packets.length;}
// Eine Datenabfrage an denselben Webserver senden und Fehler erkennen.
async function api(path){const r=await fetch('api/'+path,{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);return r.json();}
// Die passende Historie laden. Eine ältere, langsame Antwort
// darf eine inzwischen neu gewählte Ansicht nicht überschreiben.
async function refreshHistory(){const token=++generation;const d=await api('packets?limit=100&period='+$('period').value+'&direction='+direction);if(token!==generation)return;packets=d.packets;renderFeed();}
// Knoten, Status und Historie passend zum gewählten Zeitraum übernehmen.
async function loadState(){const period=$('period').value;const d=await api('state?period='+period);if(period!==$('period').value)return;if(!receiver)map.setView([d.receiver.lat,d.receiver.lon],10);receiver=d.receiver;coverage=d.coverage||{};neighbors=d.neighbors||[];$('neighborcount').textContent=neighbors.length;counts=d.counts_hour;stored=d.stored;renderNodes(d.nodes);updateStatus(d.status);if(!paused)await refreshHistory();}
// Ein neues Livepaket in Liste und Animation aufnehmen, soweit nicht pausiert.
function onPacket(p){stored++;counts[p.direction]=(counts[p.direction]||0)+1;status.last_packet=p.received_at;updateCounts();if(paused)return;if(direction==='all'||p.direction===direction){packets=[p,...packets.filter(x=>x.id!==p.id)].slice(0,100);renderFeed();}if(motion&&!document.hidden){effects.push({p,t:performance.now()});effects=effects.slice(-40);}}
// Den SSE-Ereignisstrom öffnen. Nach Wiederverbindung den Zustand neu laden,
// damit während der Unterbrechung verpasste Ereignisse nicht unbemerkt fehlen.
function connect(){eventSource=new EventSource('api/events');eventSource.addEventListener('packet',e=>onPacket(JSON.parse(e.data)));eventSource.addEventListener('nodes',()=>loadState().catch(showError));eventSource.addEventListener('status',e=>updateStatus(JSON.parse(e.data)));eventSource.addEventListener('resync',()=>loadState().catch(showError));eventSource.onopen=()=>loadState().catch(showError);eventSource.onerror=()=>updateStatus({...status,healthy:false,connected:false,error:'Webverbindung unterbrochen'});}
// Eine gestörte Verbindung sichtbar melden, statt Livebetrieb vorzutäuschen.
function showError(e){updateStatus({...status,connected:false,healthy:false,error:String(e)});$('offline').textContent='Die Liveverbindung ist unterbrochen. Automatischer Neuversuch …';}
// Ein Detailfenster leeren, beschriften und öffnen.
function showDialog(title){$('detailtitle').textContent=title;$('detailbody').replaceChildren();if(!$('detail').open)$('detail').showModal();}
// Die vollständigen Daten eines Archivpakets laden, einschließlich Rohdaten.
// Ein inzwischen geschlossenes oder gewechseltes Fenster nicht überschreiben.
async function showPacket(id){showDialog('Paket #'+id);try{const p=await api('packet/'+id);if(!$('detail').open||$('detailtitle').textContent!=='Paket #'+id)return;const dl=el('dl');const fields=[['Typ',p.label],['Richtung',p.direction.toUpperCase()],['Empfang im Collector',new Date(p.received_at*1000).toLocaleString('de-DE')],['Gerätezeit',p.device_time_status==='fallback'?'Nicht synchronisiert (MeshCore-Ersatzuhr)':p.device_time_status==='unset'||!(p.device_ts>1577836800)?'Nicht synchronisiert':new Date(p.device_ts*1000).toLocaleString('de-DE')],['RSSI / SNR',(p.rssi??'—')+' dBm / '+(p.snr??'—')+' dB'],['Sequenz / Boot',p.seq+' / '+p.boot],['Paketkennung',p.packet_hash],['Route',p.route_info?.note||p.route],['Inhalt',p.encrypted?'Verschlüsselt; wird nicht entschlüsselt':p.advert?'Signierte Knoteninfo':p.label]];for(const [k,v]of fields)dl.append(el('dt','',k),el('dd','',v));$('detailbody').append(dl,el('p','',pathText(p)));renderHopCandidates(p);if(p.error||p.advert_error)$('detailbody').append(el('p','',p.error||p.advert_error));$('detailbody').append(el('h3','','Rohpaket'),el('pre','',p.raw));}catch(e){$('detailbody').append(el('p','','Details nicht verfügbar: '+e.message));}}
const packetHopLayer=L.layerGroup().addTo(map);
// Nur die zusätzliche Weganzeige des ausgewählten Pakets entfernen.
function clearPacketHops(){packetHopLayer.clearLayers();$('packetmap').hidden=true;}
// Aufgelöste Hops und mögliche Kandidaten getrennt auf die Karte setzen.
// Orange bedeutet Vermutung; eigene TX-Abschlüsse heißen ausdrücklich Eigener Sender.
function showPacketHops(p){
 clearPacketHops();const points=new Map();let candidateCount=0;
 const add=(n,label,possible)=>{if(!Number.isFinite(n?.lat)||!Number.isFinite(n?.lon))return;
  let entry=points.get(n.id);if(!entry){entry={node:n,labels:[],possible};points.set(n.id,entry);}
  entry.labels.push(label);entry.possible=entry.possible||possible;};
 let number=0;
 for(const h of p.route_info?.hops||[]){
  const isEnd=h.state==='receiver',isTx=h.state==='transmitter',isOrigin=h.state==='signed';
  const label=isTx?'Eigener Sender':isEnd?'Empfänger':isOrigin?'Ursprung':(++number)+': '+h.hash;
  if(h.node)add(h.node,label,h.state==='probable');
  else for(const n of h.nearby_candidates||[])add(n,label+' ?',true);
 }
 for(const e of points.values()){
  const n=e.node;if(e.possible)candidateCount++;
  const popup=el('div');popup.append(el('b','',(e.possible?'≈ ':'')+n.name),el('p','',e.labels.join(' · ')),el('p','',e.possible?'Möglicher Hop: Hash und Position passen. Keine bestätigte Stationszuordnung.':'Signierter Ursprung oder eigene Empfangs-/Sendestation.'),el('pre','',n.id));
  const label=el('span','',e.labels.join(' / '));
  L.circleMarker([n.lat,n.lon],{radius:8,color:e.possible?'#f4bd6a':'#68e2c3',weight:3,fillColor:e.possible?'#f4bd6a':'#68e2c3',fillOpacity:.35,dashArray:e.possible?'3 3':undefined})
   .bindTooltip(label,{permanent:true,direction:'top',className:'packet-hop-label'}).bindPopup(popup).addTo(packetHopLayer);
 }
 for(const s of p.route_info?.segments||[])L.polyline([s.from,s.to],{color:'#68e2c3',weight:2,opacity:.65,dashArray:s.probable?'5 5':undefined}).addTo(packetHopLayer);
 $('packetmaptext').textContent='Paket #'+p.id+' · '+candidateCount+' mögliche Stationen · Orange = Vermutung';
 $('packetmap').hidden=false;$('detail').close();$('map').scrollIntoView({block:'center',behavior:'smooth'});
 if(points.size){const bounds=L.latLngBounds([...points.values()].map(e=>[e.node.lat,e.node.lon]));map.invalidateSize();map.fitBounds(bounds,{paddingTopLeft:[45,130],paddingBottomRight:[45,85],maxZoom:12});}
}
$('clearpackethops').onclick=clearPacketHops;

// Die begrenzten räumlichen Kandidaten erläutern und den Kartenknopf anbieten.
function renderHopCandidates(p){
 const button=el('button','mapbutton','Hops auf Karte anzeigen');button.id='showpackethops';button.type='button';button.onclick=()=>showPacketHops(p);$('detailbody').append(button);

 const hops=(p.route_info?.hops||[]).filter(h=>h.nearby_radius_km);
 if(hops.length){$('detailbody').append(el('h3','','Mögliche 1-Byte-Hops · 300 km'));
 for(const h of hops){const section=el('div','hop-candidates');section.append(el('strong','',h.hash+' · Bezug: '+h.anchors.map(a=>a.name).join(' / ')));
 for(const n of h.nearby_candidates)section.append(el('p','', '≈ '+n.name+' · '+n.distances_km.map(d=>nf.format(d)+' km').join(' / ')+' · Kennung '+n.id.slice(0,6)));
 if(!h.nearby_candidates.length)section.append(el('p','','Kein Kandidat mit bekannter Position innerhalb von 300 km.'));
 if(h.unlocated_candidates)section.append(el('small','',h.unlocated_candidates+' weitere Hash-Treffer ohne Position: räumlich nicht prüfbar.'));
 $('detailbody').append(section);}}
 if(p.direction==='tx')$('detailbody').append(el('p','','TX: Gelbe Blitze laufen von Empfänger aus rückwärts entlang des bekannten Pfads als Sendeeffekt. Tatsächliche Empfänger und weiterer Funkweg sind nicht bekannt.'));
}
// Bei TX nur den zusammenhängenden bekannten Abschnitt ab eigener Station
// rückwärts animieren. Das ist ein Sendeeffekt, kein Nachweis weiterer Empfänger.
function animationSegments(p){
 const segments=p.route_info?.segments||[];
 if(p.direction!=='tx')return segments;
 // TX flood paths record preceding hops, not future recipients. Animate only
 // the contiguous suffix from our transmitter, never across an unknown hop.
 const outgoing=[];let current=receiver?.id;let lastIndex=Infinity;
 for(let i=segments.length-1;i>=0;i--){const s=segments[i];if(s.to_id!==current||(Number.isInteger(s.hop_index)&&lastIndex!==Infinity&&s.hop_index!==lastIndex-1))break;lastIndex=s.hop_index;
 outgoing.push({...s,from:s.to,to:s.from,from_id:s.to_id,to_id:s.from_id});current=s.from_id;}
 return outgoing;
}
$('close').onclick=()=>$('detail').close();$('detail').addEventListener('click',e=>{if(e.target===$('detail')){$('detail').close();}});
$('info').onclick=()=>{showDialog('Was zeigt die Karte?');for(const text of ['Die angezeigten Funkpakete kommen ausschließlich vom RAK4631 am Empfänger. Grün markiert Empfang, Bernstein eine Aussendung. Auch ohne bekannten Pfad pulsiert der eigene Standort.','Namen und Positionen stammen aus signierten Funk-Knoteninfos sowie öffentlichen Knotenkatalogen. Vorrang: eigene Funkdaten, offizielle MeshCore-API, danach DM0MAX für fehlende Daten. Externe Positionen sind im Knotenfenster gekennzeichnet und werden stündlich aktualisiert. Fremde Pakete und Nachrichten werden nicht importiert. Sichtbar sind nur im gewählten Zeitraum empfangene Knoteninfos und eindeutig zugeordnete Hops eigener RX-Pakete; eine weitergeleitete Knoteninfo bedeutet keinen direkten Funkkontakt. Die Kartendarstellung ist auf 1.000 km um Empfänger begrenzt. Ausgeschlossene Hops bleiben Lücken. Eine Signatur bestätigt den Absender, nicht den tatsächlichen Standort.','Blitze verbinden auflösbare, aufeinanderfolgende Stationen eines Flood-Pfads. ≈ bedeutet regional vermutet: Kandidaten mit bekannten Standorten über 1.000 km werden vor der Zuordnung ausgeschlossen. Kurze Hashes können dennoch kollidieren; Für mehrdeutige 1-Byte-Hops werden passende Knoten bis 300 km zum unmittelbar benachbarten zugeordneten Hop geprüft. Ein räumlicher Kandidat erscheint mit ≈; mehrere werden als Möglichkeiten im Paketdetail genannt, ohne eine Strecke zu erfinden. Knoten ohne Position bleiben räumlich ungeprüft. Bei unbekannten oder mehrdeutigen Stationen bleibt eine Lücke. Direktrouten werden nicht als empfangener Weg gezeichnet.','Grüne Blitze folgen dem Empfangspfad. Gelbe TX-Blitze laufen von Empfänger aus als Sendeeffekt in Gegenrichtung entlang des bekannten Pfads; sie belegen keinen Empfang bei anderen Stationen. Die Geschwindigkeit des Blitzes ist ein Darstellungseffekt, keine Laufzeitmessung. Verschlüsselte Nachrichten bleiben verschlüsselt.','Heartbeats kommen alle fünf Sekunden. Ab 20 Sekunden ohne Heartbeat wird die Verbindung als gestört angezeigt. Der RAM-Puffer im RAK hält 64 Pakete; Überläufe und Sequenzlücken sind sichtbar. Das Webboard speichert höchstens sieben Tage und ungefähr 100.000 Pakete.','Pause hält nur die Anzeige an. Empfang und Speicherung laufen weiter. Kartenkacheln kommen von OpenStreetMap; dafür benötigt der Browser Internetzugang.'])$('detailbody').append(el('p','',text));};
$('maphint').onclick=()=>{showDialog('Pfadzuordnung');$('detailbody').append(el('p','','Auswertung der RX-Flood-Pfade unter den letzten 60 gespeicherten Paketen. Wiederholte Kürzel werden mitgezählt; Aktualisierung alle 30 Sekunden.'),el('p','',`${coverage.resolved||0} von ${coverage.total||0} Pfadkürzeln regional mit Position zugeordnet; ${coverage.ambiguous||0} mehrdeutig.`));for(const m of coverage.missing||[])$('detailbody').append(el('p','',m.hash+' · '+m.count+'× · Position oder Knoten unbekannt'));$('detailbody').append(el('p','','Die Karte zeigt im gewählten Zeitraum empfangene Knoteninfos und eindeutige Hops eurer RX-Flood-Pfade. Empfänger bleibt als eigener Standort sichtbar. Kurze Hashes können kollidieren; auch eine eindeutige Katalogzuordnung ist kein Beweis für den tatsächlichen Funkweg.'));};
$('period').onchange=()=>{clearPacketHops();loadState().catch(showError);};
for(const btn of document.querySelectorAll('[data-dir]'))btn.onclick=()=>{direction=btn.dataset.dir;for(const b of document.querySelectorAll('[data-dir]'))b.classList.toggle('selected',b===btn);refreshHistory().catch(showError);};
$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'▶ Weiter':'Ⅱ Pause';$('pause').classList.toggle('paused-note',paused);if(!paused)loadState().catch(showError);else effects=[];};
$('home').onclick=()=>map.setView(receiver?[receiver.lat,receiver.lon]:[52.0,8.0],11,{animate:true});
// Den Knopf für ein- oder ausgeschaltete Animation passend beschriften.
function setMotionLabel(){$('motion').textContent=motion?'Animation an':'Animation aus';}$('motion').onclick=()=>{motion=!motion;effects=[];setMotionLabel();};setMotionLabel();
// Ein künstliches Zickzack für den Blitzeffekt erzeugen: keine Funkmessung.
function noise(n){const x=Math.sin(n*127.1+311.7)*43758.5453;return x-Math.floor(x);}
// Pro Bildschirmbild kurzlebige Blitze zeichnen. Verlauf und Geschwindigkeit
// sind Gestaltung; unbekannte Strecken werden dadurch nicht ergänzt.
function draw(now){ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,width,height);effects=effects.filter(e=>now-e.t<3500);if(motion&&!paused&&!document.hidden){for(const e of effects){const age=(now-e.t)/1000,p=e.p,color=p.direction==='rx'?'104,226,195':'244,189,106',fade=Math.max(0,1-age/3.5);if(receiver){const c=map.latLngToContainerPoint([receiver.lat,receiver.lon]);ctx.beginPath();ctx.arc(c.x,c.y,10+age*18,0,Math.PI*2);ctx.strokeStyle=`rgba(${color},${fade*.55})`;ctx.lineWidth=1.5;ctx.stroke();}const segments=animationSegments(p);for(let si=0;si<segments.length;si++){const s=segments[si],a=map.latLngToContainerPoint(s.from),b=map.latLngToContainerPoint(s.to),dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy);if(len<2)continue;const progress=Math.min(1,age/.9),steps=Math.max(2,Math.min(60,Math.ceil(len/9)));const pts=[a];for(let j=1;j<=steps;j++){const t=j/steps;if(t>progress)break;const amp=(noise(p.id*19+si*13+j)-.5)*9*Math.sin(Math.PI*t);pts.push({x:a.x+dx*t-dy/len*amp,y:a.y+dy*t+dx/len*amp});}for(const [w,alpha]of [[7,.12],[2,.75]]){ctx.beginPath();ctx.moveTo(a.x,a.y);for(const q of pts)ctx.lineTo(q.x,q.y);ctx.lineWidth=w;ctx.strokeStyle=`rgba(${color},${fade*alpha})`;ctx.setLineDash(s.probable&&age>1.3?[4,4]:[]);ctx.stroke();}ctx.setLineDash([]);if(age<.9){ctx.beginPath();ctx.arc(a.x+dx*progress,a.y+dy*progress,2.7,0,Math.PI*2);ctx.fillStyle='#edfff9';ctx.shadowColor=`rgb(${color})`;ctx.shadowBlur=12;ctx.fill();ctx.shadowBlur=0;}}}}requestAnimationFrame(draw);}
requestAnimationFrame(draw);
(async()=>{try{await loadState();}catch(e){showError(e);}connect();})();
setInterval(async()=>{try{const period=$('period').value;const d=await api('state?period='+period);if(period!==$('period').value)return;if(!receiver)map.setView([d.receiver.lat,d.receiver.lon],10);receiver=d.receiver;coverage=d.coverage||{};neighbors=d.neighbors||[];$('neighborcount').textContent=neighbors.length;counts=d.counts_hour;stored=d.stored;renderNodes(d.nodes);updateStatus(d.status);}catch(e){showError(e);}},30000);

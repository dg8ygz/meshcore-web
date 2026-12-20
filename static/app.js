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
let serverClock=0,serverClockAt=performance.now();
const clock=new Intl.DateTimeFormat('de-DE',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
let nodes=[], receiver=null, packets=[], direction='all', paused=false, motion=!matchMedia('(prefers-reduced-motion: reduce)').matches;
let stationFilter='', stationFilterHex=false;
let counts={rx:0,tx:0}, stored=0, neighbors=[], status={}, marks=new Map(), effects=[], generation=0, eventSource=null;
const map=L.map('map',{zoomControl:false,preferCanvas:true}).setView([52.0,8.0],10);
L.control.zoom({position:'bottomleft'}).addTo(map);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',updateWhenIdle:true,keepBuffer:1}).addTo(map);
const canvas=$('effects'),ctx=canvas.getContext('2d');
let width=0,height=0,ratio=1;
// Zeichenfläche an Fenstergröße und Bildschirmauflösung anpassen.
function resize(){const box=$('map').getBoundingClientRect();width=box.width;height=box.height;ratio=Math.min(devicePixelRatio||1,2);canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);canvas.style.width=width+'px';canvas.style.height=height+'px';map.invalidateSize();updateLegendRoom();}
new ResizeObserver(resize).observe($('map'));
// Texte als Text einfügen, nicht als HTML ausführen. Das ist bei
// Stationsnamen aus fremden Funkpaketen besonders wichtig.
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
// Empfangsalter aus Serverzeit + monotoner Laufzeit berechnen. Die Rechneruhr
// des Besuchers darf keinen falschen Heartbeat-Ausfall verursachen.
function serverNow(){return serverClock?serverClock+(performance.now()-serverClockAt)/1000:Date.now()/1000;}
// Aus einem Zeitpunkt die vergangene Zeit für die Anzeige bilden.
function age(t){if(!t)return '—';const s=Math.max(0,Math.floor(serverNow()-t));return s<60?s+' s':s<3600?Math.floor(s/60)+' min':Math.floor(s/3600)+' h';}
// Den vom Server gemeldeten Verbindungszustand sichtbar machen.
function updateStatus(s){if(Number.isFinite(s.server_time)&&s.server_time!==status.server_time){serverClock=s.server_time;serverClockAt=performance.now();}status=s;const live=s.healthy;const n=$('status');n.className='status '+(live?'':s.connected?'waiting':'error');n.lastElementChild.textContent=live?(window.meshLiveMode==='polling'?'Aktuell · 5-s-Abruf':'Live verbunden'):s.connected?'Warte auf Heartbeat':'Stream getrennt';$('offline').hidden=live;updateRadio();tick();}
// Airtime anzeigen; fehlende oder veraltete Messwerte nicht als null ausgeben.
function updateRadio(){const r=status.radio||{};$('airtime').textContent=r.stale||r.error?'—':r.tx_percent===null||r.tx_percent===undefined?'…':r.tx_percent.toLocaleString('de-DE')+' %';}
$('neighborinfo').onclick=()=>{showDialog('Erkennbare Nachbarn');$('detailbody').append(el('p','','Regional vermutete letzte Station vor Empfänger in unseren RX-Flood-Pfaden im gewählten Zeitraum. Eine direkt empfangene signierte Knoteninfo ohne Hop zählt ebenfalls. Mehrdeutige oder unbekannte Sender fehlen hier; die Zahl ist daher keine vollständige Nachbarliste.'));for(const n of neighbors)$('detailbody').append(el('p','',(n.probable_count?'≈ ':'')+n.name+' · '+nf.format(n.count)+' RX-Beobachtungen · zuletzt '+new Date(n.last_seen*1000).toLocaleString('de-DE')));};
$('airinfo').onclick=()=>{showDialog('Airtime des RAK');const r=status.radio||{};const dl=el('dl');for(const [k,v]of [['TX gesamt',(r.tx_air_secs??'—')+' s'],['RX gesamt',(r.rx_air_secs??'—')+' s'],['Messintervall',r.window_seconds?Math.round(r.window_seconds)+' s':'Noch keine zweite Messung'],['TX / RX im Intervall',(r.tx_percent??'—')+' % / '+(r.rx_percent??'—')+' %'],['Rauschpegel',(r.noise_floor??'—')+' dBm'],['Aktualisiert',r.updated?new Date(r.updated*1000).toLocaleString('de-DE'):'Noch nicht verfügbar']])dl.append(el('dt','',k),el('dd','',v));$('detailbody').append(dl,el('p','','Gerätezähler seit Neustart bzw. Statistik-Reset, im Ethernet-Heartbeat übertragen und etwa minütlich ausgewertet. Die Prozentwerte entstehen aus der Zählerdifferenz im Messintervall (Auflösung 1 Sekunde). Sie messen die Sende-/Empfangszeit dieses RAK, nicht die gesamte Kanalbelegung. Der Zeitraumfilter ändert diese Live-Messung nicht.'));if(r.error||r.stale)$('detailbody').append(el('p','','Messung gestört oder veraltet: '+(r.error||'keine aktuellen Daten')));};
// Uhr und Altersanzeigen aktualisieren; das erzeugt keine neuen Messungen.
function tick(){ $('clock').textContent=clock.format(new Date());$('lastseen').textContent=age(status.last_packet);$('heartbeat').textContent='Heartbeat: '+age(status.last_heartbeat);$('loss').textContent='Pufferverluste: '+(status.heartbeat?.dropped??'—')+' · Lücken: '+(status.sequence_gaps??0);if(status.healthy&&serverNow()-status.last_heartbeat>20)updateStatus({...status,healthy:false});}
setInterval(tick,1000);
// Die bereits vorliegenden Zähler in die Übersicht schreiben.
function updateCounts(){ $('rxcount').textContent=nf.format(counts.rx||0);$('txcount').textContent=nf.format(counts.tx||0);$('nodecount').textContent=nf.format(nodes.filter(n=>n.lat!==null&&n.lon!==null).length);$('stored').textContent=nf.format(stored)+' Pakete · bis 7 Tage Historie';}
// Dieselben Standort-Symbole stehen in der Legende. Bei neuer Zuordnung
// muss auch ein schon vorhandener Marker seine Farbe wechseln.
function stationIcon(kind){return L.divIcon({className:'station-icon',html:'<span class="station-dot'+(kind==='observed'?'':' '+kind)+'"></span>',iconSize:kind==='home'?[32,32]:[22,22]});}
const legendMobile=matchMedia('(max-width:850px)');
// Auf allen Bildschirmgrößen eingeklappt starten; Öffnen bleibt eine bewusste Auswahl.
$('maplegend').open=false;
// Die geöffnete Legende bleibt unter der Hop-Leiste und ist bei wenig Platz
// innen scrollbar. Ihr Klappknopf darf nicht unter einer anderen Leiste liegen.
function updateLegendRoom(){
 const box=$('map').getBoundingClientRect(),legend=$('maplegend');
 const top=$('packetmap').hidden?box.top+80:$('packetmap').getBoundingClientRect().bottom+12;
 const summary=legend.querySelector('summary').getBoundingClientRect().height;
 legend.style.setProperty('--legend-body-room',Math.max(0,box.bottom-40-summary-top-2)+'px');
}
$('maplegend').addEventListener('toggle',updateLegendRoom);
function setLegendMode(hops,candidates=false){
 $('legend-live').hidden=hops;$('legend-hops').hidden=!hops;
 $('legend-candidates').hidden=!candidates;$('legend-context').hidden=!candidates;
 $('motion').hidden=hops;$('legend-paused').hidden=!hops;
 if(hops&&legendMobile.matches)$('maplegend').open=false;
 updateLegendRoom();
}
// Stationsmarker aktualisieren und nicht mehr sichtbare entfernen.
// Die Quelle einer Position und der Empfangsbezug stehen im Stationsfenster.
function renderNodes(list){const base=list.filter(n=>!n.display_hypothesis),ids=new Set(base.map(n=>n.id));for(const p of packets)for(const h of displayRoute(p).hops||[]){if(h.state==='assumed'&&h.node&&!ids.has(h.node.id)){base.push({...h.node,display_hypothesis:true,observation:{kind:'display_hypothesis',last_seen:p.received_at}});ids.add(h.node.id);}}nodes=base;const alive=new Set();for(const n of nodes){if(n.lat===null||n.lon===null)continue;alive.add(n.id);const home=n.id===receiver?.id,kind=home?'home':n.display_hypothesis?'assumed':'observed';let marker=marks.get(n.id);if(!marker){marker=L.marker([n.lat,n.lon],{icon:stationIcon(kind),stationKind:kind,title:n.name}).addTo(map);marks.set(n.id,marker);}else{marker.setLatLng([n.lat,n.lon]);if(marker.options.stationKind!==kind){marker.setIcon(stationIcon(kind));marker.options.stationKind=kind;}}const popup=el('div');popup.append(el('b','',n.name),el('div','',n.lat.toFixed(5)+' / '+n.lon.toFixed(5)),el('small','',home?'Eigener Empfänger · Empfänger':n.position_source==='reference'?'Position: '+(n.reference_name||'Externe Quelle')+' · externe Referenz'+(n.verified?' · Identität per Funk bestätigt':''):'Signierte Knoteninfo · Standort vom Knoten gemeldet'),el('pre','',n.id.slice(0,16)+'…'));if(!home&&n.observation){const evidence=n.observation.kind==='display_hypothesis'?'Anzeige-Vermutung; keine bestätigte RX-Station':n.observation.kind==='received_advert'?'Knoteninfo im eigenen RX empfangen (ggf. weitergeleitet)':'Regional vermuteter Hop im eigenen RX-Pfad';popup.append(el('div','',evidence),el('small','','Zuletzt beobachtet: '+new Date(n.observation.last_seen*1000).toLocaleString('de-DE')));}appendMeshcoreLink(popup,n);marker.bindPopup(popup);const label=el('span','',home?'Empfänger':n.name);marker.bindTooltip(label,{permanent:home,direction:'right',offset:[12,0]});}for(const [id,m]of marks){if(!alive.has(id)){m.remove();marks.delete(id);}}if(!$('packetmap').hidden)for(const marker of marks.values())marker.remove();updateCounts();}
// Den vom Server bewerteten Weg in Namen, ≈-Vermutungen und Fragezeichen übersetzen.
function hopFocusActive(){return !$('packetmap').hidden||($('detail').open&&!!document.querySelector('.hop-explorer'));}
function displayRoute(p){return p.display_route||p.route_info||{hops:[],segments:[]};}
function pathText(p){const hops=displayRoute(p).hops||[];if(!hops.length)return p.route==='direct'?'Direktroute · Weg nicht beobachtbar':'Pfad nicht auflösbar';return hops.map(h=>h.node?(['probable','assumed'].includes(h.state)?'≈ ':'')+h.node.name:h.hash+(h.state==='ambiguous'?(h.candidates?' (? '+h.candidates+' Kandidaten)':' (?)'):h.state==='out_of_range'?' · außerhalb 1.000 km':' · unbekannt')).join(' → ');}
// Die Paketliste neu zeichnen; ein Klick lädt das zugehörige Detail.
// Only displayed station assignments and observed IDs; never ciphertext.
function normalizeStationFilter(value){const text=value.trim(),compact=text.replace(/[ :\-]/g,'');return /^(?:[0-9a-f]{2}){1,3}$/i.test(compact)?[compact.toUpperCase(),true]:[text.toLowerCase(),false];}
function matchesStation(p){
 if(!stationFilter)return true;
 const hops=displayRoute(p).hops||[];
 if(stationFilterHex){const ids=[...(p.path||[]),...(p.trace?.route||[]),p.origin||'',...hops.map(h=>h.hash||''),...hops.map(h=>h.node?.id||'')];return ids.some(id=>id.toUpperCase().startsWith(stationFilter));}
 return [...hops.map(h=>h.node?.name||''),p.advert?.name||''].some(name=>name.toLowerCase().includes(stationFilter));
}
function stationFilterStatus(){ $('stationfilterstatus').textContent=stationFilter?'Aktiv: '+stationFilter+' · gesamter Pfad · leeren + anwenden = alle':'Gesamter Pfad · Name oder ID, z. B. AB / ABCD / ABCDEF'; }
function regionText(p,details=false){
 const r=p.region||{},names=Array.isArray(r.names)?r.names:[];
 if(r.status==='known')return names[0]||'Region ?';
 if(r.status==='unscoped')return details?'Ohne Regionskennung':'ohne Region';
 if(r.status==='ambiguous')return details?'Mehrdeutig: '+names.join(' / '):names.join(' / ')+' ?';
 return details?(r.status==='unknown'?'Unbekannte Region':'Nicht auswertbar')+(r.code?' · Code '+r.code:''):'Region ?';
}
function renderFeed(){const visible=packets.filter(matchesStation);const feed=$('feed');feed.replaceChildren();if(!visible.length){const empty=el('div','empty','Noch keine Pakete in dieser Auswahl.');empty.append(el('small','','Empfang und Speicherung laufen auch bei pausierter Anzeige weiter.'));feed.append(empty);}for(const p of visible.slice(0,100)){const card=el('button','packet');card.type='button';const top=el('div','packet-top');top.append(el('span','direction '+p.direction,p.direction.toUpperCase()),el('span','packet-type',p.label),el('time','packet-time',clock.format(new Date(p.received_at*1000))));const path=el('div','packet-path',pathText(p));path.title=path.textContent;const signal=el('div','packet-signal');signal.append(el('span','',p.rssi===null?'AUSGESENDET':Math.round(p.rssi)+' dBm'),el('span','',p.snr===null?'':p.snr.toFixed(1)+' dB SNR'),el('span','',p.path?.length?p.path.length+(p.path.length===1?' Hop':' Hops'):'0 Hops'));const region=el('span','packet-region',regionText(p));region.title=regionText(p,true)+' · Routingregion, kein Chatkanal oder Standortnachweis';signal.append(region);card.append(top,path,signal);card.addEventListener('click',()=>showPacket(p.id));feed.append(card);}$('feedcount').textContent=visible.length;}
// Eine Datenabfrage an denselben Webserver senden und Fehler erkennen.
async function api(path){const r=await meshApiFetch('api/'+path,{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);return r.json();}
// Die passende Historie laden. Eine ältere, langsame Antwort
// darf eine inzwischen neu gewählte Ansicht nicht überschreiben.
async function refreshHistory(){const token=++generation;const d=await api('packets?limit=100&period='+$('period').value+'&direction='+direction+'&station='+encodeURIComponent(stationFilter));if(token!==generation)return;packets=d.packets;stationFilterStatus();renderFeed();renderNodes(nodes.filter(n=>!n.display_hypothesis));}
// Knoten, Status und Historie passend zum gewählten Zeitraum übernehmen.
async function loadState(){const period=$('period').value;const d=await api('state?period='+period);if(period!==$('period').value)return;if(!receiver)map.setView([d.receiver.lat,d.receiver.lon],10);receiver=d.receiver;neighbors=d.neighbors||[];$('neighborcount').textContent=neighbors.length;counts=d.counts_hour;stored=d.stored;renderNodes(d.nodes);updateStatus(d.status);if(!paused)await refreshHistory();}
// Ein neues Livepaket in Liste und Animation aufnehmen, soweit nicht pausiert.
function onPacket(p){if(packets.some(existing=>existing.id===p.id))return;stored++;counts[p.direction]=(counts[p.direction]||0)+1;status.last_packet=p.received_at;updateCounts();if(paused)return;if((direction==='all'||p.direction===direction)&&matchesStation(p)){packets=[p,...packets.filter(x=>x.id!==p.id)].slice(0,100);renderFeed();}if(motion&&!document.hidden&&!hopFocusActive()){effects.push({p,t:performance.now()});effects=effects.slice(-40);}}
// Den SSE-Ereignisstrom öffnen. Nach Wiederverbindung den Zustand neu laden,
// damit während der Unterbrechung verpasste Ereignisse nicht unbemerkt fehlen.
let stateRefreshTimer=null;
function scheduleState(){if(stateRefreshTimer)return;stateRefreshTimer=setTimeout(()=>{stateRefreshTimer=null;loadState().catch(showError);},10000);}
function connect(){eventSource=new MeshLiveEvents('api/events');eventSource.addEventListener('packet',e=>onPacket(JSON.parse(e.data)));eventSource.addEventListener('route_preferences',()=>{effects=[];loadState().catch(showError);if(!$('packetmap').hidden&&packetView){const id=packetView.id;api('packet/'+id).then(p=>{if(packetView?.id===id&&!$('packetmap').hidden)showPacketHops(p);}).catch(showError);}});eventSource.addEventListener('nodes',()=>scheduleState());eventSource.addEventListener('status',e=>updateStatus(JSON.parse(e.data)));eventSource.addEventListener('resync',()=>loadState().catch(showError));let opened=false;eventSource.onopen=()=>{if(opened)scheduleState();opened=true;};eventSource.onerror=()=>updateStatus({...status,healthy:false,connected:false,error:'Webverbindung unterbrochen'});}
// Eine gestörte Verbindung sichtbar melden, statt Livebetrieb vorzutäuschen.
function showError(e){updateStatus({...status,connected:false,healthy:false,error:String(e)});$('offline').textContent='Die Liveverbindung ist unterbrochen. Automatischer Neuversuch …';}
// Ein Detailfenster leeren, beschriften und öffnen.
function showDialog(title){$('detailtitle').textContent=title;$('detailbody').replaceChildren();if(!$('detail').open)$('detail').showModal();}
// Die vollständigen Daten eines Archivpakets laden, einschließlich Rohdaten.
// Ein inzwischen geschlossenes oder gewechseltes Fenster nicht überschreiben.
async function showPacket(id){showDialog('Paket #'+id);try{const p=await api('packet/'+id);if(!$('detail').open||$('detailtitle').textContent!=='Paket #'+id)return;const dl=el('dl');const fields=[['Typ',p.label],['Richtung',p.direction.toUpperCase()],['Empfang im Collector',new Date(p.received_at*1000).toLocaleString('de-DE')],['Gerätezeit',p.device_time_status==='fallback'?'Nicht synchronisiert (MeshCore-Ersatzuhr)':p.device_time_status==='unset'||!(p.device_ts>1577836800)?'Nicht synchronisiert':new Date(p.device_ts*1000).toLocaleString('de-DE')],['RSSI / SNR',(p.rssi??'—')+' dBm / '+(p.snr??'—')+' dB'],['Sequenz / Boot',p.seq+' / '+p.boot],['Paketkennung',p.packet_hash],['Route',displayRoute(p).note||p.route],['Region',regionText(p,true)],['Inhalt',p.encrypted?'Verschlüsselt; wird nicht entschlüsselt':p.advert?'Signierte Knoteninfo':p.label]];for(const [k,v]of fields)dl.append(el('dt','',k),el('dd','',v));$('detailbody').append(dl);renderHopCandidates(p);effects=[];if(p.error||p.advert_error)$('detailbody').append(el('p','',p.error||p.advert_error));$('detailbody').append(el('h3','','Rohpaket'),el('pre','',p.raw));}catch(e){$('detailbody').append(el('p','','Details nicht verfügbar: '+e.message));}}
const packetHopLayer=L.layerGroup().addTo(map);
// Eine noch nicht gespeicherte Auswahl ist nur eine Vorschau. Erst das
// Captcha-Formular speichert sie als gemeinsame Anzeige-Vermutung auf dem Server.
let packetView=null;
const reopenHops=el('button','iconbutton','Hop-Auswahl');
reopenHops.type='button';reopenHops.onclick=()=>{if(packetView)showPacket(packetView.id);};
$('packetmap').insertBefore(reopenHops,$('clearpackethops'));

// Bei einem anderen Paket oder bewusstem Löschen alle eigenen Annahmen verwerfen.
function clearPacketHops(reset=true){packetHopLayer.clearLayers();$('packetmap').hidden=true;setLegendMode(false);for(const marker of marks.values())if(!map.hasLayer(marker))marker.addTo(map);if(reset)packetView=null;}
function hopName(h){
 if(h.node)return (h.state==='assumed'?h.hash+' · ≈ ':h.state==='probable'?'≈ ':'')+h.node.name;
 return h.hash+' · '+(h.state==='ambiguous'?(h.candidates||0)+' Kandidaten':h.state==='out_of_range'?'außerhalb des Bereichs':'unbekannt');
}
function hopRole(h,i){return h.state==='transmitter'?'Eigener Sender':h.state==='receiver'?'Empfänger':h.state==='signed'?'Ursprung':'Hop '+(i+1)+' · '+h.hash;}
function hasPosition(n){return Number.isFinite(n?.lat)&&Number.isFinite(n?.lon);}

// Standardansicht: zugeordnete Stationen und eigene Auswahlen. Bei focusIndex
// zusätzlich die räumlich passenden Kandidaten genau dieses Hops einblenden.
function hopMapPadding(){
 const box=$('map').getBoundingClientRect(),banner=$('packetmap').getBoundingClientRect(),legend=$('maplegend').getBoundingClientRect();
 return {paddingTopLeft:[45,Math.max(130,banner.bottom-box.top+35)],paddingBottomRight:[45,Math.max(85,box.bottom-legend.top+20)]};
}
function showPacketHops(p,focusIndex=null){
 clearPacketHops(false);
 const hops=displayRoute(p).hops||[],choices=packetView?.id===p.id?packetView.choices:new Map();
 const points=new Map(),focusCandidates=focusIndex!==null?(hops[focusIndex]?.nearby_candidates||[]).filter(hasPosition):[],focusIds=new Set(focusCandidates.map(n=>n.id));
 const add=(n,label,possible,manual=false)=>{
  if(!hasPosition(n))return;
  let entry=points.get(n.id);if(!entry){entry={node:n,labels:[],possible,manual};points.set(n.id,entry);}
  entry.labels.push(label);entry.possible=entry.possible||possible;entry.manual=entry.manual||manual;
 };
 hops.forEach((h,i)=>{
  const chosen=choices.get(i),role=hopRole(h,i);
  if(chosen)add(chosen,role+' · Vorschau',true,true);
  else if(h.node)add(h.node,role+(h.state==='assumed'?' · Vermutung':''),['probable','assumed'].includes(h.state));
  if(i===focusIndex&&h.editable)for(const n of h.nearby_candidates||[])if(n.id!==chosen?.id)add(n,role+' ?',true);
 });
 for(const e of points.values()){
  const n=e.node;
  const popup=el('div');popup.append(el('b','',(e.possible?'≈ ':'')+n.name),el('p','',e.labels.join(' · ')),el('p','',e.manual?'Von dir gewählte Annahme. Keine bestätigte Stationszuordnung.':e.possible?'Möglicher Hop: Hash und Position passen. Keine bestätigte Stationszuordnung.':'Signierter Ursprung oder eigene Empfangs-/Sendestation.'),el('pre','',n.id));
  appendMeshcoreLink(popup,n);
  // Im Kandidatenmodus stehen die anklickbaren Alternativen im Vordergrund.
  // Die Auswahl öffnet anschließend dasselbe geprüfte Captcha-Formular wie die Liste.
  const candidate=focusIds.has(n.id),muted=focusIndex!==null&&!candidate;
  if(candidate){
   const choose=el('button','mapbutton','Diese Station auswählen');choose.type='button';choose.dataset.candidateId=n.id;
   choose.onclick=async()=>{
    if(packetView?.id!==p.id)return;
    packetView.activeHop=focusIndex;packetView.choices.set(focusIndex,n);packetView.pendingMapChoice={hop:focusIndex,node:n.id};
    map.closePopup();await showPacket(p.id);
   };popup.append(choose);
  }
  L.circleMarker([n.lat,n.lon],{radius:candidate?12:e.manual?10:8,color:candidate||e.possible?'#8cbcff':'#68e2c3',weight:candidate?4:3,fillColor:candidate||e.possible?'#174c9c':'#68e2c3',fillOpacity:candidate?.7:muted?.12:.35,opacity:muted?.3:1,dashArray:candidate?undefined:e.possible?'3 3':undefined,candidateId:candidate?n.id:null})
   .bindTooltip(el('span','',candidate?n.name:e.labels.join(' / ')),{permanent:true,direction:'top',className:'packet-hop-label'}).bindPopup(popup,{maxWidth:Math.min(260,innerWidth-90),autoPanPaddingTopLeft:[45,250],autoPanPaddingBottomRight:hopMapPadding().paddingBottomRight}).addTo(packetHopLayer);
 }
 for(const s of displayRoute(p).segments||[]){if(choices.has(s.hop_index)||choices.has(s.hop_index+1))continue;L.polyline([s.from,s.to],{color:s.assumed?'#8cbcff':'#68e2c3',weight:2,opacity:.65,dashArray:s.probable?'5 5':undefined,assumed:!!s.assumed}).addTo(packetHopLayer);}
 // Angenommene Linien nur zwischen unmittelbar benachbarten Wegpunkten zeichnen.
 // Ein ungelöster Hop dazwischen bleibt eine Lücke, selbst wenn Endpunkte bekannt sind.
 for(let i=1;i<hops.length;i++){
  const a=choices.get(i-1)||hops[i-1].node,b=choices.get(i)||hops[i].node;
  if((choices.has(i-1)||choices.has(i))&&hasPosition(a)&&hasPosition(b)&&a.id!==b.id&&L.latLng(a.lat,a.lon).distanceTo(L.latLng(b.lat,b.lon))<=300000)
   L.polyline([[a.lat,a.lon],[b.lat,b.lon]],{color:'#8cbcff',weight:3,dashArray:'2 8',assumed:true}).bindTooltip('Angenommener Verlauf · nicht bestätigt').addTo(packetHopLayer);
 }
 // Linien dürfen den Klick auf einen darüberliegenden Kandidaten nicht abfangen.
 for(const layer of packetHopLayer.getLayers())if(layer instanceof L.CircleMarker)layer.bringToFront();
 $('packetmaptext').textContent='Paket #'+p.id+' · '+(choices.size?'Vorschau · noch nicht gespeichert':'Vermuteter Verlauf · Automatik / gespeicherte Wahl')+(focusIndex!==null?' · Kandidaten für '+hops[focusIndex].hash:'')+' · Blau = Vermutung';
 $('packetmap').hidden=false;setLegendMode(true,focusIndex!==null);effects=[];for(const marker of marks.values())marker.remove();$('detail').close();$('map').scrollIntoView({block:'center',behavior:'smooth'});
 // Beim Auswählen auf die Kandidaten zoomen, nicht auf den gesamten Paketpfad.
 const zoomNodes=focusCandidates.length?focusCandidates:[...points.values()].map(e=>e.node);
 if(zoomNodes.length){const bounds=L.latLngBounds(zoomNodes.map(n=>[n.lat,n.lon]));map.invalidateSize();map.fitBounds(bounds,{...hopMapPadding(),maxZoom:14,animate:false});}
}
$('clearpackethops').onclick=()=>clearPacketHops();

// Die kompakte Leiste ersetzt lange Namensketten. Nur der angeklickte Hop öffnet
// seine Kandidatenliste. Gespeicherte Wahlen helfen der Anzeige-Zuordnung;
// sie verändern keine ursprünglichen Funkdaten oder Messwerte.
// Vorschläge gelten sofort für die Anzeige. Eine Besucheränderung wird erst
// nach erfolgreichem Captcha auf dem Server für diesen Bezugsknoten gespeichert.
function renderHopCandidates(p){
 if(packetView?.id!==p.id){clearPacketHops();packetView={id:p.id,choices:new Map(),activeHop:null};}
 const view=packetView,hops=displayRoute(p).hops||[];
 const section=el('section','hop-explorer'),nav=el('nav','hop-nav'),list=el('ol','hop-strip');
 nav.setAttribute('aria-label','Paketpfad: Hop für Details auswählen');nav.append(list);
 section.append(el('h3','','Vermuteter Paketpfad'),el('p','hop-explanation','Die Karte verwendet automatisch passende Vermutungen. Kürzel anklicken, um eine andere Station mit Bearbeiter-Passwort dauerhaft für alle Besucher zu speichern.'),nav);
 const panel=el('div','hop-panel');panel.id='hop-panel';panel.hidden=true;
 const controls=el('div','hop-controls'),show=el('button','mapbutton','Vermuteten Verlauf auf Karte anzeigen');
 show.id='showpackethops';show.type='button';show.onclick=()=>showPacketHops(p);
 controls.append(show);section.append(panel,controls);$('detailbody').append(section);
 let captcha=null;
 function paintNav(){
  list.replaceChildren();
  hops.forEach((h,i)=>{
   const item=el('li'),chosen=view.choices.get(i),button=el('button','hop-chip'+(chosen||h.state==='assumed'?' assumed':''),chosen?h.hash+' · Vorschau: '+chosen.name:hopName(h));
   button.type='button';button.dataset.hopIndex=i;button.title=button.textContent;
   button.setAttribute('aria-controls',panel.id);button.setAttribute('aria-expanded',String(view.activeHop===i));
   button.onclick=()=>{view.activeHop=view.activeHop===i?null:i;paintNav();paintPanel();list.querySelector('[data-hop-index="'+i+'"]').focus();};
   item.append(button);if(i<hops.length-1){const arrow=el('span','hop-arrow','→');arrow.setAttribute('aria-hidden','true');item.append(arrow);}list.append(item);
  });
  if(!hops.length)list.append(el('li','','Kein rekonstruierbarer Pfad.'));
 }
 function paintPanel(){
  panel.replaceChildren();const i=view.activeHop;panel.hidden=i===null;if(i===null||!hops[i])return;
  const h=hops[i];panel.append(el('h4','',hopRole(h,i)));
  if(h.node)panel.append(el('p','',hopName(h)));
  if(!h.editable){
   panel.append(el('p','',h.state==='probable'?'Regional vermutete Zuordnung.':h.state==='signed'?'Signierte Knoteninfo; Position vom Knoten gemeldet.':h.node?'Eigene Station aus dem lokalen Empfangs-/Sendekontext.':'Keine räumlich passende Station bekannt.'));return;
  }
  panel.append(el('p','',h.method==='saved_preference'?'Gespeicherte Bearbeiterwahl · weiterhin eine Vermutung.':h.method==='automatic_last_known'?'Automatik: nächster Kandidat bis 200 km vom letzten bekannten Hop · weiterhin eine Vermutung.':h.method==='automatic_hint'?'Automatik: bevorzugter Stationshinweis · weiterhin eine Vermutung.':h.node?'Automatik: räumlich naheliegender Kandidat · weiterhin eine Vermutung.':'Automatik konnte keinen angrenzenden Kandidaten auswählen.'),
   el('p','hop-scope','Gilt dauerhaft für '+h.hash+' beim Bezugsknoten '+h.preference_anchor.name+' — auch in anderen Paketen und für andere Besucher.'));
  if(h.preference_warning)panel.append(el('p','hop-caution',h.preference_warning));
  const candidates=h.nearby_candidates||[];
  panel.append(el('p','',candidates.length+' auswählbare Kandidaten. '+h.candidate_note));
  const all=el('button','mapbutton','Kandidaten auf Karte ansehen');all.type='button';all.onclick=()=>showPacketHops(p,i);panel.append(all);
  const fieldset=el('fieldset','hop-options');fieldset.append(el('legend','','Andere Station auswählen'));
  const savebox=el('div','hop-save-box');
  for(const n of candidates){
   const label=el('label','hop-option'),input=el('input');input.type='radio';input.name='hop-'+i;input.value=n.id;input.checked=(view.choices.get(i)||h.node)?.id===n.id;
   const text=el('span');text.append(el('strong','',n.name),el('small','',n.distances_km.map(d=>nf.format(d)+' km').join(' / ')+' zum Bezug · Kennung '+n.id.slice(0,6)));
   input.onchange=()=>{view.choices.set(i,n);clearPacketHops(false);paintNav();openSave(n.id);};label.append(input,text);fieldset.append(label);
  }
  panel.append(fieldset);
  if(h.node&&h.method!=='saved_preference'){const accept=el('button','mapbutton','Vorschlag übernehmen');accept.type='button';accept.onclick=()=>openSave(h.node.id);panel.append(accept);}
  if(h.saved_node){const automatic=el('button','iconbutton','Gespeicherte Wahl auf Automatik zurückstellen');automatic.type='button';automatic.onclick=()=>openSave(null);panel.append(automatic);}
  panel.append(savebox,el('p','hop-caution','Keine bestätigte Stationsidentität. Funkdaten, Heatmap-Zählungen und SNR-Messwerte werden nicht umgeschrieben.'));
  async function openSave(nodeId){
   savebox.replaceChildren();const form=el('form','hop-save-form'),caption=el('p','',nodeId?'Diese Station dauerhaft als Vermutung speichern: '+(candidates.find(n=>n.id===nodeId)?.name||nodeId):'Gespeicherte Wahl entfernen und künftig wieder automatisch vermuten:'),img=el('img','captcha-image');
   img.alt='Captcha: fünf abgebildete Ziffern eingeben';img.width=230;img.height=64;
   const label=el('label','','Captcha'),answer=el('input');answer.type='text';answer.inputMode='numeric';answer.autocomplete='off';answer.pattern='[0-9]{5}';answer.maxLength=5;answer.required=true;label.append(answer);
   const submit=el('button','mapbutton','Dauerhaft für alle speichern'),reload=el('button','iconbutton','Neues Captcha'),feedback=el('p','hop-feedback');submit.type='submit';submit.disabled=true;reload.type='button';feedback.setAttribute('role','status');
   const editorLabel=el('label','','Bearbeiter-Passwort'),editor=el('input');editor.type='password';editor.autocomplete='current-password';editor.required=true;editor.maxLength=128;editorLabel.append(editor);
   form.append(caption,editorLabel,img,label,submit,reload,feedback);savebox.append(form);
   async function loadCaptcha(force=false){
    submit.disabled=true;reload.disabled=true;
    try{if(force||!captcha)captcha=await api('hop-captcha');if(!form.isConnected)return;await meshApiImage(img,captcha.image);if(!form.isConnected)return;answer.value='';submit.disabled=false;}
    catch(e){feedback.textContent='Captcha nicht verfügbar: '+e.message;}finally{reload.disabled=false;}
   }
   reload.onclick=()=>loadCaptcha(true);
   form.onsubmit=async e=>{
    e.preventDefault();if(!captcha)return;
    if(location.protocol!=='https:'&&!['localhost','127.0.0.1','[::1]'].includes(location.hostname)){feedback.textContent='Zum Speichern bitte HTTPS oder einen lokalen SSH-Tunnel verwenden.';return;}
    submit.disabled=true;reload.disabled=true;feedback.textContent='Speichere …';
    try{
     const response=await meshApiFetch('api/hop-preferences',{method:'POST',headers:{'Content-Type':'application/json','X-MeshCore-Edit':'1','X-MeshCore-Editor-Key':editor.value},body:JSON.stringify({packet_id:p.id,hop_index:i,node_id:nodeId,revision:h.preference_revision,captcha_id:captcha.id,captcha_answer:answer.value})});
     editor.value='';captcha=null;if(!response.ok)throw Error(await response.text());
     const result=await response.json();view.choices.clear();await showPacket(p.id);await loadState();
     if($('detail').open&&$('detailtitle').textContent==='Paket #'+p.id){const note=el('p','hop-success','Dauerhaft gespeichert: '+result.scope);note.setAttribute('role','status');$('detailbody').prepend(note);}
    }catch(error){feedback.textContent=error.message;captcha=null;await loadCaptcha(true);}finally{submit.disabled=false;reload.disabled=false;}
   };
   await loadCaptcha();
   if(form.isConnected){form.scrollIntoView({block:'nearest'});answer.focus({preventScroll:true});}
  }
  if(view.pendingMapChoice?.hop===i){
   const selection=view.pendingMapChoice;delete view.pendingMapChoice;
   if(candidates.some(n=>n.id===selection.node))openSave(selection.node);
   else savebox.append(el('p','hop-caution','Der gewählte Kandidat ist inzwischen nicht mehr verfügbar. Bitte erneut auswählen.'));
  }
 }
 paintNav();paintPanel();
 if(p.direction==='tx')$('detailbody').append(el('p','','TX: Gelbe Blitze sind ein Sendeeffekt entlang des vermuteten bisherigen Pfads. Tatsächliche Empfänger und weiterer Funkweg sind nicht bekannt.'));
}
// Bei TX nur den zusammenhängenden bekannten Abschnitt ab eigener Station
// rückwärts animieren. Das ist ein Sendeeffekt, kein Nachweis weiterer Empfänger.
function animationSegments(p){
 const segments=displayRoute(p).segments||[];
 if(p.direction!=='tx')return segments;
 // TX flood paths record preceding hops, not future recipients. Animate only
 // the contiguous suffix from our transmitter, never across an unknown hop.
 const outgoing=[];let current=receiver?.id;let lastIndex=Infinity;
 for(let i=segments.length-1;i>=0;i--){const s=segments[i];if(s.to_id!==current||(Number.isInteger(s.hop_index)&&lastIndex!==Infinity&&s.hop_index!==lastIndex-1))break;lastIndex=s.hop_index;
 outgoing.push({...s,from:s.to,to:s.from,from_id:s.to_id,to_id:s.from_id});current=s.from_id;}
 return outgoing;
}
$('close').onclick=()=>$('detail').close();$('detail').addEventListener('click',e=>{if(e.target===$('detail')){$('detail').close();}});
$('info').onclick=()=>{showDialog('Was zeigt die Karte?');
 const resources=el('p','');
 for(const [label,url] of [['GitHub-Repository','https://github.com/dg8ygz/meshcore-web'],['API-Hilfe','https://github.com/dg8ygz/meshcore-web/blob/main/API.md']]){
  if(resources.childNodes.length)resources.append(document.createTextNode(' · '));
  const link=el('a','',label);link.href=url;link.target='_blank';link.rel='noopener noreferrer';resources.append(link);
 }
 $('detailbody').append(resources);
for(const text of ['Die angezeigten Funkpakete kommen ausschließlich vom RAK4631 am Empfänger. Grüne Blitze markieren Empfang, gelbe Blitze eine Aussendung. Die Standortmarker haben eine eigene Bedeutung: Grün ist Empfänger, hellgraue Kreise sind beobachtete Stationen und dunkelblaue Rauten mit hellem Rand sind Anzeige-Vermutungen. Auch ohne bekannten Pfad pulsiert der eigene Standort.','Namen und Positionen stammen aus signierten Funk-Knoteninfos sowie öffentlichen Knotenkatalogen. Vorrang: eigene Funkdaten, offizielle MeshCore-API, danach DM0MAX für fehlende Daten. Externe Positionen sind im Knotenfenster gekennzeichnet und werden stündlich aktualisiert. Fremde Pakete und Nachrichten werden nicht importiert. Sichtbar sind im gewählten Zeitraum empfangene Knoteninfos, zugeordnete Hops eigener RX-Pakete und blau markierte Anzeige-Vermutungen; eine weitergeleitete Knoteninfo bedeutet keinen direkten Funkkontakt. Die Kartendarstellung ist auf 1.000 km um Empfänger begrenzt. Ausgeschlossene Hops bleiben Lücken. Eine Signatur bestätigt den Absender, nicht den tatsächlichen Standort.','Blitze verbinden auflösbare, aufeinanderfolgende Stationen eines Flood-Pfads. ≈ bedeutet regional vermutet: Kandidaten mit bekannten Standorten über 1.000 km werden vor der Zuordnung ausgeschlossen. Kurze Hashes können dennoch kollidieren; Für mehrdeutige 1-Byte-Hops werden passende Knoten bis 300 km zum unmittelbar benachbarten zugeordneten Hop geprüft. Mehrdeutige kurze Hop-Kennungen werden automatisch räumlich vermutet. ≈ und gestrichelte Blitze kennzeichnen vermutete Abschnitte. In der Hop-Ansicht markieren blaue Punkte und Linien zusätzliche Anzeige-Vermutungen; kräftige blaue Kreise sind auswählbare Kandidaten und blasse Punkte zeigen den übrigen Pfad. Im Paketdetail kann jeder Besucher nach einem Captcha einen Vorschlag übernehmen oder ändern; gespeichert wird die Wahl für dasselbe Kürzel beim selben Bezugsknoten. Das bestätigt keine Stationsidentität und verändert keine SNR-Messwerte. Knoten ohne Position bleiben räumlich ungeprüft. Ohne passende Vermutung bleibt eine Lücke. In der Hop-Karte ruhen Liveblitze und andere Stationsmarker, bis die Hop-Ansicht geschlossen wird. Direktrouten werden nicht als empfangener Weg gezeichnet.','Grüne Blitze folgen dem Empfangspfad. Gelbe TX-Blitze laufen von Empfänger aus als Sendeeffekt in Gegenrichtung entlang des bekannten Pfads; sie belegen keinen Empfang bei anderen Stationen. Die Geschwindigkeit des Blitzes ist ein Darstellungseffekt, keine Laufzeitmessung. Verschlüsselte Nachrichten bleiben verschlüsselt.','Heartbeats kommen alle fünf Sekunden. Ab 20 Sekunden ohne Heartbeat wird die Verbindung als gestört angezeigt. Der RAM-Puffer im RAK hält 64 Pakete; Überläufe und Sequenzlücken sind sichtbar. Das Webboard speichert höchstens sieben Tage und ungefähr 100.000 Pakete.','Pause hält nur die Anzeige an. Empfang und Speicherung laufen weiter. Kartenkacheln kommen von OpenStreetMap; dafür benötigt der Browser Internetzugang.'])$('detailbody').append(el('p','',text));};
$('stationfilter').onsubmit=async event=>{
 event.preventDefault();[stationFilter,stationFilterHex]=normalizeStationFilter($('stationquery').value);
 renderFeed();$('stationfilterstatus').textContent='Filter wird angewendet …';
 const requestedFilter=stationFilter;
 try{await refreshHistory();}catch(error){if(requestedFilter===stationFilter)$('stationfilterstatus').textContent='Filter nicht vollständig geladen: '+error.message;}
};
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
function draw(now){ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,width,height);effects=effects.filter(e=>now-e.t<3500);if(motion&&!paused&&!document.hidden&&!hopFocusActive()){for(const e of effects){const age=(now-e.t)/1000,p=e.p,color=p.direction==='rx'?'104,226,195':'244,189,106',fade=Math.max(0,1-age/3.5);if(receiver){const c=map.latLngToContainerPoint([receiver.lat,receiver.lon]);ctx.beginPath();ctx.arc(c.x,c.y,10+age*18,0,Math.PI*2);ctx.strokeStyle=`rgba(${color},${fade*.55})`;ctx.lineWidth=1.5;ctx.stroke();}const segments=animationSegments(p);for(let si=0;si<segments.length;si++){const s=segments[si],segmentColor=color,a=map.latLngToContainerPoint(s.from),b=map.latLngToContainerPoint(s.to),dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy);if(len<2)continue;const progress=Math.min(1,age/.9),steps=Math.max(2,Math.min(60,Math.ceil(len/9)));const pts=[a];for(let j=1;j<=steps;j++){const t=j/steps;if(t>progress)break;const amp=(noise(p.id*19+si*13+j)-.5)*9*Math.sin(Math.PI*t);pts.push({x:a.x+dx*t-dy/len*amp,y:a.y+dy*t+dx/len*amp});}for(const [w,alpha]of [[7,.12],[2,.75]]){ctx.beginPath();ctx.moveTo(a.x,a.y);for(const q of pts)ctx.lineTo(q.x,q.y);ctx.lineWidth=w;ctx.strokeStyle=`rgba(${segmentColor},${fade*alpha})`;ctx.setLineDash(s.probable||s.assumed?[4,4]:[]);ctx.stroke();}ctx.setLineDash([]);if(age<.9){ctx.beginPath();ctx.arc(a.x+dx*progress,a.y+dy*progress,2.7,0,Math.PI*2);ctx.fillStyle='#edfff9';ctx.shadowColor=`rgb(${segmentColor})`;ctx.shadowBlur=12;ctx.fill();ctx.shadowBlur=0;}}}}requestAnimationFrame(draw);}
requestAnimationFrame(draw);
(async()=>{try{await loadState();}catch(e){showError(e);}connect();})();
setInterval(async()=>{try{const period=$('period').value;const d=await api('state?period='+period);if(period!==$('period').value)return;if(!receiver)map.setView([d.receiver.lat,d.receiver.lon],10);receiver=d.receiver;neighbors=d.neighbors||[];$('neighborcount').textContent=neighbors.length;counts=d.counts_hour;stored=d.stored;renderNodes(d.nodes);updateStatus(d.status);}catch(e){showError(e);}},30000);

'use strict';
const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('de-DE',{maximumFractionDigits:1});
const map=L.map('map',{zoomControl:false,preferCanvas:true}).setView([52.0,8.0],10);L.control.zoom({position:'bottomleft'}).addTo(map);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',updateWhenIdle:true,keepBuffer:1}).addTo(map);
const layers=L.layerGroup().addTo(map);let data=null,links=new Map(),paused=false,motion=!matchMedia('(prefers-reduced-motion: reduce)').matches,generation=0,receiverHealthy=null,fetchFailed=false;
// Beschriftungen als Text erzeugen, damit Stationsnamen keinen Code ausführen.
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
// Abruffehler und unterbrochenen Funkdatenstrom getrennt berücksichtigen.
// Geladene Messwerte allein beweisen keine aktive Geräteverbindung.
function updateStatus(){const text=fetchFailed?'Abruf gestört':receiverHealthy===false?'Paketstream unterbrochen':receiverHealthy===true?(window.meshLiveMode==='polling'?'Aktuell · 5-s-Abruf':'Empfänger verbunden'):'Messwerte geladen';$('status').textContent=text;$('status').className='status'+(fetchFailed||receiverHealthy===false?' error':'');}
// Einen vorhandenen dB-Wert lesbar formatieren; fehlende Werte bleiben ein Strich.
function db(v){return Number.isFinite(v)?nf.format(v)+' dB':'—';}
// SNR in eine Farbskala umrechnen. Das ist eine Anzeigeentscheidung,
// keine allgemeine Grenze für zuverlässige Dekodierung.
function color(snr){const t=Math.max(0,Math.min(1,(snr+20)/30)),stops=[[255,109,85],[233,198,109],[104,226,195]],i=t<.5?0:1,u=t<.5?t*2:(t-.5)*2;return 'rgb('+stops[i].map((x,j)=>Math.round(x+(stops[i+1][j]-x)*u)).join(',')+')';}
// Messwerte und deren Einschränkungen im Stationsfenster zusammenstellen.
function popup(n){const p=el('div');p.append(el('b','',(n.probable_count?'≈ ':'')+n.name+' → Empfänger'),el('p','','SNR Ø '+db(n.snr_avg)+' · zuletzt '+db(n.snr_last)),el('p','','Min '+db(n.snr_min)+' / Max '+db(n.snr_max)),el('p','','RSSI Ø '+(n.rssi_avg===null?'—':nf.format(n.rssi_avg)+' dBm')),el('p','',nf.format(n.snr_samples)+' Messungen'),el('p','',Number.isFinite(n.distance_km)?'Entfernung zu Empfänger: '+nf.format(n.distance_km)+' km':'Entfernung unbekannt'),el('small','','Letzter Empfang: '+new Date(n.last_seen*1000).toLocaleString('de-DE')),el('p','',n.probable_count?'≈ Regional vermutete Senderzuordnung; Empfangsrichtung zu Empfänger.':'Signierte Knoteninfo ohne Hop; Empfangsrichtung zu Empfänger.'));if(n.position_source==='reference')p.append(el('small','','Position: '+n.reference_name));appendMeshcoreLink(p,n);return p;}
// Fremdberichte sind unsignierte Angaben; Kürzel sind nur Katalogzuordnungen.
function endpointName(e){return (e.node ? (e.state==='probable'?'≈ ':'')+e.node.name : null) || (e.prefix ? e.prefix+' (?)' : 'Unbekannte Sender');}
function reportedTitle(n){return endpointName(n.from)+' → '+endpointName(n.to);}
function reportedPopup(n){
 const p=el('div');
 p.append(el('b','',reportedTitle(n)),el('p','',(n.source==='trace'?'Trace':'Discovery')+' · gemeldeter SNR · unsigniert'),el('p','','SNR Ø '+db(n.snr_avg)+' · zuletzt '+db(n.snr_last)),el('p','','Min '+db(n.snr_min)+' / Max '+db(n.snr_max)),el('p','',nf.format(n.snr_samples)+' Messungen nach Duplikatfilter'),el('small','','Zuletzt beobachtet: '+new Date(n.last_seen*1000).toLocaleString('de-DE')));
 for(const [role,e] of [['Sender',n.from],['Empfänger',n.to]]){
  const reason={unknown_sender:'nicht im Paket identifiziert; die Messreihe kann verschiedene Sender enthalten',unknown:'nicht im Katalog',ambiguous:e.candidates+' passende Katalogeinträge',out_of_range:'außerhalb 1.000 km',probable:'≈ regional zugeordnet; kurzer Hash ist kein Identitätsnachweis',reported_id:'gemeldeter öffentlicher Schlüssel, ohne Signatur',local_request:'eigener Discovery-Aufruf innerhalb 60 Sekunden'}[e.state]||e.state;
  p.append(el('p','',role+': '+endpointName(e)+' · '+reason));
  if(e.node)appendMeshcoreLink(p,e.node);
 }
 p.append(el('small','','SNR gemessen beim genannten Empfänger. Keine Aussage über die Gegenrichtung.'));
 return p;
}
function locatedNode(n){return n&&Number.isFinite(n.lat)&&Number.isFinite(n.lon);}
function render(){
 if(!data)return;
 layers.clearLayers();links.clear();$('feed').replaceChildren();
 const field='snr_'+$('metric').value,source=$('source').value,minimum=Number($('minimum').value);
 const local=(source==='all'||source==='local')?data.neighbors.map(n=>({...n,source:'local'})):[];
 const reported=(data.reported_quality?.reports||[]).filter(n=>source==='all'||source===n.source);
 const rows=[...local,...reported].filter(n=>(n.snr_samples||0)>=minimum&&Number.isFinite(n[field])).sort((a,b)=>a[field]-b[field]);
 let lineCount=0,markerOnly=0;
 const home=[data.receiver.lat,data.receiver.lon],homePopup=el('div');
 homePopup.append(el('b','',data.receiver.name||'Empfänger'));appendMeshcoreLink(homePopup,data.receiver);
 L.circleMarker(home,{radius:7,color:'#e6fff6',fillColor:'#68e2c3',fillOpacity:1}).bindTooltip(el('span','','Eigener Empfänger')).bindPopup(homePopup).addTo(layers);
 for(const n of rows){
  const own=n.source==='local',c=color(n[field]),content=own?popup(n):reportedPopup(n);
  const start=own?n:n.from.node,end=own?data.receiver:n.to.node;
  let line=null,marker=null;
  if(locatedNode(start)&&locatedNode(end)&&start.id!==end.id){
   line=L.polyline([[start.lat,start.lon],[end.lat,end.lon]],{color:c,weight:4,opacity:.8,...(own?{}:{dashArray:'7 7'})}).bindPopup(content).bindTooltip(el('span','',own?n.name+' → '+data.receiver.name:reportedTitle(n))).addTo(layers);
   lineCount++;if(own)links.set(n.id,line);
   else {
    const a=map.project([start.lat,start.lon]),b=map.project([end.lat,end.lon]),arrow=el('span','','➤');
    arrow.style.cssText='display:block;width:20px;height:20px;font-size:20px;line-height:20px;color:'+c+';text-shadow:0 0 3px #101c20;transform:rotate('+Math.atan2(b.y-a.y,b.x-a.x)*180/Math.PI+'deg)';
    L.marker(map.unproject(a.add(b.subtract(a).multiplyBy(.6))),{icon:L.divIcon({html:arrow,className:'snr-direction',iconSize:[20,20],iconAnchor:[10,10]}),interactive:false}).addTo(layers);
   }
  }
  const point=own?start:end;
  if(locatedNode(point)){
   marker=L.circleMarker([point.lat,point.lon],{radius:own?5:7,color:c,fillColor:c,fillOpacity:own?1:.25,weight:2}).bindPopup(content).addTo(layers);
   if(!line)markerOnly++;
  }
  const row=el('button','packet heat-row');row.dataset.source=n.source;row.style.setProperty('--heat-color',c);
  row.append(el('strong','',own?(n.probable_count?'≈ ':'')+n.name+' → '+data.receiver.name:reportedTitle(n)),el('small','',(own?'Lokal gemessen':n.source==='trace'?'Trace · gemeldet':'Discovery · gemeldet')+' · '+db(n[field])+' · '+nf.format(n.snr_samples)+' Messungen'+(line?'':marker?' · ohne zugeordnete Strecke':' · ohne Kartenposition')));
  row.onclick=()=>{if(line){map.fitBounds(line.getBounds(),{padding:[65,65],maxZoom:12});line.openPopup();}else if(marker){map.setView(marker.getLatLng(),11);marker.openPopup();}else L.popup().setLatLng(home).setContent(content).openOn(map);};
  $('feed').append(row);
 }
 if(!rows.length)$('feed').append(el('div','empty','Keine SNR-Messungen in dieser Auswahl.'));
 $('neighbors').textContent=rows.length;
 $('samples').textContent=nf.format(rows.reduce((sum,n)=>sum+n.snr_samples,0));
 $('mapnote').textContent=lineCount+' Strecken · '+markerOnly+' Empfängermarker ohne Strecke · '+$('metric').selectedOptions[0].text;
 $('summary').textContent='Stand '+new Date(data.generated_at*1000).toLocaleTimeString('de-DE')+(data.reported_quality?.truncated?' · Fremdberichte begrenzt auf 300 Messreihen':'');
}
// Die Auswertung neu laden; alte Antworten dürfen neuere Auswahl nicht ersetzen.
async function refresh(){if(paused)return;const token=++generation;try{const r=await meshApiFetch('api/activity?period='+$('period').value,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const next=await r.json();if(paused||token!==generation)return;data=next;render();fetchFailed=false;updateStatus();}catch(e){if(token!==generation)return;fetchFailed=true;updateStatus();$('mapnote').textContent='Letzter Stand bleibt sichtbar · '+e.message;}}
$('period').onchange=()=>{paused=false;$('pause').textContent='Ⅱ Pause';refresh();};$('source').onchange=render;$('metric').onchange=render;$('minimum').onchange=render;$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'▶ Weiter':'Ⅱ Pause';if(!paused)refresh();};$('home').onclick=()=>map.setView(data?[data.receiver.lat,data.receiver.lon]:[52.0,8.0],11,{animate:true});
// Den Knopf für die kurzen Empfangsimpulse beschriften.
function label(){$('motion').textContent=motion?'Empfangsimpulse an':'Empfangsimpulse aus';}$('motion').onclick=()=>{motion=!motion;label();};label();$('info').onclick=()=>$('detail').showModal();$('close').onclick=()=>$('detail').close();
const stream=new MeshLiveEvents('api/events');stream.addEventListener('status',ev=>{receiverHealthy=JSON.parse(ev.data).healthy;updateStatus();});stream.onerror=()=>{receiverHealthy=false;updateStatus();};stream.addEventListener('resync',()=>refresh());stream.addEventListener('packet',ev=>{if(paused||!motion)return;const p=JSON.parse(ev.data),h=p.route_info?.hops||[];if(p.direction!=='rx'||h.length<2||h.at(-1).state!=='receiver')return;const n=h.at(-2).node,line=n&&links.get(n.id);if(line){line.setStyle({weight:7,opacity:1});setTimeout(()=>line.setStyle({weight:4,opacity:.8}),1000);}});
refresh();setInterval(refresh,30000);

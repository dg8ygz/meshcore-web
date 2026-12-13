// DIE SNR-KARTE: Empfangsqualität ausschließlich bei DB0BI.
// SNR ist das Verhältnis von Signal zu Rauschen; RSSI ist der Empfangspegel.
// Die Messung gehört zum zugeordneten letzten Hop vor dem eigenen Empfänger.
// Sie sagt nichts über frühere Strecken im Paketpfad oder die Gegenrichtung aus.
// Der Server berechnet Mittelwert, letzten Wert und Minimum. Hier wählt der Nutzer
// nur die Darstellung; ≈ warnt weiterhin vor einer vermuteten Senderzuordnung.

'use strict';
const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('de-DE',{maximumFractionDigits:1});
const map=L.map('map',{zoomControl:false,preferCanvas:true}).setView([52.0,8.0],10);L.control.zoom({position:'bottomleft'}).addTo(map);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',updateWhenIdle:true,keepBuffer:1}).addTo(map);
const layers=L.layerGroup().addTo(map);let data=null,links=new Map(),paused=false,motion=!matchMedia('(prefers-reduced-motion: reduce)').matches,generation=0,receiverHealthy=null,fetchFailed=false;
// Beschriftungen als Text erzeugen, damit Stationsnamen keinen Code ausführen.
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
// Abruffehler und unterbrochenen Funkdatenstrom getrennt berücksichtigen.
// Geladene Messwerte allein beweisen keine aktive Geräteverbindung.
function updateStatus(){const text=fetchFailed?'Abruf gestört':receiverHealthy===false?'Paketstream unterbrochen':receiverHealthy===true?'Empfänger verbunden':'Messwerte geladen';$('status').textContent=text;$('status').className='status'+(fetchFailed||receiverHealthy===false?' error':'');}
// Einen vorhandenen dB-Wert lesbar formatieren; fehlende Werte bleiben ein Strich.
function db(v){return Number.isFinite(v)?nf.format(v)+' dB':'—';}
// SNR in eine Farbskala umrechnen. Das ist eine Anzeigeentscheidung,
// keine allgemeine Grenze für zuverlässige Dekodierung.
function color(snr){const t=Math.max(0,Math.min(1,(snr+20)/30)),stops=[[255,109,85],[233,198,109],[104,226,195]],i=t<.5?0:1,u=t<.5?t*2:(t-.5)*2;return 'rgb('+stops[i].map((x,j)=>Math.round(x+(stops[i+1][j]-x)*u)).join(',')+')';}
// Messwerte und deren Einschränkungen im Stationsfenster zusammenstellen.
function popup(n){const p=el('div');p.append(el('b','',(n.probable_count?'≈ ':'')+n.name+' → Empfänger'),el('p','','SNR Ø '+db(n.snr_avg)+' · zuletzt '+db(n.snr_last)),el('p','','Min '+db(n.snr_min)+' / Max '+db(n.snr_max)),el('p','','RSSI Ø '+(n.rssi_avg===null?'—':nf.format(n.rssi_avg)+' dBm')),el('p','',nf.format(n.snr_samples)+' Messungen'),el('p','',Number.isFinite(n.distance_km)?'Entfernung zu Empfänger: '+nf.format(n.distance_km)+' km':'Entfernung unbekannt'),el('small','','Letzter Empfang: '+new Date(n.last_seen*1000).toLocaleString('de-DE')),el('p','',n.probable_count?'≈ Regional vermutete Senderzuordnung; Empfangsrichtung zu Empfänger.':'Signierte Knoteninfo ohne Hop; Empfangsrichtung zu Empfänger.'));if(n.position_source==='reference')p.append(el('small','','Position: '+n.reference_name));appendMeshcoreLink(p,n);return p;}
// Mindestanzahl und gewünschte SNR-Kennzahl anwenden. Nur Strecken
// vom zugeordneten Sender zum eigenen Empfänger zeichnen.
function render(){if(!data)return;layers.clearLayers();links.clear();$('feed').replaceChildren();const field='snr_'+$('metric').value;const ns=data.neighbors.filter(n=>(n.snr_samples||0)>=Number($('minimum').value)&&Number.isFinite(n[field])).sort((a,b)=>a[field]-b[field]);let located=0;const home=[data.receiver.lat,data.receiver.lon];
 const homePopup=el('div');homePopup.append(el('b','',data.receiver.name||'Empfänger'));appendMeshcoreLink(homePopup,data.receiver);
 L.circleMarker(home,{radius:7,color:'#e6fff6',fillColor:'#68e2c3',fillOpacity:1}).bindTooltip(el('span','','Empfänger')).bindPopup(homePopup).addTo(layers);
 for(const n of ns){const c=color(n[field]);let line=null;if(n.lat!==null&&n.lon!==null){located++;line=L.polyline([[n.lat,n.lon],home],{color:c,weight:4,opacity:.8}).bindPopup(popup(n)).addTo(layers);links.set(n.id,line);L.circleMarker([n.lat,n.lon],{radius:5,color:c,fillColor:c,fillOpacity:1}).bindPopup(popup(n)).addTo(layers);}
 const row=el('button','packet heat-row');row.style.setProperty('--heat-color',c);row.append(el('strong','',(n.probable_count?'≈ ':'')+n.name),el('small','',db(n[field])+' · '+nf.format(n.snr_samples)+' Messungen'+(line?'':' · ohne Position')));row.onclick=()=>{if(line){map.fitBounds(line.getBounds(),{padding:[65,65],maxZoom:12});line.openPopup();}else L.popup().setLatLng(home).setContent(popup(n)).openOn(map);};$('feed').append(row);}
 if(!ns.length)$('feed').append(el('div','empty','Keine zugeordneten SNR-Messungen in dieser Auswahl.'));
 $('neighbors').textContent=ns.length;$('samples').textContent=nf.format(ns.reduce((sum,n)=>sum+n.snr_samples,0));$('mapnote').textContent=located+' Strecken · '+$('metric').selectedOptions[0].text+' · nur Empfang bei Empfänger';$('summary').textContent='Stand '+new Date(data.generated_at*1000).toLocaleTimeString('de-DE');}
// Die Auswertung neu laden; alte Antworten dürfen neuere Auswahl nicht ersetzen.
async function refresh(){if(paused)return;const token=++generation;try{const r=await meshApiFetch('api/activity?period='+$('period').value,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const next=await r.json();if(paused||token!==generation)return;data=next;render();fetchFailed=false;updateStatus();}catch(e){if(token!==generation)return;fetchFailed=true;updateStatus();$('mapnote').textContent='Letzter Stand bleibt sichtbar · '+e.message;}}
$('period').onchange=()=>{paused=false;$('pause').textContent='Ⅱ Pause';refresh();};$('metric').onchange=render;$('minimum').onchange=render;$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'▶ Weiter':'Ⅱ Pause';if(!paused)refresh();};$('home').onclick=()=>map.setView(data?[data.receiver.lat,data.receiver.lon]:[52.0,8.0],11,{animate:true});
// Den Knopf für die kurzen Empfangsimpulse beschriften.
function label(){$('motion').textContent=motion?'Empfangsimpulse an':'Empfangsimpulse aus';}$('motion').onclick=()=>{motion=!motion;label();};label();$('info').onclick=()=>$('detail').showModal();$('close').onclick=()=>$('detail').close();
const stream=new EventSource('api/events');stream.addEventListener('status',ev=>{receiverHealthy=JSON.parse(ev.data).healthy;updateStatus();});stream.onerror=()=>{receiverHealthy=false;updateStatus();};stream.addEventListener('resync',()=>refresh());stream.addEventListener('packet',ev=>{if(paused||!motion)return;const p=JSON.parse(ev.data),h=p.route_info?.hops||[];if(p.direction!=='rx'||h.length<2||h.at(-1).state!=='receiver')return;const n=h.at(-2).node,line=n&&links.get(n.id);if(line){line.setStyle({weight:7,opacity:1});setTimeout(()=>line.setStyle({weight:4,opacity:.8}),1000);}});
refresh();setInterval(refresh,30000);

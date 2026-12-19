// DIE HEATMAP: Häufigkeit beobachteter RX-Pfadabschnitte.
// Die Berechnung erfolgt auf dem Server in activity.py. Hier werden die Ergebnisse
// nur gefiltert und gezeichnet. Dicke und Farbe bedeuten häufigere Beobachtung,
// nicht stärkeren Empfang. Beide Richtungen einer Strecke werden zusammengezählt.
// Vermutete Stationszuordnungen bleiben mit ≈ gekennzeichnet. Die Anzeige ersetzt
// keine vollständige Messung des Funknetzes. Pause betrifft nur diesen Browser.

'use strict';
const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('de-DE');
const map=L.map('map',{zoomControl:false,preferCanvas:true}).setView([52.0,8.0],10);
L.control.zoom({position:'bottomleft'}).addTo(map);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',updateWhenIdle:true,keepBuffer:1}).addTo(map);
const lines=L.layerGroup().addTo(map),stations=L.layerGroup().addTo(map);
const canvas=$('effects'),ctx=canvas.getContext('2d');let width=0,height=0,ratio=1;
let data=null,visibleEdges=new Map(),paused=false,motion=!matchMedia('(prefers-reduced-motion: reduce)').matches,effects=[],generation=0;
// Beschriftungen als sicheren Text erzeugen, nicht als fremden HTML-Code.
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
// Für A–B und B–A denselben Streckenschlüssel bilden.
function key(a,b){return [a,b].sort().join('|');}
// Häufigkeit logarithmisch in Dicke und Farbe umrechnen. Dadurch bleiben
// auch weniger häufige Strecken neben sehr häufigen sichtbar.
function style(count){const t=data.max_count>1?Math.log(Math.max(1,count))/Math.log(data.max_count):0;const stops=[[98,217,221],[233,198,109],[255,109,85]],i=t<.5?0:1,u=t<.5?t*2:(t-.5)*2;return {rgb:stops[i].map((x,j)=>Math.round(x+(stops[i+1][j]-x)*u)).join(','),width:1.5+6*t};}
// Die Animationsfläche an die aktuelle Kartengröße anpassen.
function resize(){const r=$('map').getBoundingClientRect();width=r.width;height=r.height;ratio=Math.min(devicePixelRatio||1,2);canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);canvas.style.width=width+'px';canvas.style.height=height+'px';map.invalidateSize();}
new ResizeObserver(resize).observe($('map'));
// Nach Mindesthäufigkeit und optional direktem Empfänger-Bezug filtern.
// Die vorhandenen Serverwerte werden nur dargestellt, nicht neu gemessen.
function render(){if(!data)return;lines.clearLayers();stations.clearLayers();visibleEdges.clear();const minimum=Number($('minimum').value);$('minlabel').textContent=minimum;const local=$('localonly').checked;const points=new Map([[data.receiver.id,data.receiver]]);$('feed').replaceChildren();
 const edges=data.edges.filter(e=>e.count>=minimum&&(!local||e.from.id===data.receiver.id||e.to.id===data.receiver.id));
 for(const [i,e]of edges.entries()){const st=style(e.count);visibleEdges.set(key(e.from.id,e.to.id),e);points.set(e.from.id,e.from);points.set(e.to.id,e.to);const popup=el('div');popup.append(el('b','',(e.probable?'≈ ':'')+e.from.name+' ↔ '+e.to.name),el('p','',nf.format(e.count)+' RX-Beobachtungen'),el('p','',e.probable?'≈ Strecke mit regional vermuteter Hop-Zuordnung':'Signierte Knoteninfo ohne Hop'),el('small','','Zuletzt: '+new Date(e.last_seen*1000).toLocaleString('de-DE')));const line=L.polyline([[e.from.lat,e.from.lon],[e.to.lat,e.to.lon]],{color:'rgb('+st.rgb+')',weight:st.width,opacity:.65}).bindPopup(popup).addTo(lines);
 if(i<30){const row=el('button','packet heat-row');row.style.setProperty('--heat-color','rgb('+st.rgb+')');row.append(el('strong','',(e.probable?'≈ ':'')+e.from.name+' ↔ '+e.to.name),el('small','',nf.format(e.count)+' RX-Beobachtungen'));row.onclick=()=>{map.fitBounds(line.getBounds(),{padding:[65,65],maxZoom:12});line.openPopup();};$('feed').append(row);}}
 for(const n of points.values()){if(n.lat===null||n.lon===null)continue;const home=n.id===data.receiver.id;const label=el('span','',n.name),popup=el('div');popup.append(el('b','',n.name));appendMeshcoreLink(popup,n);L.circleMarker([n.lat,n.lon],{radius:home?7:4,color:home?'#e6fff6':'#b8ceda',weight:1.5,fillColor:home?'#68e2c3':'#203d49',fillOpacity:1}).bindTooltip(label).bindPopup(popup).addTo(stations);}
 if(!edges.length)$('feed').append(el('div','empty','Keine zuordenbaren Strecken für diese Auswahl.'));
 $('mapnote').textContent=edges.length+' Strecken sichtbar'+(data.edge_count>300?' · auf die 300 häufigsten begrenzt':'')+' · RX-Pfade rekonstruiert';$('rxcount').textContent=nf.format(data.rx_packets);$('edgecount').textContent=nf.format(data.edge_count);$('mappedcount').textContent=nf.format(data.mapped_packets);$('maxcount').textContent=nf.format(data.max_count);$('legendmax').textContent=nf.format(data.max_count)+' · häufig';$('summary').textContent='Stand '+new Date(data.generated_at*1000).toLocaleTimeString('de-DE');}
// Aktuelle Auswertung laden; bei Fehlern den letzten Stand sichtbar lassen
// und ausdrücklich als nicht frisch aktualisiert kennzeichnen.
async function refresh(){if(paused)return;const token=++generation,period=$('period').value;try{const r=await meshApiFetch('api/activity?period='+period,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);const next=await r.json();if(token!==generation||paused)return;data=next;$('minimum').max=Math.max(1,next.max_count);if(Number($('minimum').value)>next.max_count)$('minimum').value=1;render();$('status').className='status';$('status').textContent='Auswertung aktuell';}catch(e){if(token!==generation)return;$('status').className='status error';$('status').textContent='Abruf gestört';$('mapnote').textContent='Letzter Stand bleibt sichtbar · '+e.message;}}
$('period').onchange=()=>{effects=[];if(paused){paused=false;$('pause').textContent='Ⅱ Pause';}refresh();};$('localonly').onchange=render;$('minimum').oninput=render;
$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'▶ Weiter':'Ⅱ Pause';effects=[];if(!paused)refresh();};
$('home').onclick=()=>map.setView(data?[data.receiver.lat,data.receiver.lon]:[52.0,8.0],11,{animate:true});
// Den Zustand der Animation am Knopf anzeigen.
function motionLabel(){$('motion').textContent=motion?'Animation an':'Animation aus';}$('motion').onclick=()=>{motion=!motion;effects=[];motionLabel();};motionLabel();
$('info').onclick=()=>$('detail').showModal();$('close').onclick=()=>$('detail').close();
const stream=new MeshLiveEvents('api/events');stream.addEventListener('packet',ev=>{const p=JSON.parse(ev.data);if(paused||!motion||p.direction!=='rx'||document.hidden)return;for(const s of p.route_info?.segments||[]){const e=visibleEdges.get(key(s.from_id,s.to_id));if(e)effects.push({e,t:performance.now()});}effects=effects.slice(-60);});
// Neue RX-Treffer auf bereits sichtbaren Strecken kurz hervorheben.
// Der Blitz ist ein visueller Effekt, keine Richtungsmessung.
function draw(now){ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,width,height);effects=effects.filter(e=>now-e.t<2200);if(motion&&!paused&&!document.hidden)for(const effect of effects){const e=effect.e,st=style(e.count),age=(now-effect.t)/1000,fade=1-age/2.2;const a=map.latLngToContainerPoint([e.from.lat,e.from.lon]),b=map.latLngToContainerPoint([e.to.lat,e.to.lon]);const dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy);if(len<2)continue;for(const [weight,opacity]of [[st.width+7,.15],[st.width,.95]]){ctx.beginPath();ctx.moveTo(a.x,a.y);const steps=Math.min(100,Math.max(3,Math.ceil(len/12)));for(let i=1;i<=steps;i++){const t=i/steps,jitter=Math.sin(i*17.3+e.count)*5*Math.sin(Math.PI*t);ctx.lineTo(a.x+dx*t-dy/len*jitter,a.y+dy*t+dx/len*jitter);}ctx.lineWidth=weight;ctx.strokeStyle=`rgba(${st.rgb},${fade*opacity})`;ctx.stroke();}}requestAnimationFrame(draw);}
requestAnimationFrame(draw);refresh();setInterval(refresh,30000);

'use strict';
(()=>{
 const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('de-DE',{maximumFractionDigits:1}),fmt=v=>Number.isFinite(v)?nf.format(v):'—';
 const stamp=t=>t?new Date(t*1000).toLocaleString('de-DE'):'noch keine Daten';
 const svgNS='http://www.w3.org/2000/svg';let data=null,busy=false;
 const configs={air:{title:'Funkzeitauslastung',unit:'%',lines:[['rx_percent','RX','#68e2c3'],['tx_percent','TX','#f4bd6a']]},noise:{title:'Rauschpegel',unit:'dBm',lines:[['noise','Noise Floor','#8cbcff']]},packets:{title:'Paketaufkommen',unit:'Pakete',lines:[['rx','RX','#68e2c3'],['tx','TX','#f4bd6a']]}};
 configs['type-history']={title:'Pakettypen im Zeitverlauf',unit:'Pakete',lines:[]};
 const typeColors={0:'#68e2c3',1:'#b3bcc5',2:'#f4bd6a',3:'#ff7777',4:'#c496ff',5:'#8cbcff',6:'#a5d861',7:'#f19c70',8:'#f795ca',9:'#89c5ae',10:'#dae9f2',11:'#c9ae8b',15:'#64dfea'};
 const visible={};
 function node(tag,attrs={},text){const n=document.createElementNS(svgNS,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;return n;}
 function legend(id,c){$(id+'-legend').replaceChildren();for(const [key,label,color]of c.lines){if(!(key in visible))visible[key]=true;const l=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.checked=visible[key];input.setAttribute('aria-label',`${c.title}: ${label} anzeigen`);input.addEventListener('change',()=>{visible[key]=input.checked;if(data)chart(id,c);});const swatch=document.createElement('span');swatch.textContent=(key.startsWith('tx')?'┅ ':'━ ')+label;swatch.style.color=color;l.append(input,swatch);$(id+'-legend').append(l);}}
 for(const [id,c]of Object.entries(configs))legend(id,c);
 function chart(id,c){
  const host=$(id+'-chart');host.replaceChildren();const d=id==='type-history'?data.type_history:data;const values=d.series,lines=c.lines.filter(l=>visible[l[0]]),width=Math.max(300,Math.min(id==='type-history'?1250:800,host.clientWidth)),height=id==='type-history'?300:230,L=58,R=15,T=12,B=32;
  const since=id==='type-history'?d.history_since:data.packet_history_since;
  const valid=(p,key)=>(id==='packets'||id==='type-history')&&(since===null||p.time+d.bucket_seconds<=since)?null:p[key];
  const nums=values.flatMap(p=>lines.map(l=>valid(p,l[0]))).filter(Number.isFinite);
  let lo=id==='noise'?(nums.length?Math.floor(Math.min(...nums)/5)*5-2:-120):0,hi=id==='noise'?(nums.length?Math.ceil(Math.max(...nums)/5)*5+2:-90):Math.max(id==='air'?5:1,...nums)*1.12;
  const x=i=>L+(i+.5)*(width-L-R)/values.length,y=v=>height-B-(v-lo)/(hi-lo)*(height-T-B);
  const svg=node('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':c.title+'; Details über den Zeitregler darunter'});
  for(let i=0;i<5;i++){const value=lo+(hi-lo)*i/4,yy=y(value);svg.append(node('line',{x1:L,x2:width-R,y1:yy,y2:yy,class:'grid-line'}),node('text',{x:L-8,y:yy+4,'text-anchor':'end'},fmt(value)));}
  const ticks=d.period==='week'?(width>650?7:2):4;
  for(let i=0;i<=ticks;i++){const t=d.start+(d.end-d.start)*i/ticks;svg.append(node('text',{x:L+(width-L-R)*i/ticks,y:height-6,'text-anchor':i===0?'start':i===ticks?'end':'middle'},new Date(t*1000).toLocaleString('de-DE',d.period==='week'?{weekday:'short',day:'2-digit',month:'2-digit'}:{hour:'2-digit',minute:'2-digit'})));}
  for(const [key,,color]of lines){let path='',previous=false;values.forEach((p,i)=>{const v=valid(p,key);if(!Number.isFinite(v)){previous=false;return;}path+=(previous?'L':'M')+x(i).toFixed(2)+' '+y(v).toFixed(2)+' ';previous=true;svg.append(node('circle',{cx:x(i),cy:y(v),r:1.6,fill:color}));});svg.append(node('path',{d:path,fill:'none',stroke:color,'stroke-width':2,'stroke-dasharray':key.startsWith('tx')?'6 3':'none'}));}
  if(!nums.length)svg.append(node('text',{x:width/2,y:height/2,'text-anchor':'middle'},!c.lines.length?'Noch keine Pakete im Zeitraum':lines.length?'Noch keine Messwerte im Zeitraum':'Kurven ausgeblendet'));
  const cursor=node('line',{x1:L,x2:L,y1:T,y2:height-B,stroke:'#d6e5ed','stroke-opacity':.4});svg.append(cursor);
  const readout=document.createElement('div');readout.className='chart-readout';const slider=document.createElement('input');slider.type='range';slider.min=0;slider.max=values.length-1;slider.value=values.length-1;slider.setAttribute('aria-label',c.title+': Zeitpunkt auswählen');
  function select(index){const i=Math.min(values.length-1,Math.max(0,index)),p=values[i];slider.value=i;cursor.setAttribute('x1',x(i));cursor.setAttribute('x2',x(i));let text=stamp(p.time)+'–'+new Date(Math.min(d.end,p.time+d.bucket_seconds)*1000).toLocaleTimeString('de-DE')+' · '+lines.map(([key,label])=>label+': '+fmt(valid(p,key))+' '+c.unit).join(' · ');if(id==='noise'&&Number.isFinite(p.noise))text+=' · Min/Max: '+fmt(p.noise_min)+' / '+fmt(p.noise_max)+' dBm';if(id==='air')text+=' · '+fmt(p.measured_seconds)+' s erfasst';readout.textContent=text;slider.setAttribute('aria-valuetext',text);}
  slider.addEventListener('input',()=>select(Number(slider.value)));svg.addEventListener('pointermove',ev=>{const box=svg.getBoundingClientRect();select(Math.floor(((ev.clientX-box.left)/box.width*width-L)/(width-L-R)*values.length));});host.append(svg,slider,readout);select(values.length-1);
 }
 function render(){
  const s=data.status,r=s.radio||{},fresh=s.healthy&&!r.stale;
  $('receiver').textContent='Eigener Empfänger · '+data.receiver;
  $('status').textContent=s.healthy?'Live verbunden':'Stream unterbrochen';$('status').className='status '+(s.healthy?'connected':'waiting');
  $('rx').textContent=fmt(data.counts.rx);$('tx').textContent=fmt(data.counts.tx);
  $('rx-air').textContent=fresh&&Number.isFinite(r.rx_percent)?fmt(r.rx_percent)+' %':'—';$('tx-air').textContent=fresh&&Number.isFinite(r.tx_percent)?fmt(r.tx_percent)+' %':'—';
  $('noise-now').textContent=fresh&&r.noise_floor<0?fmt(r.noise_floor)+' dBm':'—';$('radio-age').textContent=r.updated?'Messung '+new Date(r.updated*1000).toLocaleTimeString('de-DE')+(fresh?'':' · veraltet'):'Warte auf Messwert';
  $('coverage').textContent='Paketzähler beziehen sich auf archivierte Funkereignisse. '+(!data.packet_history_since?'Noch keine Pakete archiviert.':data.packet_history_since>data.start?'Archiv deckt den Zeitraum nur teilweise ab; ältestes Paket: '+stamp(data.packet_history_since)+'.':'');
  $('radio-history').textContent='Messhistorie ab '+stamp(data.radio_history_since)+'. Lücken: keine Messung.';
  $('bucket-label').textContent='Archivierte Ereignisse je '+fmt(data.bucket_seconds/60)+' Minuten. Zeitangaben in der lokalen Browserzeit.';
  configs['type-history'].lines=data.type_history.types.map(t=>['type_'+t.kind,t.label,typeColors[t.kind]]);legend('type-history',configs['type-history']);
  $('type-history-note').textContent=(data.type_history.history_since===null?'Noch keine Pakethistorie.':data.type_history.history_since>data.type_history.start?'Historie noch unvollständig: aufgezeichnet ab '+stamp(data.type_history.history_since)+'. ':'')+'Stundensummen bleiben unabhängig vom Rohpaketarchiv erhalten. Die erste erfasste und die laufende Stunde können unvollständig sein; Empfangslücken können die Zahlen verringern.';
  for(const [id,c]of Object.entries(configs))chart(id,c);
  $('types-total').textContent=fmt(data.total)+' Ereignisse · RX + TX im Zeitraum';$('types').replaceChildren();const max=Math.max(1,...data.types.map(t=>t.total));
  for(const t of data.types){const row=document.createElement('div');row.className='type-row';const label=document.createElement('span');label.textContent=t.label;const track=document.createElement('div');track.className='type-track';track.setAttribute('role','img');track.setAttribute('aria-label',`${t.label}: RX ${t.rx}, TX ${t.tx}`);track.title=`RX ${fmt(t.rx)} · TX ${fmt(t.tx)}`;for(const key of ['rx','tx']){const part=document.createElement('span');part.className=key;part.style.width=(100*t[key]/max)+'%';track.append(part);}const total=document.createElement('span');total.textContent=fmt(t.total);row.append(label,track,total);$('types').append(row);}
  if(!data.types.length)$('types').textContent='Keine archivierten Pakete im Zeitraum.';
  const regions=data.regions||{},items=regions.items||[],peak=Math.max(1,...items.map(t=>t.total));
  $('regions-total').textContent=fmt(regions.total||0)+' Ereignisse · RX + TX im Zeitraum · nach Häufigkeit sortiert';
  $('regions').replaceChildren();
  for(const t of items){
   const row=document.createElement('div');row.className='type-row';
   const label=document.createElement('span');label.textContent=t.label;
   const track=document.createElement('div');track.className='type-track';track.setAttribute('role','img');
   track.setAttribute('aria-label',`${t.label}: RX ${t.rx}, TX ${t.tx}`);track.title=`RX ${fmt(t.rx)} · TX ${fmt(t.tx)}`;
   for(const key of ['rx','tx']){const part=document.createElement('span');part.className=key;part.style.width=(100*t[key]/peak)+'%';track.append(part);}
   const total=document.createElement('span');total.textContent=fmt(t.total);row.append(label,track,total);$('regions').append(row);
  }
  if(!items.length)$('regions').textContent='Noch keine Regionsdaten im Zeitraum.';
  $('regions-history').textContent=(!regions.backfill_complete?'Archiv wird noch ausgewertet. ':'')+(regions.history_since?'Erfasste Historie ab '+stamp(regions.history_since)+'. ':'')+'Regionszähler bleiben sieben Tage erhalten, unabhängig vom Rohpaketarchiv.';
  $('stream-dropped').textContent=fmt(s.heartbeat?.dropped)+(s.healthy?'':' · letzter Stand');$('sequence-gaps').textContent=fmt(s.sequence_gaps);$('invalid').textContent=fmt(s.invalid_frames);
  $('updated').textContent='Stand: '+stamp(data.generated_at)+' · Aktualisierung alle 30 Sekunden.';
 }
 async function load(){if(busy)return;busy=true;const period=$('period').value;$('refresh').disabled=true;try{const response=await meshApiFetch('api/stats?period='+period,{cache:'no-store'});if(!response.ok)throw Error('HTTP '+response.status);const next=await response.json();if(period===$('period').value){data=next;render();$('error').hidden=true;}}catch(e){$('error').textContent='Statistik konnte nicht aktualisiert werden: '+e.message+'. Vorheriger Stand bleibt sichtbar.';$('error').hidden=false;$('status').textContent='Abruf fehlgeschlagen';$('status').className='status waiting';}finally{busy=false;$('refresh').disabled=false;if(period!==$('period').value)load();}}
 let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(data)for(const [id,c]of Object.entries(configs))chart(id,c);},100);});
 $('period').addEventListener('change',load);$('refresh').addEventListener('click',load);setInterval(()=>{if(!document.hidden)load();},30000);load();
})();

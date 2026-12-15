'use strict';
(()=>{
 const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('de-DE',{maximumFractionDigits:1}),fmt=v=>Number.isFinite(v)?nf.format(v):'—';
 const stamp=t=>t?new Date(t*1000).toLocaleString('de-DE'):'noch keine Daten';
 const svgNS='http://www.w3.org/2000/svg';let data=null,busy=false;
 const configs={air:{title:'Funkzeitauslastung',unit:'%',lines:[['rx_percent','RX','#68e2c3'],['tx_percent','TX','#f4bd6a']]},noise:{title:'Rauschpegel',unit:'dBm',lines:[['noise','Noise Floor','#8cbcff']]},packets:{title:'Paketaufkommen',unit:'Pakete',lines:[['rx','RX','#68e2c3'],['tx','TX','#f4bd6a']]}};
 const visible={};
 function node(tag,attrs={},text){const n=document.createElementNS(svgNS,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;return n;}
 for(const [id,c]of Object.entries(configs))for(const [key,label,color]of c.lines){visible[key]=true;const l=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.checked=true;input.setAttribute('aria-label',`${c.title}: ${label} anzeigen`);input.addEventListener('change',()=>{visible[key]=input.checked;if(data)chart(id,c);});const swatch=document.createElement('span');swatch.textContent=(key.startsWith('tx')?'┅ ':'━ ')+label;swatch.style.color=color;l.append(input,swatch);$(id+'-legend').append(l);}
 function chart(id,c){
  const host=$(id+'-chart');host.replaceChildren();const values=data.series,lines=c.lines.filter(l=>visible[l[0]]),width=Math.max(300,Math.min(800,host.clientWidth)),height=230,L=58,R=15,T=12,B=32;
  const valid=(p,key)=>id==='packets'&&(!data.packet_history_since||p.time+data.bucket_seconds<data.packet_history_since)?null:p[key];
  const nums=values.flatMap(p=>lines.map(l=>valid(p,l[0]))).filter(Number.isFinite);
  let lo=id==='noise'?(nums.length?Math.floor(Math.min(...nums)/5)*5-2:-120):0,hi=id==='noise'?(nums.length?Math.ceil(Math.max(...nums)/5)*5+2:-90):Math.max(id==='air'?5:1,...nums)*1.12;
  const x=i=>L+(i+.5)*(width-L-R)/values.length,y=v=>height-B-(v-lo)/(hi-lo)*(height-T-B);
  const svg=node('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':c.title+'; Details über den Zeitregler darunter'});
  for(let i=0;i<5;i++){const value=lo+(hi-lo)*i/4,yy=y(value);svg.append(node('line',{x1:L,x2:width-R,y1:yy,y2:yy,class:'grid-line'}),node('text',{x:L-8,y:yy+4,'text-anchor':'end'},fmt(value)));}
  for(let i=0;i<=4;i++){const t=data.start+(data.end-data.start)*i/4;svg.append(node('text',{x:L+(width-L-R)*i/4,y:height-6,'text-anchor':i===0?'start':i===4?'end':'middle'},new Date(t*1000).toLocaleString('de-DE',data.period==='week'?{day:'2-digit',month:'2-digit',hour:'2-digit'}:{hour:'2-digit',minute:'2-digit'})));}
  for(const [key,,color]of lines){let path='',previous=false;values.forEach((p,i)=>{const v=valid(p,key);if(!Number.isFinite(v)){previous=false;return;}path+=(previous?'L':'M')+x(i).toFixed(2)+' '+y(v).toFixed(2)+' ';previous=true;svg.append(node('circle',{cx:x(i),cy:y(v),r:1.6,fill:color}));});svg.append(node('path',{d:path,fill:'none',stroke:color,'stroke-width':2,'stroke-dasharray':key.startsWith('tx')?'6 3':'none'}));}
  if(!nums.length)svg.append(node('text',{x:width/2,y:height/2,'text-anchor':'middle'},lines.length?'Noch keine Messwerte im Zeitraum':'Kurven ausgeblendet'));
  const cursor=node('line',{x1:L,x2:L,y1:T,y2:height-B,stroke:'#d6e5ed','stroke-opacity':.4});svg.append(cursor);
  const readout=document.createElement('div');readout.className='chart-readout';const slider=document.createElement('input');slider.type='range';slider.min=0;slider.max=values.length-1;slider.value=values.length-1;slider.setAttribute('aria-label',c.title+': Zeitpunkt auswählen');
  function select(index){const i=Math.min(values.length-1,Math.max(0,index)),p=values[i];slider.value=i;cursor.setAttribute('x1',x(i));cursor.setAttribute('x2',x(i));let text=stamp(p.time)+'–'+new Date(Math.min(data.end,p.time+data.bucket_seconds)*1000).toLocaleTimeString('de-DE')+' · '+lines.map(([key,label])=>label+': '+fmt(valid(p,key))+' '+c.unit).join(' · ');if(id==='noise'&&Number.isFinite(p.noise))text+=' · Min/Max: '+fmt(p.noise_min)+' / '+fmt(p.noise_max)+' dBm';if(id==='air')text+=' · '+fmt(p.measured_seconds)+' s erfasst';readout.textContent=text;slider.setAttribute('aria-valuetext',text);}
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
  for(const [id,c]of Object.entries(configs))chart(id,c);
  $('types-total').textContent=fmt(data.total)+' Ereignisse · RX + TX im Zeitraum';$('types').replaceChildren();const max=Math.max(1,...data.types.map(t=>t.total));
  for(const t of data.types){const row=document.createElement('div');row.className='type-row';const label=document.createElement('span');label.textContent=t.label;const track=document.createElement('div');track.className='type-track';track.setAttribute('role','img');track.setAttribute('aria-label',`${t.label}: RX ${t.rx}, TX ${t.tx}`);track.title=`RX ${fmt(t.rx)} · TX ${fmt(t.tx)}`;for(const key of ['rx','tx']){const part=document.createElement('span');part.className=key;part.style.width=(100*t[key]/max)+'%';track.append(part);}const total=document.createElement('span');total.textContent=fmt(t.total);row.append(label,track,total);$('types').append(row);}
  if(!data.types.length)$('types').textContent='Keine archivierten Pakete im Zeitraum.';
  $('stream-dropped').textContent=fmt(s.heartbeat?.dropped)+(s.healthy?'':' · letzter Stand');$('sequence-gaps').textContent=fmt(s.sequence_gaps);$('invalid').textContent=fmt(s.invalid_frames);
  $('updated').textContent='Stand: '+stamp(data.generated_at)+' · Aktualisierung alle 30 Sekunden.';
 }
 async function load(){if(busy)return;busy=true;const period=$('period').value;$('refresh').disabled=true;try{const response=await meshApiFetch('api/stats?period='+period,{cache:'no-store'});if(!response.ok)throw Error('HTTP '+response.status);const next=await response.json();if(period===$('period').value){data=next;render();$('error').hidden=true;}}catch(e){$('error').textContent='Statistik konnte nicht aktualisiert werden: '+e.message+'. Vorheriger Stand bleibt sichtbar.';$('error').hidden=false;$('status').textContent='Abruf fehlgeschlagen';$('status').className='status waiting';}finally{busy=false;$('refresh').disabled=false;if(period!==$('period').value)load();}}
 let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(data)for(const [id,c]of Object.entries(configs))chart(id,c);},100);});
 $('period').addEventListener('change',load);$('refresh').addEventListener('click',load);setInterval(()=>{if(!document.hidden)load();},30000);load();
})();

'use strict';
const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('de-DE');
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
const date=t=>new Date(t*1000).toLocaleString('de-DE');
let rows=[],snapshot=null,before=null,generation=0,paused=false,paged=false,pending=false,timer=null,loading=false;
async function api(path){const r=await meshApiFetch('api/'+path,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json();}
function status(healthy){$('status').className='status '+(healthy?'':'waiting');$('status').textContent=healthy?(window.meshLiveMode==='polling'?'Aktuell · 5-s-Abruf':'Live verbunden'):'Stream unterbrochen';}
function render(){const feed=$('messages');feed.replaceChildren();if(!rows.length)feed.append(el('div','empty',$('showencrypted').checked?'Keine Gruppennachrichten für diese Auswahl.':'Keine lesbaren Gruppennachrichten für diese Auswahl. Verschlüsselte Nachrichten sind ausgeblendet.'));
 for(const m of rows){const card=el('article','group-card'),top=el('div','group-top');top.append(el('strong','',m.channel||'Kanal-Hash '+(m.channel_hash||'unbekannt')),el('time','',date(m.last_seen)));card.append(top);
 if(m.sender)card.append(el('h2','group-sender',m.sender));
 card.append(el('p','group-text'+(m.status==='decoded'?'':' group-encrypted'),m.status==='decoded'?m.text:m.status==='invalid'?'Gruppenpaket nicht lesbar.':'Verschlüsselt – kein passender öffentlicher Kanal bekannt.'));
 const bottom=el('div','group-bottom'),facts=el('span','',nf.format(m.rx)+'× RX · '+nf.format(m.tx)+'× TX · '+m.hops+' Hops'+(m.direction==='rx'?' · zuletzt '+(m.rssi??'—')+' dBm / '+(m.snr??'—')+' dB':' · zuletzt TX'));
 const button=el('button','textbutton','Paket #'+m.last_id+' ansehen');button.onclick=()=>showDetail(m);bottom.append(facts,button);card.append(bottom);feed.append(card);}
 $('more').hidden=!before;}
function updateGroups(names,counts,total){
 const select=$('group'),selected=select.value;
 const sorted=[...names].sort((a,b)=>(counts[b]||0)-(counts[a]||0)||a.localeCompare(b,'de'));
 const options=[['','Alle Gruppen ('+nf.format(total)+')'],...sorted.map(name=>[name,name+' ('+nf.format(counts[name]||0)+')'])];
 if(JSON.stringify([...select.options].map(o=>[o.value,o.text]))===JSON.stringify(options))return;
 select.replaceChildren();
 for(const [value,text] of options)select.add(new Option(text,value));
 select.value=selected;
}
async function load(more=false){if(more&&(!before||loading))return;const token=++generation;loading=true;$('more').disabled=true;
 const q=new URLSearchParams({period:$('period').value,direction:$('direction').value,channel:$('group').value,limit:'50',show_encrypted:$('showencrypted').checked?'1':'0'});if(more){q.set('before',before);q.set('snapshot',snapshot);}
 try{const data=await api('groups?'+q);if(token!==generation)return;rows=more?[...rows,...data.messages]:data.messages;before=data.next_before;snapshot=data.snapshot;paged=more;pending=false;$('refresh').textContent='Aktualisieren';$('summary').textContent=nf.format(data.total_messages)+' Nachrichten · '+nf.format(data.total_copies)+' Paketkopien';$('channels').textContent=data.public_channels.length>5?data.public_channels.length+' öffentliche Kanäle eingerichtet':'Lesbare öffentliche Kanäle: '+data.public_channels.join(', ');$('channels').title=data.public_channels.join(', ');updateGroups(data.public_channels,data.group_counts||{},data.all_groups_total||0);$('error').hidden=true;status(data.healthy);render();}
 catch(e){if(token===generation){$('error').textContent='Abruf fehlgeschlagen: '+e.message+' · Erneut aktualisieren.';$('error').hidden=false;}}
 finally{if(token===generation){loading=false;$('more').disabled=false;}}}
async function showDetail(m){$('detailtitle').textContent='Paket #'+m.last_id;$('detailbody').replaceChildren();$('detail').showModal();
 try{const p=await api('packet/'+m.last_id);if(!$('detail').open||$('detailtitle').textContent!=='Paket #'+m.last_id)return;const dl=el('dl');
 for(const [k,v]of [['Erster Empfang / Versand',date(m.first_seen)],['Letzter Empfang / Versand',date(m.last_seen)],['Kopien im Filter',m.rx+'× RX / '+m.tx+'× TX'],['Kanal',m.channel||'Unbekannt'],['Kanal-Hash',m.channel_hash||'—'],['Senderzeit (ungeprüft)',m.sent_at?date(m.sent_at):'Nicht lesbar'],['Gerätezeit',p.device_time_status==='fallback'||p.device_time_status==='unset'?'Nicht synchronisiert':date(p.device_ts)],['Paketkennung',p.packet_hash]])dl.append(el('dt','',k),el('dd','',v));
 const hops=p.display_route?.hops||p.route_info?.hops||[];const path=hops.map(h=>h.node?(h.state==='signed'||h.state==='receiver'?'':'≈ ')+h.node.name:h.hash+' (?)').join(' → ');
 $('detailbody').append(dl,el('h3','','Pfad der letzten Kopie'),el('p','',path||'Direktroute · Weg nicht beobachtbar'),el('p','',p.route_info?.note||''),el('h3','','Rohpaket'),el('pre','',p.raw));}
 catch(e){$('detailbody').append(el('p','','Details nicht verfügbar: '+e.message));}}
$('close').onclick=()=>$('detail').close();$('detail').addEventListener('click',e=>{if(e.target===$('detail'))$('detail').close();});
$('showencrypted').checked=false;$('showencrypted').onchange=()=>load();
$('group').onchange=()=>load();$('period').onchange=()=>load();$('direction').onchange=()=>load();$('more').onclick=()=>load(true);$('refresh').onclick=()=>load();
$('pause').onclick=()=>{paused=!paused;$('pause').textContent=paused?'▶ Weiter':'Ⅱ Pause';if(!paused)load();};
function schedule(){pending=true;if(paused||paged){$('refresh').textContent='Neue Pakete · aktualisieren';return;}if(!timer)timer=setTimeout(()=>{timer=null;if(!paused&&!paged&&!loading)load();},10000);}
const events=new MeshLiveEvents('api/events');events.addEventListener('packet',e=>{if(JSON.parse(e.data).kind===5)schedule();});events.addEventListener('status',e=>status(JSON.parse(e.data).healthy));events.addEventListener('resync',schedule);events.onerror=()=>status(false);
setInterval(()=>{if(!paused&&!paged&&!loading)load();},30000);load();

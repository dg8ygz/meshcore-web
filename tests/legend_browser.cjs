// Isolated UI fixtures: no collector, production database or saved hop choices.
const assert=require('node:assert/strict');
const http=require('node:http');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'../static');
const home={id:'AA'.repeat(32),name:'Empfänger',lat:52.0,lon:8.0,source:'local'};
const seen={id:'11'.repeat(32),name:'Beobachtete Station',lat:52.04,lon:8.43};
const assumed={id:'22'.repeat(32),name:'Vermuteter Hop',lat:52.025,lon:8.5};
const alternative={id:'2233'.repeat(16),name:'Alternativer Hop',lat:52.03,lon:8.52};
const route={hops:[{state:'signed',hash:'11',node:seen},{state:'assumed',hash:'22',node:assumed,editable:true,nearby_candidates:[assumed,alternative]},{state:'receiver',hash:'AA',node:home}],segments:[
 {hop_index:0,from_id:seen.id,to_id:assumed.id,from:[seen.lat,seen.lon],to:[assumed.lat,assumed.lon],assumed:true,probable:true},
 {hop_index:1,from_id:assumed.id,to_id:home.id,from:[assumed.lat,assumed.lon],to:[home.lat,home.lon],assumed:true,probable:true}
]};
function packet(){return {id:1,label:'Testpaket',received_at:Date.now()/1000,direction:'rx',rssi:-80,snr:5,path:['11','22'],route:'flood',route_info:route,display_route:route};}
function status(){const now=Date.now()/1000;return {server_time:now,healthy:true,connected:true,last_heartbeat:now,last_packet:now};}
const server=http.createServer((req,res)=>{
 const pathname=new URL(req.url,'http://localhost').pathname;
 const json=value=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(value));};
 if(pathname==='/meshcore/api/state')return json({status:status(),receiver:home,nodes:[home,seen],neighbors:[],counts_hour:{rx:1,tx:0},stored:1});
 if(pathname==='/meshcore/api/packets')return json({packets:[packet()]});
 if(pathname==='/meshcore/api/live'){
  const cursor=new URL(req.url,'http://localhost').searchParams.get('cursor');
  return json({cursor:'0123456789abcdef:'+(cursor?'1':'0'),resync:!cursor,
   events:cursor==='0123456789abcdef:0'?[{id:'0123456789abcdef:1',event:'packet',data:{...packet(),id:2}}]:[],status:status()});
 }
 if(pathname==='/meshcore/api/events'){
  if(process.env.TEST_BLOCK_SSE){res.writeHead(403);res.end();return;}
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.write(': connected\n\n');
  const timer=setInterval(()=>res.write('event: status\ndata: '+JSON.stringify(status())+'\n\n'),5000);
  res.on('close',()=>clearInterval(timer));return;
 }
 const relative=pathname==='/meshcore/'?'index.html':pathname.replace(/^\/meshcore\/static\//,'');
 const file=path.resolve(root,relative);
 if(!file.startsWith(root+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()){res.writeHead(404);res.end();return;}
 res.writeHead(200,{'Content-Type':{'.html':'text/html','.js':'application/javascript','.css':'text/css'}[path.extname(file)]||'application/octet-stream'});
 fs.createReadStream(file).pipe(res);
});
const overlaps=(a,b)=>a.x<b.x+b.width&&a.x+a.width>b.x&&a.y<b.y+b.height&&a.y+a.height>b.y;
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 const results=[];
 try{
  for(const viewport of [{width:1440,height:960},{width:390,height:844}]){
   const page=await browser.newPage({viewport});const errors=[];page.on('pageerror',e=>errors.push(String(e)));
   await page.goto(`http://127.0.0.1:${server.address().port}/meshcore/`,{waitUntil:'domcontentloaded'});
   await page.waitForFunction(()=>packets.length===1&&marks.size===3);
   assert.equal(await page.locator('#maphint').count(),0);
   assert.equal(await page.locator('#maplegend').getAttribute('open'),null,'Legend starts collapsed on every viewport');
   await page.locator('#maplegend summary').click();
   assert(await page.locator('#legend-live').isVisible());
   assert.equal(await page.locator('#legend-live svg path').count(),2,'RX/TX use lightning symbols');
   const text=await page.locator('#legend-live').innerText();
   for(const expected of ['RX · Empfang','TX · Aussendung','Beobachtete Station','Anzeige-Vermutung'])assert(text.includes(expected));
   const legend=await page.locator('#maplegend').boundingBox(),zoom=await page.locator('.leaflet-control-zoom').boundingBox();
   assert(!overlaps(legend,zoom),'Legend must leave zoom buttons accessible');
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   const initial=await page.evaluate(()=>[...marks.values()].map(m=>m.options.stationKind).sort());
   assert.deepEqual(initial,['assumed','home','observed']);
   const hypothesisColor=await page.evaluate(id=>getComputedStyle(marks.get(id).getElement().querySelector('.station-dot')).backgroundColor,assumed.id);
   assert.equal(hypothesisColor,'rgb(23, 76, 156)','Assumed stations must be dark blue');
   const markerStyles=await page.evaluate(()=>[...marks.values()].filter(m=>m.options.stationKind!=='home').map(m=>{const s=getComputedStyle(m.getElement().querySelector('.station-dot'));return {kind:m.options.stationKind,color:s.backgroundColor,transform:s.transform,border:s.borderRadius};}));
   assert.equal(markerStyles.find(m=>m.kind==='observed').color,'rgb(179, 188, 197)');
   assert.equal(markerStyles.find(m=>m.kind==='observed').transform,'none');
   assert.notEqual(markerStyles.find(m=>m.kind==='assumed').transform,'none','Assumptions also differ by diamond shape');
   // Existing marker must change from assumed to observed and back.
   await page.evaluate(n=>renderNodes([...nodes.filter(n=>!n.display_hypothesis),n]),assumed);
   assert.equal(await page.evaluate(id=>marks.get(id).getElement().querySelector('.station-dot').className,assumed.id),'station-dot');
   await page.evaluate(id=>renderNodes(nodes.filter(n=>n.id!==id)),assumed.id);
   assert((await page.evaluate(id=>marks.get(id).getElement().querySelector('.station-dot').className,assumed.id)).includes('assumed'));
   // Capture actual canvas stroke colors and dashes for uncertain RX and TX.
   await page.evaluate(()=>{window.drawSamples=[];const stroke=ctx.stroke;ctx.stroke=function(){window.drawSamples.push({color:this.strokeStyle,dash:this.getLineDash(),width:this.lineWidth});return stroke.call(this);};});
   for(const [direction,rgb] of [['rx','104,226,195'],['tx','244,189,106']]){
    await page.evaluate(direction=>{window.drawSamples=[];effects=[{p:{...packets[0],direction},t:performance.now()-1500}];},direction);
    await page.waitForTimeout(100);
    const strokes=await page.evaluate(()=>drawSamples.filter(s=>s.width===2));
    assert(strokes.length>0);assert(strokes.every(s=>s.color.replaceAll(' ','').includes(rgb)&&s.dash.join(',')==='4,4'));
   }
   if(process.env.TEST_SCREENSHOT_DIR)await page.screenshot({path:path.join(process.env.TEST_SCREENSHOT_DIR,`legend-live-${viewport.width}.png`)});
   await page.evaluate(()=>showPacketHops(packets[0],1));
   if(viewport.width<=850)await page.locator('#maplegend summary').click();
   assert(await page.locator('#legend-hops').isVisible());assert(!(await page.locator('#legend-live').isVisible()));
   assert(await page.locator('#legend-candidates').isVisible());assert(await page.locator('#legend-context').isVisible());
   assert.equal(await page.evaluate(()=>packetHopLayer.getLayers().filter(l=>l.options.candidateId).length),2);
   assert(await page.evaluate(()=>packetHopLayer.getLayers().filter(l=>l.options.candidateId).every(l=>l.options.color==='#8cbcff')));
   assert(!overlaps(await page.locator('#maplegend').boundingBox(),await page.locator('#packetmap').boundingBox()),'Hop banner must not cover the legend toggle');
   if(process.env.TEST_SCREENSHOT_DIR)await page.screenshot({path:path.join(process.env.TEST_SCREENSHOT_DIR,`legend-hops-${viewport.width}.png`)});
   if(viewport.width<=850)await page.locator('#maplegend summary').click();
   await page.locator('#clearpackethops').click();
   if(viewport.width<=850)await page.locator('#maplegend summary').click();
   assert(await page.locator('#legend-live').isVisible());assert(await page.locator('#motion').isVisible());
   if(process.env.TEST_BLOCK_SSE){
    await page.waitForFunction(()=>packets.some(p=>p.id===2),null,{timeout:15000});
    assert.equal(await page.evaluate(()=>window.meshLiveMode),'polling');
    assert((await page.locator('#status').innerText()).includes('5-s-Abruf'));
    assert(await page.locator('#offline').isHidden());
   }
   assert.deepEqual(errors,[]);results.push({viewport,passed:true,polling:!!process.env.TEST_BLOCK_SSE});await page.close();
  }
  console.log(JSON.stringify({results}));
 }finally{await browser.close();server.closeAllConnections();server.close();}
})().catch(error=>{console.error(error);server.closeAllConnections();server.close();process.exitCode=1;});

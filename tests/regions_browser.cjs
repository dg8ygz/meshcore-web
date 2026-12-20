const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'../static'),now=Date.now()/1000;
const home={id:'DD'.repeat(32),name:'Empfänger',lat:52,lon:8};
const status={healthy:true,connected:true,server_time:now,last_heartbeat:now,radio:{stale:true}};
const packet=(id,region)=>({id,label:'Test',direction:'rx',received_at:now,rssi:-90,snr:5,path:['AB'],route:'flood',region,raw:'1501AB1234',device_ts:0,seq:id,boot:1,display_route:{hops:[],segments:[]}});
const fixtures=[packet(1,{status:'known',names:['de-nw-owl']}),packet(2,{status:'unscoped',names:[]}),packet(3,{status:'unknown',names:[],code:'FFFF'})];
let statsEmpty=false,statsFail=false;
(async()=>{
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 try{
 for(const width of [1440,390]){
  const page=await browser.newPage({viewport:{width,height:960}}),errors=[];
  page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',async r=>{
   const url=new URL(r.request().url()),p=url.pathname;
   const json=x=>r.fulfill({json:x});
   if(p.endsWith('/api/state'))return json({status,receiver:home,nodes:[home],neighbors:[],counts_hour:{rx:3,tx:0},stored:3});
   if(p.endsWith('/api/packets'))return json({packets:fixtures});
   if(p.includes('/api/packet/'))return json(fixtures[Number(p.split('/').pop())-1]);
   if(p.endsWith('/api/events'))return r.fulfill({contentType:'text/event-stream',body:': keepalive\n\n'});
   if(p.endsWith('/api/stats')){
    if(statsFail)return r.fulfill({status:503,body:'test'});
    const period=url.searchParams.get('period'),n=period==='hour'?3:period==='week'?30:10;
    return json({status,receiver:'Test',counts:{rx:n,tx:2},generated_at:now,start:now-3600,end:now,bucket_seconds:3600,period,packet_history_since:now-7200,radio_history_since:null,series:[{time:now-3600,rx:n,tx:2}],types:[],total:n+2,type_history:{history_since:null,types:[],series:[{time:now-3600}],start:now-3600,end:now,period:'week',bucket_seconds:3600},regions:{items:statsEmpty?[]:[{label:'de-nw',rx:n,tx:2,total:n+2},{label:'Ohne Region',rx:1,tx:0,total:1}],total:statsEmpty?0:n+3,backfill_complete:true,history_since:now-7200}});
   }
   if(url.hostname!=='fixture.local')return r.abort();
   let file=p.endsWith('/stats')?'stats.html':p.endsWith('/meshcore/')?'index.html':p.split('/static/')[1];
   if(!file||file.includes('..'))return r.abort();
   const contentType=file.endsWith('.html')?'text/html':file.endsWith('.css')?'text/css':'application/javascript';
   return r.fulfill({contentType,body:fs.readFileSync(path.join(root,file))});
  });
  await page.goto('http://fixture.local/meshcore/');await page.locator('.packet').first().waitFor();
  const signal=await page.locator('.packet-signal').first().innerText();assert.match(signal,/1 Hop/);assert.match(signal,/de-nw-owl/);assert(!signal.includes('Pfadkürzel'));
  assert.match(await page.locator('.packet-region').nth(1).innerText(),/ohne Region/);
  for(let i=0;i<3;i++){await page.locator('.packet').nth(i).click();await page.locator('#detailbody pre').waitFor();assert.match(await page.locator('#detailbody').innerText(),[/de-nw-owl/,/Ohne Regionskennung/,/Unbekannte Region.*FFFF/][i]);await page.locator('#close').click();}
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:`/tmp/meshcore-regions-live-${width}.png`,fullPage:true});
  await page.goto('http://fixture.local/meshcore/stats');await page.locator('#regions .type-row').first().waitFor();
  assert.equal(await page.locator('#regions .type-row').count(),2);
  assert.equal(await page.locator('#regions .type-track').first().getAttribute('aria-label'),'de-nw: RX 10, TX 2');
  assert(await page.evaluate(()=>document.querySelector('.region-panel').compareDocumentPosition(document.querySelector('.diagnostics'))&Node.DOCUMENT_POSITION_FOLLOWING));
  for(const [period,n]of [['hour',3],['week',30]]){await page.selectOption('#period',period);await page.waitForFunction(n=>document.querySelector('#regions .type-track').getAttribute('aria-label')===`de-nw: RX ${n}, TX 2`,n);}
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:`/tmp/meshcore-regions-stats-${width}.png`,fullPage:true});
  statsEmpty=true;await page.locator('#refresh').click();await page.getByText('Noch keine Regionsdaten im Zeitraum.').waitFor();statsFail=true;await page.locator('#refresh').click();await page.locator('#error').waitFor();assert.match(await page.locator('#regions').innerText(),/Noch keine/);
  statsEmpty=statsFail=false;assert.deepEqual(errors,[]);await page.close();
 }
 console.log('PASS: Hop, known/unscoped/unknown regions, details, sorted RX/TX bars, periods, empty/error state, desktop/mobile layout');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});

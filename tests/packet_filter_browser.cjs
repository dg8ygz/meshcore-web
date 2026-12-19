// Isolated browser fixtures. No production collector or database is contacted.
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../static');
const home = {id:'DD'.repeat(32), name:'Empfänger', lat:52, lon:8};
const station = {id:'ABCD12'+'00'.repeat(29), name:'Bergstation Ähre', lat:52.1, lon:8.1};
const other = {id:'11'.repeat(32), name:'Andere Station', lat:52.2, lon:8.2};
function packet(id, hashes, node) {
 return {id, label:'Testpaket', direction:'rx', received_at:Date.now()/1000,
  rssi:-80, snr:5, path:hashes, route:'flood',
  display_route:{hops:[...hashes.map((hash,i)=>({hash,node:i===0?node:null})),{hash:'DD',node:home}],segments:[]}};
}
const fixtures=[packet(3,['FF']),packet(2,['11'],other),packet(1,['AB','1234','56789A'],station)];
const requests=[], streams=new Set();
let failSearch=false;
const server=http.createServer((req,res)=>{
 const url=new URL(req.url,'http://localhost'), pathname=url.pathname;
 const json=value=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(value));};
 const status={server_time:Date.now()/1000,healthy:true,connected:true,last_heartbeat:Date.now()/1000};
 if(pathname==='/meshcore/api/state')return json({status,receiver:home,nodes:[home,station,other],neighbors:[],counts_hour:{rx:3,tx:0},stored:3});
 if(pathname==='/meshcore/api/packets'){
  const q=url.searchParams.get('station')||'';requests.push(Object.fromEntries(url.searchParams));
  if(failSearch){res.writeHead(503);res.end('Test: Suche nicht verfügbar');return;}
  const matches=['AB','ABCD','ABCD12','1234','56789A','berg','ähre'].includes(q);
  return json({packets:q?(matches?[fixtures[2]]:[]):fixtures});
 }
 if(pathname==='/meshcore/api/events'){
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.write(': connected\n\n');
  streams.add(res);res.on('close',()=>streams.delete(res));return;
 }
 const relative=pathname==='/meshcore/'?'index.html':pathname.replace(/^\/meshcore\/static\//,'');
 const file=path.resolve(root,relative);
 if(!file.startsWith(root+path.sep)||!fs.existsSync(file)){res.writeHead(404);res.end();return;}
 res.writeHead(200,{'Content-Type':{'.html':'text/html','.js':'application/javascript','.css':'text/css'}[path.extname(file)]||'application/octet-stream'});
 fs.createReadStream(file).pipe(res);
});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 try{
  for(const viewport of [{width:1440,height:960},{width:390,height:844}]){
   const page=await browser.newPage({viewport}),errors=[];
   page.on('pageerror',e=>errors.push(String(e)));
   await page.route('https://tile.openstreetmap.org/**',r=>r.abort());
   await page.goto(`http://127.0.0.1:${server.address().port}/meshcore/`,{waitUntil:'domcontentloaded'});
   await page.waitForFunction(()=>document.querySelector('#feedcount').textContent==='3');
   const input=page.locator('#stationquery'),apply=page.getByRole('button',{name:'Filter anwenden'});
   const initialRequests=requests.length;
   await input.fill('BERG');
   assert.equal(await page.locator('#feedcount').innerText(),'3','Typing alone must not apply');
   assert.equal(requests.length,initialRequests);
   await apply.click();
   await page.waitForFunction(()=>document.querySelector('#feedcount').textContent==='1');
   assert.equal(requests.at(-1).station,'berg');
   assert((await page.locator('#feed').innerText()).includes('Bergstation Ähre'));
   for(const query of ['ab','ab:cd','AB CD 12','1234','56789A','ÄHRE']){
    await input.fill(query);await input.press('Enter');
    await page.waitForFunction(()=>document.querySelector('#stationfilterstatus').textContent.startsWith('Aktiv:'));
    assert.equal(await page.locator('#feedcount').innerText(),'1',query);
   }
   await page.locator('#period').selectOption('week');
   await page.waitForFunction(()=>document.querySelector('#stationfilterstatus').textContent.startsWith('Aktiv:'));
   await page.locator('[data-dir="rx"]').click();
   await page.waitForTimeout(100);
   assert.equal(requests.at(-1).station,'ähre');assert.equal(requests.at(-1).period,'week');assert.equal(requests.at(-1).direction,'rx');
   // Real SSE messages must obey the same applied filter.
   for(const response of streams){
    response.write('event: packet\ndata: '+JSON.stringify(packet(10,['11'],other))+'\n\n');
    response.write('event: packet\ndata: '+JSON.stringify(packet(11,['AB'],station))+'\n\n');
   }
   await page.waitForFunction(()=>document.querySelector('#feedcount').textContent==='2');
   assert(!(await page.locator('#feed').innerText()).includes('Andere Station'));
   await input.fill('No result');await apply.click();
   await page.waitForFunction(()=>document.querySelector('#feedcount').textContent==='0');
   assert(await page.locator('#feed .empty').isVisible());
   await input.fill('');await apply.click();
   await page.waitForFunction(()=>document.querySelector('#feedcount').textContent==='3');
   assert.equal(requests.at(-1).station,'');
   failSearch=true;await input.fill('berg');await apply.click();
   await page.waitForFunction(()=>document.querySelector('#stationfilterstatus').textContent.includes('nicht vollständig geladen'));
   failSearch=false;
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No horizontal overflow');
   const a=await input.boundingBox(),b=await apply.boundingBox();
   assert(a.x+a.width<=b.x+1,'Button sits after input');
   assert.equal(errors.length,0,errors.join('\n'));
   await page.screenshot({path:`/tmp/meshcore-filter-${viewport.width}.png`,fullPage:true});
   await page.close();
  }
  console.log('PASS: desktop/mobile, names, 1/2/3-byte IDs, apply/reset, history parameters, SSE, failure display, layout');
 }finally{await browser.close();for(const res of streams)res.end();server.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

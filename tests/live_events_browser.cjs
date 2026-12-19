const assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const code=fs.readFileSync(path.join(__dirname,'../static/live-events.js'));
const states=new Map(),epoch='0123456789abcdef';
function state(mode){if(!states.has(mode))states.set(mode,{polls:[],entries:[],seq:0});return states.get(mode);}
function add(mode,id){const s=state(mode);s.entries.push({id:`${epoch}:${++s.seq}`,event:'packet',data:{id}});}
const server=http.createServer((req,res)=>{
 const url=new URL(req.url,'http://localhost'),[,mode,endpoint]=url.pathname.split('/'),s=state(mode);
 if(url.pathname==='/live-events.js'){res.writeHead(200,{'Content-Type':'text/javascript'});res.end(code);return;}
 if(endpoint==='events'){
  if(mode==='blocked'||mode==='slow'||mode==='limited'){res.writeHead(403);res.end();return;}
  res.writeHead(200,{'Content-Type':'text/event-stream'});res.flushHeaders();
  if(mode==='buffered')return;
  const status=()=>res.write(`id: ${epoch}:${s.seq}\nevent: status\ndata: {"healthy":true}\n\n`);
  status();
  if(mode==='broken'){add(mode,1);res.write(`id: ${epoch}:1\nevent: packet\ndata: {"id":1}\n\n`);setTimeout(()=>{add(mode,2);res.destroy();},80);return;}
  const timer=setInterval(status,80);res.on('close',()=>clearInterval(timer));return;
 }
 if(endpoint==='live'){
  s.polls.push({time:Date.now(),cursor:url.searchParams.get('cursor')});
  if(mode==='slow'&&s.polls.length===1)return;
  if(mode==='limited'&&s.polls.length===1){res.writeHead(429,{'Retry-After':'1'});res.end('{}');return;}
  const cursor=url.searchParams.get('cursor'),number=Number(cursor?.split(':')[1]||0);
  const output={cursor:`${epoch}:${s.seq}`,resync:!cursor,events:cursor?s.entries.filter(e=>Number(e.id.split(':')[1])>number):[],status:{healthy:true}};
  const body=JSON.stringify(output);res.writeHead(200,{'Content-Type':'application/json','Content-Length':Buffer.byteLength(body),'Cache-Control':'no-store'});res.end(body);return;
 }
 res.writeHead(200,{'Content-Type':'text/html'});res.end('<div id="status"></div><script src="/live-events.js"></script>');
});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 try{
  for(const mode of ['healthy','blocked','buffered','broken','slow','limited']){
   const page=await browser.newPage();page.setDefaultTimeout(5000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
   await page.goto(`http://127.0.0.1:${server.address().port}/`);
   await page.evaluate(mode=>{window.received=[];window.errors=0;window.resyncs=0;window.client=new MeshLiveEvents(`/${mode}/events`,{staleMs:200,pollMs:80,timeoutMs:100});client.addEventListener('packet',e=>received.push(JSON.parse(e.data).id));client.addEventListener('resync',()=>resyncs++);client.onerror=()=>errors++;},mode);
   if(mode==='healthy'){
    await page.waitForTimeout(500);assert.equal(state(mode).polls.length,0);assert.equal(await page.evaluate(()=>client.mode),'stream');
   }else{
    await page.waitForFunction(()=>client.mode==='polling'&&client.cursor!==null);
    if(mode==='broken'){await page.waitForFunction(()=>received.length===2);assert.deepEqual(await page.evaluate(()=>received),[1,2]);assert.equal(state(mode).polls[0].cursor,`${epoch}:1`);}
    else{assert.equal(await page.evaluate(()=>resyncs),1);add(mode,42);await page.waitForFunction(()=>received.includes(42));}
    await page.waitForTimeout(200);
    const ids=await page.evaluate(()=>received);assert.equal(new Set(ids).size,ids.length,'No duplicate packets');
    if(mode==='limited')assert(state(mode).polls[1].time-state(mode).polls[0].time>=1000,'Respect Retry-After');
    if(mode==='slow')assert(await page.evaluate(()=>errors)>=1,'Timed-out poll is retried');
   }
   await page.evaluate(()=>client.close());assert.deepEqual(errors,[]);await page.close();console.log(mode+': passed');
  }
 }finally{await browser.close();server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exit(1)});

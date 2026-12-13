// Run against a test/live dashboard; all clock checks use synthetic status only.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 try {
  for(const skew of [3600000,-3600000]) {
   const page=await browser.newPage();
   await page.route('https://tile.openstreetmap.org/**',r=>r.abort());
   if(process.env.APP_JS_OVERRIDE)await page.route('**/static/app.js?*',r=>r.fulfill({contentType:'application/javascript',body:fs.readFileSync(process.env.APP_JS_OVERRIDE,'utf8')}));
   await page.addInitScript(offset=>{const original=Date.now.bind(Date);Date.now=()=>original()+offset;},skew);
   await page.goto(process.env.APP_URL||'http://127.0.0.1:8765/',{waitUntil:'domcontentloaded'});
   await page.waitForFunction(()=>typeof updateStatus==='function');
   const result=await page.evaluate(()=>{
    const text=()=>document.getElementById('status').textContent;
    updateStatus({connected:true,healthy:true,server_time:1700000000,last_heartbeat:1699999998,last_packet:1699999999,heartbeat:{dropped:0}});
    const fresh=text(),age=document.getElementById('heartbeat').textContent;
    const oldNow=Date.now;Date.now=()=>oldNow()+86400000;tick();const afterJump=text();
    serverClockAt-=21000;tick();const stale=text();
    updateStatus({...status,healthy:true});const replay=text();
    updateStatus({...status,healthy:true,server_time:1700000025,last_heartbeat:1700000024});const recovered=text();
    return {fresh,age,afterJump,stale,replay,recovered};
   });
   assert.match(result.fresh,/Live verbunden/);assert.match(result.age,/Heartbeat: [23] s/);
   assert.match(result.afterJump,/Live verbunden/);assert.match(result.stale,/Warte auf Heartbeat/);
   assert.match(result.replay,/Warte auf Heartbeat/);assert.match(result.recovered,/Live verbunden/);
   console.log(JSON.stringify({skew,...result}));await page.close();
  }
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});

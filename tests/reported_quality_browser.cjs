// Run with NODE_PATH pointing to Playwright when dependencies live elsewhere.
const assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
const node=(id,name,lat)=>({id:id.repeat(64),name,lat,lon:8});
const home=node('C','Home',52),a=node('A','A',52.1),b=node('B','<img src=x onerror=alert(1)>',52.2);
const ep=(n,state='probable')=>({node:n,prefix:n?.id.slice(0,2)||null,state,candidates:n?1:0});
const sample={snr_samples:2,snr_avg:-5,snr_min:-8,snr_max:-2,snr_last:-2,last_seen:1797160000};
const fixture={receiver:home,generated_at:1797160000,neighbors:[{...a,...sample,rssi_avg:-100,probable_count:1}],reported_quality:{reports:[
 {...sample,source:'trace',from:ep(a),to:ep(b),verified:false},
 {...sample,source:'discovery',from:ep(null,'unknown_sender'),to:ep(b,'reported_id'),verified:false},
 {...sample,source:'trace',from:ep(a),to:{...ep(null,'ambiguous'),prefix:'FF',candidates:2},verified:false}
]}};
const blankPng=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=','base64');
let server,browser;
(async()=>{
 server=http.createServer((req,res)=>{
  const url=new URL(req.url,'http://localhost');
  if(url.pathname==='/api/events'){
   res.writeHead(200,{'Content-Type':'text/event-stream'});
   res.write('event: status\ndata: {"healthy":true}\n\n');return;
  }
  if(url.pathname==='/api/activity'){
   res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(fixture));return;
  }
  const f=path.join(root,url.pathname==='/quality'?'static/quality.html':url.pathname);
  if(!f.startsWith(root+path.sep)||!fs.existsSync(f)){res.writeHead(404);res.end();return;}
  res.setHeader('Content-Type',({'.html':'text/html','.js':'application/javascript','.css':'text/css'})[path.extname(f)]||'application/octet-stream');
  res.end(fs.readFileSync(f));
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:960}}),errors=[];
 page.on('pageerror',e=>errors.push(String(e)));
 page.on('dialog',()=>{throw Error('Station name executed JavaScript');});
 await page.route('https://tile.openstreetmap.org/**',r=>r.fulfill({contentType:'image/png',body:blankPng}));
 await page.goto('http://127.0.0.1:'+server.address().port+'/quality');
 await page.waitForFunction(()=>document.querySelectorAll('#feed button').length===4);
 const counts=()=>page.evaluate(()=>({lines:layers.getLayers().filter(l=>l instanceof L.Polyline).length,arrows:document.querySelectorAll('.snr-direction').length}));
 assert.deepEqual(await counts(),{lines:2,arrows:1});
 await page.locator('#source').selectOption('discovery');
 assert.equal(await page.locator('#feed button').count(),1);
 assert.deepEqual(await counts(),{lines:0,arrows:0});
 await page.locator('#feed button').click();
 await page.waitForFunction(()=>document.querySelectorAll('.leaflet-popup').length===1);
 assert.match(await page.locator('.leaflet-popup').innerText(),/Unbekannte Sender/);
 assert.match(await page.locator('.leaflet-popup').innerText(),/verschiedene Sender/);
 assert.equal(await page.locator('.leaflet-popup img').count(),0);
 await page.locator('#source').selectOption('trace');
 assert.equal(await page.locator('#feed button').count(),2);
 assert.deepEqual(await counts(),{lines:1,arrows:1});
 await page.locator('#source').selectOption('local');
 assert.deepEqual(await counts(),{lines:1,arrows:0});
 await page.locator('#feed button').click();
 await page.waitForFunction(()=>document.querySelectorAll('.leaflet-popup').length===1);
 assert.match(await page.locator('.leaflet-popup').innerText(),/RSSI Ø -100/);
 await page.locator('#minimum').selectOption('3');
 assert.equal(await page.locator('#feed button').count(),0);
 await page.locator('#minimum').selectOption('1');
 await page.locator('#metric').selectOption('min');
 assert.match(await page.locator('#feed').innerText(),/-8 dB/);
 await page.locator('#info').click();assert.equal(await page.locator('dialog').isVisible(),true);
 await page.locator('#close').click();
 await page.setViewportSize({width:390,height:844});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 assert.deepEqual(errors,[]);
 console.log('SNR browser: filters, direction arrows, unknown endpoints, XSS, metrics, dialog and mobile layout passed');
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{if(browser)await browser.close();if(server){server.closeAllConnections();server.close();}});

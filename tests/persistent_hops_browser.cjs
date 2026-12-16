// Nur gegen tests/hop_browser_server.py --fixed-captcha ausführen.
// Die Testauswahl landet in dessen eigener SQLite-Datei, nie im Produktivarchiv.
const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const base=process.env.TEST_URL||'http://127.0.0.1:18765/meshcore/';
if(!new URL(base).hostname.match(/^(127\.0\.0\.1|localhost)$/))throw Error('Nur isolierter lokaler Testserver erlaubt');
(async()=>{
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});const results=[];
 try{
  for(const viewport of [{width:1440,height:960},{width:390,height:844}]){
   const context=await browser.newContext({viewport});const page=await context.newPage();await page.route('https://tile.openstreetmap.org/**',r=>r.abort());const errors=[];page.on('pageerror',e=>errors.push(String(e)));
   await page.goto(base,{waitUntil:'domcontentloaded'});await page.waitForFunction(()=>packets.length>0);
   await page.evaluate(()=>showPacket(1));await page.locator('[data-hop-index="1"]').click();
   assert((await page.locator('#hop-panel').innerText()).includes('Automatik'));
   assert.equal(await page.locator('#hop-panel img').count(),0,'Stationsname ist Text');
   await page.getByRole('button',{name:'Kandidaten auf Karte ansehen',exact:true}).click();
   await page.waitForTimeout(400);
   const firstTarget=await page.evaluate(()=>{const marker=packetHopLayer.getLayers().filter(l=>l.options.candidateId)[0];const pt=map.latLngToContainerPoint(marker.getLatLng()),box=document.querySelector('#map').getBoundingClientRect();return {x:pt.x+box.left,y:pt.y+box.top};});
   await page.mouse.click(firstTarget.x,firstTarget.y);
   await page.waitForTimeout(500);await page.getByRole('button',{name:'Diese Station auswählen',exact:true}).evaluate(button=>button.click());
   await page.waitForFunction(()=>document.querySelector('.captcha-image')?.naturalWidth>0);
   await page.waitForFunction(()=>!document.querySelector('.hop-save-form button[type=submit]').disabled);await page.locator('.hop-save-form input[type=password]').fill('T'.repeat(32));await page.locator('.hop-save-form input[type=text]').fill('00000');await page.getByRole('button',{name:'Dauerhaft für alle speichern',exact:true}).click();
   await page.getByRole('status').filter({hasText:'Captcha falsch'}).waitFor();
   let d=await page.evaluate(()=>api('packet/1'));assert.equal(d.display_route.hops[1].method,'automatic_nearest');
   await page.waitForFunction(()=>!document.querySelector('.hop-save-form button[type=submit]').disabled);await page.locator('.hop-save-form input[type=password]').fill('T'.repeat(32));await page.locator('.hop-save-form input[type=text]').fill('11111');await page.getByRole('button',{name:'Dauerhaft für alle speichern',exact:true}).click();
   await page.locator('.hop-success').waitFor();
   d=await page.evaluate(()=>api('packet/1'));assert.equal(d.display_route.hops[1].method,'saved_preference');
   assert.equal(d.route_info.hops[1].node,null,'Funkzuordnung unverändert');
   // Andere Browsersitzung ohne Cookies sieht dieselbe gespeicherte Wahl.
   const other=await browser.newContext();const otherPage=await other.newPage();await otherPage.goto(base,{waitUntil:'domcontentloaded'});
   await otherPage.waitForFunction(()=>packets.length>0);const global=await otherPage.evaluate(()=>packets[0].display_route.hops[1].method);assert.equal(global,'saved_preference');await other.close();
   await page.reload({waitUntil:'domcontentloaded'});await page.waitForFunction(()=>packets.length>0);await page.evaluate(()=>showPacket(1));await page.locator('[data-hop-index="1"]').click();
   // Zwei-Byte-Hop: Kandidatenkarte -> orange Station -> Auswahl -> Captcha.
   await page.getByRole('button',{name:'Kandidaten auf Karte ansehen',exact:true}).click();
   await page.waitForTimeout(400);
   const mapCandidates=await page.evaluate(()=>{
    const candidates=packetHopLayer.getLayers().filter(l=>l.options.candidateId);
    const coords=candidates.map(l=>l.getLatLng());
    const pad=hopMapPadding();const expected=Math.min(14,map.getBoundsZoom(L.latLngBounds(coords),false,L.point(pad.paddingTopLeft).add(L.point(pad.paddingBottomRight))));
    return {count:candidates.length,colors:candidates.map(l=>l.options.color),zoom:map.getZoom(),expected};
   });
   assert.equal(mapCandidates.count,2);assert(mapCandidates.colors.every(c=>c==='#f4bd6a'));
   assert.equal(mapCandidates.zoom,mapCandidates.expected,'Zoom umfasst die Kandidaten, nicht den ganzen Pfad');
   if(process.env.TEST_SCREENSHOT_DIR)await page.screenshot({path:process.env.TEST_SCREENSHOT_DIR+'/candidates-'+viewport.width+'.png'});
   await page.waitForTimeout(300);
   const target=await page.evaluate(()=>{
    const marker=packetHopLayer.getLayers().filter(l=>l.options.candidateId)[1];
    const point=map.latLngToContainerPoint(marker.getLatLng()),box=document.querySelector('#map').getBoundingClientRect();return {x:point.x+box.left,y:point.y+box.top};
   });
   await page.mouse.click(target.x,target.y);
   await page.waitForTimeout(500);await page.getByRole('button',{name:'Diese Station auswählen',exact:true}).evaluate(button=>button.click());
   await page.waitForFunction(()=>document.querySelector('.captcha-image')?.naturalWidth>0);
   assert((await page.locator('.hop-save-form').innerText()).includes('Alternative'));
   assert((await page.locator('#hop-panel').innerText()).includes('E253'));

   await page.waitForFunction(()=>!document.querySelector('.hop-save-form button[type=submit]').disabled);await page.locator('.hop-save-form input[type=password]').fill('T'.repeat(32));await page.locator('.hop-save-form input[type=text]').fill('11111');await page.getByRole('button',{name:'Dauerhaft für alle speichern',exact:true}).click();await page.locator('.hop-success').waitFor();
   d=await page.evaluate(()=>api('packet/1'));assert.equal(d.display_route.hops[1].node.name,'Alternative');
   await page.locator('#showpackethops').click();
   const lines=await page.evaluate(()=>packetHopLayer.getLayers().filter(l=>l.options.assumed).map(l=>l.getLatLngs().map(p=>[p.lat,p.lng])));
   assert.deepEqual(lines,[[[52,8],[52.2,8]]],'Keine Linie über den unbekannten Hop');
   const focused=await page.evaluate(()=>{
    const before=packetHopLayer.getLayers().length;onPacket({...packets[0],id:99});renderNodes(nodes);
    return {before,after:packetHopLayer.getLayers().length,effects:effects.length,otherMarkers:[...marks.values()].filter(m=>map.hasLayer(m)).length};
   });
   assert.equal(focused.after,focused.before);assert.equal(focused.effects,0);assert.equal(focused.otherMarkers,0,'Nur ausgewählte Hops sichtbar');
   await page.locator('#packetmap').getByRole('button',{name:'Hop-Auswahl',exact:true}).click();
   await page.getByRole('button',{name:'Gespeicherte Wahl auf Automatik zurückstellen',exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>window.injected),undefined);
   assert(await page.evaluate(()=>{const d=document.querySelector('#detail');return document.documentElement.scrollWidth<=innerWidth&&d.scrollWidth<=d.clientWidth+1;}));
   if(process.env.TEST_SCREENSHOT_DIR)await page.screenshot({path:process.env.TEST_SCREENSHOT_DIR+'/persistent-'+viewport.width+'.png'});
   await page.getByRole('button',{name:'Gespeicherte Wahl auf Automatik zurückstellen',exact:true}).click();
   await page.waitForFunction(()=>document.querySelector('.captcha-image')?.naturalWidth>0);await page.waitForFunction(()=>!document.querySelector('.hop-save-form button[type=submit]').disabled);await page.locator('.hop-save-form input[type=password]').fill('T'.repeat(32));await page.locator('.hop-save-form input[type=text]').fill('11111');await page.getByRole('button',{name:'Dauerhaft für alle speichern',exact:true}).click();await page.locator('.hop-success').waitFor();
   d=await page.evaluate(()=>api('packet/1'));assert.equal(d.display_route.hops[1].method,'automatic_nearest');
   assert.deepEqual(errors,[]);results.push({viewport,passed:true,errors});await context.close();
  }
  console.log(JSON.stringify({at:new Date().toISOString(),results}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});

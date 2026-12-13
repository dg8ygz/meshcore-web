const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
 try{
 const page=await browser.newPage();await page.goto('about:blank');
 await page.addScriptTag({path:require('node:path').join(__dirname,'../static/api-client.js')});
 const result=await page.evaluate(async()=>{
  let calls=0;const start=performance.now();
  window.fetch=async()=>{calls++;return calls===1?new Response('{}',{status:429,headers:{'Retry-After':'1'}}):new Response('{"ok":true}');};
  const responses=await Promise.all([meshApiFetch('api/test'),meshApiFetch('api/test')]);
  const values=await Promise.all(responses.map(r=>r.json()));const waited=performance.now()-start;
  const getCalls=calls;calls=0;window.fetch=async()=>{calls++;throw Error('network');};
  try{await meshApiFetch('api/change',{method:'POST'});}catch(e){}
  const failedPostCalls=calls;calls=0;
  window.fetch=async()=>{calls++;return calls===1?new Response('',{status:429,headers:{'Retry-After':'1'}}):new Response('{}');};
  const post=await meshApiFetch('api/change',{method:'POST'});
  const postCalls=calls;
  window.fetch=async()=>new Response('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>',{headers:{'Content-Type':'image/svg+xml'}});
  const img=document.createElement('img');document.body.append(img);await meshApiImage(img,'api/captcha.svg');await img.decode();
  return {getCalls,values,waited,failedPostCalls,postCalls,postStatus:post.status,imageWidth:img.naturalWidth};
 });
 assert.equal(result.getCalls,2);assert.equal(result.values.length,2);assert.ok(result.waited>=1000);assert.equal(result.failedPostCalls,1);assert.equal(result.postCalls,2);assert.equal(result.postStatus,200);assert.equal(result.imageWidth,10);
 console.log(JSON.stringify(result));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});

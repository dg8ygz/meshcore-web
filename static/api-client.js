// Share retries within this page. A 429 never reached the API handler, so its
// Retry-After can also be honored safely for a rejected preference POST.
(()=>{
 let queue=Promise.resolve();const reads=new Map();
 const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 window.meshApiFetch=(url,options={})=>{
  const key=(options.method||'GET').toUpperCase()==='GET'?String(url):null;
  if(key&&reads.has(key))return reads.get(key).then(r=>r.clone());
  const work=queue.then(async()=>{
   for(let attempt=0;;attempt++){
    const response=await fetch(url,options);
    if(response.status!==429||attempt>=3)return response;
    const seconds=Number(response.headers.get('Retry-After'));
    await response.text();
    await sleep((Number.isFinite(seconds)&&seconds>0?seconds:10)*1000+100);
   }
  });
  queue=work.catch(()=>{});
  if(!key)return work;
  reads.set(key,work);
  work.then(()=>reads.delete(key),()=>reads.delete(key));
  return work.then(r=>r.clone());
 };
 window.meshApiImage=async(img,url)=>{
  const response=await meshApiFetch(url,{cache:'no-store'});
  if(!response.ok)throw Error('HTTP '+response.status);
  const blob=await response.blob();
  const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(reader.error);reader.readAsDataURL(blob);});
  if(img.isConnected)img.src=data;
 };
})();

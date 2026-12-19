// Prefer SSE. If it errors or delivers no data, use finite HTTPS responses.
// Polling stays active for this page visit to avoid repeatedly hitting a proxy
// that buffers streams. A reload tries SSE again.
(()=>{
 window.meshLiveMode='stream';
 window.MeshLiveEvents=class extends EventTarget{
  constructor(url='api/events',options={}){
   super();this.url=url;this.options={staleMs:20000,pollMs:5000,timeoutMs:12000,...options};
   this.cursor=null;this.mode='stream';this.closed=false;this.failures=0;
   this.startTimer=setTimeout(()=>this.start(),0);
  }
  emit(kind,data,id=''){
   const event=new MessageEvent(kind,{data:JSON.stringify(data),lastEventId:id});
   this.dispatchEvent(event);this['on'+kind]?.(event);
  }
  touch(){clearTimeout(this.staleTimer);this.staleTimer=setTimeout(()=>this.fallback(),this.options.staleMs);}
  start(){
   if(this.closed)return;this.touch();
   try{this.source=new EventSource(this.url);}catch(e){this.fallback();return;}
   this.source.onopen=()=>this.emit('open',{});
   for(const kind of ['packet','status','nodes','route_preferences','resync'])this.source.addEventListener(kind,event=>{
    if(this.closed||this.mode!=='stream')return;
    try{const data=JSON.parse(event.data);if(event.lastEventId)this.cursor=event.lastEventId;this.touch();this.emit(kind,data,event.lastEventId);}
    catch(e){this.fallback();}
   });
   this.source.onerror=()=>this.fallback();
  }
  fallback(){
   if(this.closed||this.mode==='polling')return;
   this.mode='polling';window.meshLiveMode='polling';clearTimeout(this.staleTimer);this.source?.close();
   this.emit('transport',{mode:'polling',interval_seconds:this.options.pollMs/1000});
   const status=document.getElementById('status');if(status)status.title='Aktualisierung über normale HTTPS-Abfragen alle 5 Sekunden';
   this.poll();
  }
  async poll(){
   if(this.closed)return;
   let delay=this.options.pollMs;
   this.controller=new AbortController();
   const timeout=setTimeout(()=>this.controller.abort(),this.options.timeoutMs);
   try{
    const url=new URL('live',new URL(this.url,location.href));
    if(this.cursor)url.searchParams.set('cursor',this.cursor);
    url.searchParams.set('_',Date.now()); // Defeat intermediary caches as well.
    const response=await fetch(url,{cache:'no-store',signal:this.controller.signal});
    if(!response.ok){
     const retry=Number(response.headers.get('Retry-After'));
     if(response.status===429&&Number.isFinite(retry)&&retry>0)delay=Math.max(delay,retry*1000+100);
     throw Error('HTTP '+response.status);
    }
    const data=await response.json();
    if(this.closed)return;
    if(typeof data.cursor!=='string'||!Array.isArray(data.events)||!data.status)throw Error('Ungültige Live-Antwort');
    for(const entry of data.events){
     if(!['packet','nodes','route_preferences'].includes(entry.event))throw Error('Ungültiges Live-Ereignis');
     this.cursor=entry.id;this.emit(entry.event,entry.data,entry.id);
    }
    this.cursor=data.cursor;
    if(data.resync)this.emit('resync',{});
    this.emit('status',data.status);
    this.failures=0;
   }catch(error){
    if(this.closed)return;
    this.failures++;delay=Math.max(delay,Math.min(60000,this.options.pollMs*2**Math.min(this.failures-1,4)));
    this.emit('error',{message:error.message});
   }finally{
    clearTimeout(timeout);
    if(!this.closed)this.pollTimer=setTimeout(()=>this.poll(),document.hidden?Math.max(delay,15000):delay);
   }
  }
  close(){this.closed=true;clearTimeout(this.startTimer);clearTimeout(this.staleTimer);clearTimeout(this.pollTimer);this.source?.close();this.controller?.abort();}
 };
})();

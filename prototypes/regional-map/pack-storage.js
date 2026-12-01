const cacheName='marinecast-region-packs-v2';
const manifestUrl=new URL('./region.json',location.href);
const archiveUrl=new URL('./region.pmtiles',location.href);
const key=(id='active')=>new URL('./local-packs/'+id,location.href);
const mib=bytes=>(bytes/1048576).toFixed(2)+' MiB';

function validate(manifest){
 if(!/^[a-f0-9]{64}$/.test(manifest?.sha256??'')||
    !Number.isSafeInteger(manifest.bytes)||manifest.bytes<=0||
    !Array.isArray(manifest.bounds)||manifest.bounds.length!==4||!manifest.bounds.every(Number.isFinite)){
  throw Error('Invalid regional map manifest.');
 }
 return manifest;
}
async function verify(blob,manifest){
 const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',await blob.arrayBuffer()));
 if(blob.size!==manifest.bytes||Array.from(digest,byte=>byte.toString(16).padStart(2,'0')).join('')!==manifest.sha256){
  throw Error('Regional archive checksum mismatch.');
 }
}

export async function openRegionalPack(element){
 const cache=await caches.open(cacheName);
 const button=element('pack-download'),remove=element('pack-remove'),progress=element('pack-progress');
 const notice=element('pack-storage-status');
 let active, inProgress=false;
 const pin=await cache.match(key());
 if(pin){
  try{
   const manifest=validate(await pin.json());
   const stored=await cache.match(key(manifest.sha256));
   if(stored){
    const blob=await stored.blob();
    await verify(blob,manifest);
    active={manifest,file:new File([blob],'region.pmtiles'),cached:true};
   }
  } catch{
   notice.textContent='The stored regional map could not be verified.';
  }
 }
 async function refreshControls(){
  button.textContent=active?'Check for map update':'Download regional map';
  remove.hidden=(await cache.keys()).length===0;
  const versions=(await cache.keys()).filter(request=>request.url!==key().href).length;
  const usage=await navigator.storage?.estimate?.().catch(()=>null);
  if(active){
   const estimate=usage?.usage==null?'': ' · origin uses about '+mib(usage.usage);
   notice.textContent='Installed '+mib(active.manifest.bytes)+' · '+versions+
       (versions===1?' stored version':' stored versions')+estimate;
  }
 }
 remove.onclick=async()=>{
  if(inProgress||!confirm('Remove downloaded maps on this device? Saved pins will be kept.'))return;
  await caches.delete(cacheName);
  location.reload();
 };
 await refreshControls();
 return new Promise(resolve=>{
  if(active)resolve(active);
  button.onclick=async()=>{
   if(inProgress)return;
   inProgress=true;
   button.disabled=true;
   let candidateKey;
   try{
    const reply=await fetch(manifestUrl,{cache:'no-store',redirect:'error'});
    if(!reply.ok)throw Error('Map manifest unavailable.');
    const manifest=validate(await reply.json());
    if(active?.manifest.sha256===manifest.sha256){
     notice.textContent='This device already has the latest verified map.';
     return;
    }
    const estimate=await navigator.storage?.estimate?.().catch(()=>null);
    if(estimate?.quota&&estimate.quota-(estimate.usage??0)<manifest.bytes){
     throw Error('Insufficient estimated storage. Free space and retry.');
    }
    if(active&&!confirm('Download '+mib(manifest.bytes)+'? The installed map stays available until verification.'))return;
    const response=await fetch(archiveUrl,{cache:'no-store',redirect:'error'});
    if(!response.ok||!response.body)throw Error('Regional archive unavailable.');
    const reader=response.body.getReader(), chunks=[];
    let count=0;
    progress.hidden=false;progress.max=manifest.bytes;progress.value=0;
    try{
     for(;;){
      const {done,value}=await reader.read();
      if(done)break;
      count+=value.byteLength;
      if(count>manifest.bytes){await reader.cancel();throw Error('Archive exceeds the announced size.');}
      chunks.push(value);progress.value=count;
      notice.textContent='Downloading '+mib(count)+' of '+mib(manifest.bytes);
     }
    }finally{reader.releaseLock();}
    notice.textContent='Verifying map checksum…';
    const blob=new Blob(chunks,{type:'application/octet-stream'});
    await verify(blob,manifest);
    candidateKey=key(manifest.sha256);
    await cache.put(candidateKey,new Response(blob));
    await cache.put(key(),Response.json(manifest));
    candidateKey=undefined;
    const update=!!active;
    active={file:new File([blob],'region.pmtiles'),manifest,cached:false};
    await refreshControls();
    if(update)location.reload();
    else resolve(active);
   }catch(error){
    if(candidateKey)await cache.delete(candidateKey);
    notice.textContent=(error.message||'Map transfer failed.')+
      (active?' The verified installed map remains available.':' No map was installed.');
   }finally{
    progress.hidden=true;button.disabled=false;inProgress=false;
   }
  };
  button.disabled=false;
 });
}

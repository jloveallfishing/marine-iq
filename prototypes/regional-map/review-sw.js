const name='marinecast-regional-review-shell-v1';
self.addEventListener('install',event=>event.waitUntil(caches.open(name).then(cache=>cache.addAll([
 './','./index.html','./maplibre-gl.css','./maplibre-gl.js','./pmtiles.js','./review.js'
]))));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('fetch',event=>{
 const url=new URL(event.request.url);
 if(event.request.method!=='GET'||url.origin!==location.origin||
    !['/','/index.html','/maplibre-gl.css','/maplibre-gl.js','/pmtiles.js','/review.js'].includes(url.pathname))return;
 event.respondWith(caches.open(name).then(async cache=>(await cache.match(event.request))??fetch(event.request)));
});

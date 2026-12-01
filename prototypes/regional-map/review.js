import {installOverlays} from "./overlays.js";
const element=id=>document.getElementById(id);
const status=message=>element('status').textContent=message;
const start=performance.now();
const cameras={
  Delta:[[-121.62,38.047],13], Bay:[[-122.32,37.84],10.5],
  'Golden Gate':[[-122.478,37.819],13], Farallones:[[-123.009,37.7],12],
  Offshore:[[-123.55,37.65],9]
};
window.reviewMetrics={errors:[]};
const archiveUrl=new URL('./region.pmtiles',location.href);
const manifestUrl=new URL('./region.json',location.href);
const cache=await caches.open('marinecast-regional-review-v1');
const manifestResponse=await cache.match(manifestUrl)??await fetch(manifestUrl);
if(!manifestResponse.ok)throw Error('Regional manifest unavailable.');
const manifest=await manifestResponse.clone().json();
let response=await cache.match(archiveUrl);
const cached=!!response;
if(!response)response=await fetch(archiveUrl);
if(!response.ok)throw Error('Regional archive unavailable.');
const file=new File([await response.blob()],'region.pmtiles');
const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()));
if(file.size!==manifest.bytes||Array.from(digest).map(byte=>byte.toString(16).padStart(2,'0')).join('')!==manifest.sha256){
 await cache.delete(archiveUrl);
 throw Error('Regional archive checksum mismatch.');
}
if(!cached){
 // Browser storage is best effort. A verified archive stays usable for this session.
 try{
  await cache.put(archiveUrl,new Response(file,{headers:{'Content-Type':'application/octet-stream'}}));
  await cache.put(manifestUrl,manifestResponse);
 }catch{}
}
if(['protomaps','geofabrik'].includes(manifest.schema)){
 const data=element('dataset-credit');
 data.hidden=false;
 element('dataset-download').href=manifest.schema==='geofabrik'?'./regional-osm-derived.json':archiveUrl.href;
 if(manifest.schema==='geofabrik'){
  element('dataset-provider').textContent='Geofabrik';element('dataset-provider').href='https://download.geofabrik.de/north-america/us/california/norcal.html';
 }
}
window.reviewMetrics.packMs=performance.now()-start;
const source=new pmtiles.PMTiles(new pmtiles.FileSource(file));
const protocol=new pmtiles.Protocol();
protocol.add(source);
maplibregl.addProtocol('pmtiles',protocol.tile);
const palette={
 dark:{background:'#234658',land:'#415b50',water:'#366f88',shore:'#9ab7aa',bridge:'#eaa987'},
 light:{background:'#bcdfe8',land:'#e8ecde',water:'#91c8db',shore:'#5f8481',bridge:'#99573c'}
};
function style(theme) {
 const color=palette[theme];
 const osm=manifest.schema==='geofabrik';
 const regionalLayers=[
  ...(osm?[
   ['osm_land','fill',color.land],['osm_water','fill',color.water],['osm_waterways','line',color.water],['osm_coast','line',color.shore],
   ['osm_local_roads','line',theme==='light'?'#b3a891':'#9d937e'],
   ['osm_roads','line',theme==='light'?'#947f64':'#d0bc97']
  ]:[['land','fill',color.land],['islands','fill',color.land],['water','fill',color.water],['shore','line',color.shore]]),
  ['bridge','line',color.bridge],['names','circle','rgba(0,0,0,0)'],
  ...(osm?[['osm_names','circle','rgba(0,0,0,0)']]:[])
 ];
 if(manifest.schema==='protomaps'){
  const raw=[
   ['land','fill','earth',color.land],['water','fill','water',color.water],
   ['roads','line','roads',theme==='light'?'#9f9581':'#c0b5a0'],
   ['names','circle','places','rgba(0,0,0,0)']
  ];
  return {version:8,sources:{region:{type:'vector',url:'pmtiles://region.pmtiles'}},layers:[
   {id:'background',type:'background',paint:{'background-color':color.background}},
   ...raw.map(([id,type,sourceLayer,value])=>({id,type,source:'region','source-layer':sourceLayer,paint:{
    [type+'-color']:value,...(type==='line'?{'line-width':['interpolate',['linear'],['zoom'],9,.6,14,1.8]}:{})
   }}))
  ]};
 }
 return {version:8,sources:{region:{type:'vector',url:'pmtiles://region.pmtiles'}},layers:[
  {id:'background',type:'background',paint:{'background-color':color.background}},
  ...regionalLayers.map(([id,type,value])=>({
      id,type,source:'region','source-layer':id,paint:{
        [type+'-color']:value,...(type==='line'?{'line-width':id==='bridge'?2:1}:{})
      }
    }))
 ]};
}
let theme='dark',marker=null,picking=false;
const [west,south,east,north]=manifest.bounds;
const isInRegion=({lng,lat})=>lng>=west&&lng<=east&&lat>=south&&lat<=north;
const map=new maplibregl.Map({container:'map',style:style(theme),center:cameras.Delta[0],
 zoom:cameras.Delta[1],maxBounds:[[west,south],[east,north]],attributionControl:false,pitchWithRotate:false,dragRotate:false,maxZoom:17,pixelRatio:Math.min(window.devicePixelRatio||1,2)});
window.reviewMap=map;
map.addControl(new maplibregl.NavigationControl({showCompass:false}));
const labels=new Map();
function updateLabels() {
 if(!map.getLayer('names'))return;
 const width=map.getContainer().clientWidth,height=map.getContainer().clientHeight;
 const candidates=new Map();
 const names=['names','osm_names'].filter(id=>map.getLayer(id));
 const priority={city:1,town:2,waterway:2,island:2,marina:3,slipway:3,village:4};
 for(const feature of map.queryRenderedFeatures({layers:names})){
   const name=feature.properties['name:en']??feature.properties.name;
   if(feature.geometry.type!=='Point'||typeof name!=='string'||!name)continue;
   const rank=feature.layer.id==='names'?0:priority[feature.properties.category]??5;
   if(rank<3||map.getZoom()>=12){
    if(!candidates.has(name)||candidates.get(name).rank>rank)candidates.set(name,{coordinates:feature.geometry.coordinates,rank});
   }
 }
 const rows=[];
 for(const [name,{coordinates}] of [...candidates].sort((a,b)=>a[1].rank-b[1].rank||a[0].localeCompare(b[0]))){
  const point=map.project(coordinates),half=name.length*3.6+7;
   const box=[point.x-half,point.y-15,point.x+half,point.y+15];
   if(box[0]<0||box[2]>width||box[1]<0||box[3]>height||
      rows.some(({bounds:[a,b,c,d]})=>box[0]<=c&&box[2]>=a&&box[1]<=d&&box[3]>=b))continue;
   rows.push({name,coordinates,bounds:box});
 }
 const keep=new Set(rows.map(row=>row.name));
 for(const [name,label] of labels)if(!keep.has(name)){label.remove();labels.delete(name);}
 for(const {name,coordinates} of rows)if(!labels.has(name)){
   const label=document.createElement('span');
   label.className='public-label';label.textContent=name;
   labels.set(name,new maplibregl.Marker({element:label}).setLngLat(coordinates).addTo(map));
 }
}
map.on('idle',updateLabels);
map.once('load',()=>installOverlays(map,{element,cameras,picking:()=>picking}));
map.once('idle',()=>{
 window.reviewMetrics.readyMs=performance.now()-start;
 status((cached?'Local copy':'Verified download')+' · '+(file.size/1048576).toFixed(2)+' MiB');
});
map.on('error',event=>{
 window.reviewMetrics.errors.push(event.error?.message??'Unknown map error');
 status('Map rendering or data error.');
});
element('camera').onchange=()=>{
 const [center,zoom]=cameras[element('camera').value];
 map.jumpTo({center,zoom});
};
element('theme').onclick=()=>{
 theme=theme==='dark'?'light':'dark';
 const layers=style(theme).layers;
 for(const layer of layers)for(const [name,value] of Object.entries(layer.paint))map.setPaintProperty(layer.id,name,value);
 document.body.classList.toggle('light',theme==='light');
 element('theme').textContent=theme==='dark'?'Light map':'Dark map';
};
function setPicking(value){
 picking=value;
 element('center').hidden=!value;
 element('save').hidden=!value;
 element('pick').textContent=value?'Cancel selection':'Select location';
}
element('pick').onclick=()=>setPicking(!picking);
function selectPoint(point) {
 if(!marker)marker=new maplibregl.Marker().setLngLat(point).addTo(map);
 else marker.setLngLat(point);
 element('selection').textContent='Local selection · '+point.lat.toFixed(5)+', '+point.lng.toFixed(5);
}
try{
 const saved=JSON.parse(localStorage.getItem('marinecastRegionalReviewPin'));
 if(saved&&Number.isFinite(saved.lat)&&Number.isFinite(saved.lng))selectPoint(saved);
}catch{}
function savePoint(point) {
 selectPoint(point);
 try{localStorage.setItem('marinecastRegionalReviewPin',JSON.stringify({lng:point.lng,lat:point.lat}));}
 catch{element('selection').append(' · kept in this session.');}
}
element('save').onclick=()=>{
 savePoint(map.getCenter());
 setPicking(false);
};
element('gps').onclick=()=>{
 if(!navigator.geolocation){element('selection').textContent='GPS unavailable.';return;}
 navigator.geolocation.getCurrentPosition(({coords})=>{
  const point={lng:coords.longitude,lat:coords.latitude};
  if(!isInRegion(point)){element('selection').textContent='GPS location is outside this downloaded region.';return;}
  savePoint(point);
  map.jumpTo({center:[point.lng,point.lat]});
  setPicking(false);
 },()=>{element('selection').textContent='GPS unavailable or permission denied.';},
 {enableHighAccuracy:false,timeout:10000,maximumAge:30000});
};
navigator.serviceWorker?.register('./review-sw.js').catch(()=>{});

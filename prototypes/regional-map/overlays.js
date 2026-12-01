const catalog=window.MarinePublicWeather;
const empty={type:'FeatureCollection',features:[]};
const cacheKey='marinecastRegionalWind';
const hours=3600_000;
function reading(series,now) {
 const sample=series?.values?.find(({validTime})=>{
  const [begin,duration]=String(validTime).split('/');
  const match=/^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$/.exec(duration);
  if(!match)return false;
  const start=Date.parse(begin);
  const millis=(Number(match[1]??0)*86400+Number(match[2]??0)*3600+
    Number(match[3]??0)*60+Number(match[4]??0))*1000;
  return now>=start&&now<start+millis;
 });
 if(!Number.isFinite(sample?.value)||sample.value<0)return null;
 const factor={'wmoUnit:km_h-1':.621371,'wmoUnit:m_s-1':2.236936,'wmoUnit:kt':1.150779,
   'wmoUnit:mi_h-1':1}[series.uom];
 return factor?Math.round(sample.value*factor):null;
}
const stamp=value=>new Intl.DateTimeFormat('en-US',{
 timeZone:'America/Los_Angeles',dateStyle:'short',timeStyle:'short'
}).format(value)+' PT';
function readCache() {
 try{return JSON.parse(localStorage.getItem(cacheKey))??{};}catch{return {};}
}
function saveCache(data,now) {
 try {
  const newest=Object.entries(data).filter(([,row])=>row?.saved<=now&&now-row.saved<48*hours)
    .sort((a,b)=>b[1].saved-a[1].saved).slice(0,48);
  localStorage.setItem(cacheKey,JSON.stringify(Object.fromEntries(newest)));
 }catch{}
}
export function installOverlays(map,{element,cameras,picking}) {
 const weather=element('weather'),status=element('weather-status'),zone=element('zone');
 const collection={type:'FeatureCollection',features:catalog.marineZones()};
 map.addSource('regional-wind',{type:'geojson',data:empty});
 map.addLayer({id:'regional-wind',type:'fill',source:'regional-wind',paint:{
  'fill-color':['interpolate',['linear'],['get','mph'],0,'#4cb7b5',15,'#56a851',25,'#e7bb47',40,'#bc4c4a'],
  'fill-opacity':.5
 }});
 const link=element('zone-link');
 for(const {properties:{id}} of collection.features)zone.add(new Option(id,id));
 function ensureZones(){
  if(map.getSource('regional-zones'))return;
  map.addSource('regional-zones',{type:'geojson',data:collection});
  map.addLayer({id:'regional-zone-fill',type:'fill',source:'regional-zones',paint:{'fill-color':'#b99439','fill-opacity':0}});
  map.addLayer({id:'regional-zone-lines',type:'line',source:'regional-zones',
    paint:{'line-color':'#cba955','line-width':2,'line-dasharray':[2,2]},layout:{visibility:'none'}});
  map.on('click','regional-zone-fill',event=>{
   if(!picking()&&zone.value&&event.features?.[0])selectZone(event.features[0].properties.id);
  });
 }
 function selectZone(id){
  if(!collection.features.some(row=>row.properties.id===id))return;
  zone.value=id;
  link.href=['PZZ825','PZZ830'].includes(id)?catalog.offshoreSource:
    'https://api.weather.gov/zones/marine/'+id+'/forecast';
  link.hidden=false;
  map.setPaintProperty('regional-zone-fill','fill-opacity',['case',['==',['get','id'],id],.22,0]);
 }
 zone.onchange=()=>{
  if(zone.value){ensureZones();selectZone(zone.value);}
  else{
   link.hidden=true;
   if(!map.getSource('regional-zones'))return;
   map.setPaintProperty('regional-zone-fill','fill-opacity',0);
  }
  map.setLayoutProperty('regional-zone-lines','visibility',zone.value?'visible':'none');
 };
 let generation=0, pending;
 async function render() {
  pending?.abort();
  const controller=new AbortController();
  pending=controller;
  const generationAtStart=++generation;
  const kind=weather.value;
  map.getSource('regional-wind').setData(empty);
  if(!kind){status.textContent='';return;}
  // Use a fixed public camera, never the current viewport or selected/GPS point.
  const [[lon,lat]]=cameras[element('camera').value];
  const cells=catalog.viewportCells({west:lon-.18,east:lon+.18,south:lat-.13,north:lat+.13})
    .filter((cell,index,all)=>all.findIndex(other=>other.path===cell.path)===index)
    .sort((a,b)=>Math.hypot(a.lon-lon,a.lat-lat)-Math.hypot(b.lon-lon,b.lat-lat)).slice(0,12);
  const now=Date.now(),cache=readCache();
  status.textContent='Loading public NWS grid readings…';
  const rows=await Promise.all(cells.map(async cell=>{
   if(navigator.onLine){
    try{
     const response=await fetch(catalog.gridUrl({cell}),{signal:controller.signal});
     if(!response.ok)throw Error('NWS request failed.');
     const {properties}=await response.json();
     const row={wind:reading(properties.windSpeed,now),gust:reading(properties.windGust,now),
       issued:Date.parse(properties.updateTime),saved:now};
     if(!Number.isFinite(row.issued)||row.issued>now||now-row.issued>24*hours)throw Error('NWS source update time unavailable or outdated.');
     cache[cell.path]=row;
     return {cell,row,cached:false};
    }catch{}
   }
   const row=cache[cell.path];
   if(row&&Number.isFinite(row.issued)&&row.saved<=now&&now-row.saved<48*hours)return {cell,row,cached:true};
   return null;
  }));
  if(generationAtStart!==generation)return;
  saveCache(cache,now);
  const samples=rows.filter(item=>Number.isFinite(item?.row[kind]));
  map.getSource('regional-wind').setData({type:'FeatureCollection',features:samples.map(({cell,row,cached})=>({
   type:'Feature',geometry:{type:'MultiPolygon',coordinates:cell.polygons},
   properties:{name:cell.name,mph:row[kind],issued:row.issued,saved:row.saved,cached}
  }))});
  status.textContent=samples.length?
   samples.length+' published cells · '+(samples.some(item=>item.cached)?'Cached readings shown. They may be outdated.':'NWS forecast · MPH'):
   'No supported readings for this public view.';
 }
 weather.onchange=()=>void render();
 element('camera').addEventListener('change',()=>void render());
 window.addEventListener('offline',()=>void render());
 window.addEventListener('online',()=>void render());
 map.on('click','regional-wind',event=>{
  if(picking()||zone.value||!event.features?.length)return;
  const {name,mph,issued,saved,cached}=event.features[0].properties;
  status.textContent=name+' · '+mph+' mph · source '+stamp(issued)+(cached?' · saved '+stamp(saved)+', may be outdated':'');
 });
}

import {createHash} from 'node:crypto';
import {cpSync, mkdirSync, readFileSync, readdirSync, writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {gzipSync} from 'node:zlib';
import geojsonvt from 'geojson-vt';
import vtpbf from 'vt-pbf';
import {zxyToTileId} from 'pmtiles';

const here=fileURLToPath(new URL('.',import.meta.url));
const root=resolve(here,'../..');
const destination=process.argv[2];
if(!destination)throw Error('Pass an empty output directory.');
mkdirSync(destination,{recursive:true});
if(readdirSync(destination).length)throw Error('Choose an empty output directory.');
const read=name=>readFileSync(resolve(root,name),'utf8');
const feature=(type,coordinates,properties={})=>({type:'Feature',geometry:{type,coordinates},properties});
const polygon = rings => feature('Polygon',rings.map(decode));
function decode(path) {
  let i=0, lon=0, lat=0;
  function delta() {
    let value=0;
    for(let shift=0;i<path.length&&shift<=25;shift+=5){
      const n=path.charCodeAt(i++)-63;
      if(n<0||n>63)break;
      value|=(n&31)<<shift;
      if(n<32)return (value>>>1)^-(value&1);
    }
    throw Error('Invalid geographic path');
  }
  const result=[];
  while(i<path.length){lon+=delta();lat+=delta();result.push([lon/1e5,lat/1e5]);}
  return result;
}

const land=JSON.parse(read('marine-tiles.js').match(/const land = (\[.+\]);/)[1]);
const detail=JSON.parse(read('marine-map-detail.json'));
const context=JSON.parse(read('marine-map-context.json'));
const names=[
  ['Golden Gate Bridge',-122.478,37.819],['San Pablo Bay',-122.38,38.06],
  ['South San Francisco Bay',-122.181,37.625],['Suisun Bay',-122.03,38.08],
  ['Franks Tract',-121.61,38.047],['Mokelumne confluence',-121.57,38.09],
  ['Farallon Islands',-123.009,37.7],['Point Sur',-121.902,36.306]
];
const layers={
  land:land.map(geometry=>({type:'Feature',geometry,properties:{}})),
  islands:context.farallon.map(polygon).filter(f=>f.geometry.coordinates.flat().every(([x,y])=>
    y>37.62002&&y<37.83998&&x>-123.24998&&x<-122.86002)),
  water:detail.water.map(polygon),
  shore:detail.shore.map(path=>feature('LineString',decode(path))),
  bridge:context.bridges.map(path=>feature('LineString',decode(path))),
  names:[...names.map(([name,x,y])=>feature('Point',[x,y],{name})),
    ...detail.facility.map(({coordinates,name,publicLaunch})=>feature('Point',coordinates,{name,publicLaunch:!!publicLaunch}))]
};

const osm = process.argv[3] ? JSON.parse(readFileSync(process.argv[3],'utf8')) : null;
if(osm){
 const expected=['osm_water','osm_waterways','osm_coast','osm_roads','osm_local_roads','osm_names','osm_land'];
 if(osm.license!=='ODbL-1.0'||!/^norcal-\d{6}\.osm\.pbf$/.test(osm.source)||!/^[a-f0-9]{64}$/.test(osm.sha256)||
    !expected.every(layer=>Array.isArray(osm.layers?.[layer])&&osm.layers[layer].length))throw Error('Invalid extract.');
 // Use one continuous land mask in the detailed build. The overview source
 // and small NOAA rectangles are only for the supplemental fallback build.
 delete layers.land;
 delete layers.islands;
 delete layers.water;
 delete layers.shore;
 Object.assign(layers,osm.layers);
}
const maxZoom=osm?15:14;
const regions={
 full:{label:'Bay, Delta and offshore',bounds:[-124.85,36.15,-121.15,38.60]},
 'bay-delta':{label:'San Francisco Bay and Delta',bounds:[-122.75,37.35,-121.15,38.60]},
 coast:{label:'Golden Gate, coast and offshore',bounds:[-124.85,36.15,-121.65,38.56]}
};
const regionId=process.argv[4]??'full';
if(!Object.hasOwn(regions,regionId))throw Error('Unknown predefined map region.');
const {bounds,label:regionLabel}=regions[regionId];
const x=(lon,z)=>Math.floor((lon+180)/360*2**z);
const y=(lat,z)=>Math.floor((1-Math.asinh(Math.tan(lat*Math.PI/180))/Math.PI)/2*2**z);
const fragments=new Map();
const featureCounts=Object.fromEntries(Object.entries(layers).map(([key,features])=>[key,features.length]));
for(const key of Object.keys(layers)){
 const index=geojsonvt({type:'FeatureCollection',features:layers[key]},
   {maxZoom,tolerance:1,indexMaxZoom:5,buffer:64});
 const minZoom={osm_local_roads:12,osm_roads:8,osm_waterways:9,osm_names:8}[key]??0;
 for(let z=minZoom;z<=maxZoom;z++){
  for(let tx=x(bounds[0],z);tx<=x(bounds[2],z);tx++){
   for(let ty=y(bounds[3],z);ty<=y(bounds[1],z);ty++){
    const tile=index.getTile(z,tx,ty);
    if(tile?.features.length){
     const id=zxyToTileId(z,tx,ty);
     const part=vtpbf.fromGeojsonVt({[key]:tile});
     if(fragments.has(id))fragments.get(id).push(part);
     else fragments.set(id,[part]);
    }
    if(z===maxZoom)delete index.tiles[((1<<z)*ty+tx)*32+z];
   }
  }
 }
 // MVT stores layers as a repeated protobuf field. Concatenating layer
 // messages preserves their full detail while freeing each spatial index.
 delete layers[key];
 if(osm)delete osm.layers[key];
 console.log('Tiled',key,featureCounts[key]);
}
const tiles=Array.from(fragments,([id,parts])=>({id,bytes:gzipSync(Buffer.concat(parts))}));
fragments.clear();
tiles.sort((a,b)=>a.id-b.id);

function directory(records) {
  const bytes=[];
  function add(value){
    while(value>=128){bytes.push(value%128+128);value=Math.floor(value/128);}
    bytes.push(value);
  }
  add(records.length);
  let last=0;
  for(const row of records){add(row.id-last);last=row.id;}
  for(const row of records)add(row.count);
  for(const row of records)add(row.size);
  for(const row of records)add(row.offset+1);
  return gzipSync(Buffer.from(bytes));
}
let offset=0;
const records=tiles.map(tile=>{
  const row={id:tile.id,count:1,size:tile.bytes.length,offset};
  offset+=row.size;
  return row;
});
let leaves=[];
let rootDir=directory(records);
if(rootDir.length>16000){
  const rootRecords=[];
  let leafOffset=0;
  for(let i=0;i<records.length;i+=512){
    const leaf=directory(records.slice(i,i+512));
    rootRecords.push({id:records[i].id,count:0,size:leaf.length,offset:leafOffset});
    leafOffset+=leaf.length;
    leaves.push(leaf);
  }
  rootDir=directory(rootRecords);
}
if(rootDir.length>16000)throw Error('Root directory exceeds PMTiles v3 limit.');
const leafBytes=Buffer.concat(leaves);
const meta=gzipSync(JSON.stringify({name:'MarineCast Bay, Delta and offshore development pack',
  vector_layers:Object.keys(featureCounts).map(id=>({id,fields:id==='names'?{name:'String'}:{}}))}));
const header=Buffer.alloc(127);
header.write('PMTiles'); header[7]=3;
const metadataOffset=127+rootDir.length, leafOffset=metadataOffset+meta.length;
for(const [index,value] of Object.entries({
  8:127,16:rootDir.length,24:metadataOffset,32:meta.length,40:leafOffset,48:leafBytes.length,
  56:leafOffset+leafBytes.length,64:offset,72:tiles.length,80:tiles.length,88:tiles.length
}))header.writeBigUInt64LE(BigInt(value),Number(index));
header.set([1,2,2,1,0,maxZoom],96);
bounds.forEach((n,i)=>header.writeInt32LE(Math.round(n*1e7),102+4*i));
header[118]=9;header.writeInt32LE(-122.25e7,119);header.writeInt32LE(37.9e7,123);
const archive=Buffer.concat([header,rootDir,meta,leafBytes,...tiles.map(t=>t.bytes)]);
const sha256=createHash('sha256').update(archive).digest('hex');
writeFileSync(resolve(destination,'region.pmtiles'),archive);
writeFileSync(resolve(destination,'region.json'),JSON.stringify({sha256,bytes:archive.length,tiles:tiles.length,bounds,regionId,regionLabel,...(osm?{schema:'geofabrik',osmPbf:osm.source,osmPbfSha256:osm.sha256,license:osm.license,maxZoom}:{}),features:
  featureCounts},null,2)+'\n');
for(const name of ['index.html','review.js','review-sw.js','overlays.js','pack-storage.js','LICENSE-PMTiles.txt'])cpSync(resolve(here,name),resolve(destination,name));
for(const [source,name] of [
  ['maplibre-gl/dist/maplibre-gl.js','maplibre-gl.js'],
  ['maplibre-gl/dist/maplibre-gl.css','maplibre-gl.css'],
  ['maplibre-gl/LICENSE.txt','LICENSE-MapLibre.txt'],
  ['pmtiles/dist/pmtiles.js','pmtiles.js']
])cpSync(resolve(here,'node_modules',source),resolve(destination,name));
for(const name of ['marine-public-weather.js','marine-map-osm-bridge.json','map-data.html','ODbL-1.0.txt','marine-map-osm-bridge.json.sha256'])
  cpSync(resolve(root,name),resolve(destination,name));
if(osm)cpSync(process.argv[3],resolve(destination,'regional-osm-derived.json'));
const notices=resolve(destination,'notices');
mkdirSync(notices);
const lock=JSON.parse(readFileSync(resolve(here,'package-lock.json'),'utf8'));
const inventory=[];
const providedNotices={
 'node_modules/murmurhash-js':'LICENSE-murmurhash-js.txt',
 'node_modules/pmtiles':'LICENSE-PMTiles.txt'
};
for(const [key,value] of Object.entries(lock.packages)){
 if(!key)continue;
 const directory=resolve(here,key);
 const provided=providedNotices[key];
 if(provided)cpSync(resolve(here,provided),resolve(notices,provided));
 const files=readdirSync(directory).filter(name=>/^(license|copying|notice)(\.|$)/i.test(name));
 const id=key.replaceAll('/','_');
 for(const name of files)cpSync(resolve(directory,name),resolve(notices,id+'-'+name));
 inventory.push({package:key,version:value.version,license:value.license??null,files:[...files.map(name=>id+'-'+name),...(provided?[provided]:[])]});
}
writeFileSync(resolve(notices,'inventory.json'),JSON.stringify(inventory,null,2)+'\n');
console.log(archive.length,sha256,tiles.length);

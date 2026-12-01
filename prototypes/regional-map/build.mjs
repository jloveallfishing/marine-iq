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

const maxZoom=14;
const bounds=[-124.85,36.15,-121.15,38.60];
const indexes=Object.fromEntries(Object.entries(layers).map(([name,features])=>[
  name,geojsonvt({type:'FeatureCollection',features},{maxZoom,tolerance:1,indexMaxZoom:5,buffer:64})
]));
const x=(lon,z)=>Math.floor((lon+180)/360*2**z);
const y=(lat,z)=>Math.floor((1-Math.asinh(Math.tan(lat*Math.PI/180))/Math.PI)/2*2**z);
const tiles=[];
for(let z=0;z<=maxZoom;z++){
  for(let tx=x(bounds[0],z);tx<=x(bounds[2],z);tx++){
    for(let ty=y(bounds[3],z);ty<=y(bounds[1],z);ty++){
      const values={};
      for(const [key,index] of Object.entries(indexes)){
        const tile=index.getTile(z,tx,ty);
        if(tile?.features.length)values[key]=tile;
      }
      if(Object.keys(values).length)tiles.push({id:zxyToTileId(z,tx,ty),bytes:gzipSync(vtpbf.fromGeojsonVt(values))});
    }
  }
}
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
  vector_layers:Object.keys(layers).map(id=>({id,fields:id==='names'?{name:'String'}:{}}))}));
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
writeFileSync(resolve(destination,'region.json'),JSON.stringify({sha256,bytes:archive.length,tiles:tiles.length,bounds,features:
  Object.fromEntries(Object.entries(layers).map(([key,value])=>[key,value.length]))},null,2)+'\n');
for(const name of ['index.html','review.js','review-sw.js','overlays.js','LICENSE-PMTiles.txt'])cpSync(resolve(here,name),resolve(destination,name));
for(const [source,name] of [
  ['maplibre-gl/dist/maplibre-gl.js','maplibre-gl.js'],
  ['maplibre-gl/dist/maplibre-gl.css','maplibre-gl.css'],
  ['maplibre-gl/LICENSE.txt','LICENSE-MapLibre.txt'],
  ['pmtiles/dist/pmtiles.js','pmtiles.js']
])cpSync(resolve(here,'node_modules',source),resolve(destination,name));
for(const name of ['marine-public-weather.js','marine-map-osm-bridge.json','map-data.html','ODbL-1.0.txt','marine-map-osm-bridge.json.sha256'])
  cpSync(resolve(root,name),resolve(destination,name));
console.log(archive.length,sha256,tiles.length);

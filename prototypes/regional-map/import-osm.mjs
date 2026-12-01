// Stage an independently acquired, licensed Protomaps regional cutout without requests.
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {copyFile, open, readFile, stat, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {PMTiles, TileType} from 'pmtiles';

const [directory,input,provenance]=process.argv.slice(2);
if(!directory||!input||!provenance)throw Error('Usage: node import-osm.mjs STAGED_REVIEW REGIONAL_PMTILES PROVENANCE_JSON');
const manifest=JSON.parse(await readFile(provenance,'utf8'));
if(manifest.license!=='ODbL-1.0'||!/^https:\/\/build\.protomaps\.com\/\d{8}\.pmtiles$/.test(manifest.source)||
   !/^[a-f0-9]{64}$/.test(manifest.sha256??''))throw Error('Require a dated Protomaps release, ODbL and source SHA-256.');
const target=resolve(directory,'region.pmtiles');
if(resolve(input)===target)throw Error('Keep the input archive separate from the staged output.');
const sha=createHash('sha256');
for await(const bytes of createReadStream(input))sha.update(bytes);
if(sha.digest('hex')!==manifest.sha256)throw Error('Archive does not match provenance.');
const file=await open(input);
let header,metadata;
try{
 const archive=new PMTiles({
  getKey:()=>input,
  async getBytes(offset,length){
   const buf=new Uint8Array(length);
   const {bytesRead}=await file.read(buf,0,length,offset);
   return {data:buf.buffer.slice(0,bytesRead)};
  }
 });
 header=await archive.getHeader();
 metadata=await archive.getMetadata();
 if(header.tileType!==TileType.Mvt||header.maxZoom<14)throw Error('Expected high-detail vector coverage.');
 const layers=new Set(metadata?.vector_layers?.map(row=>row.id));
 if(!['earth','water','roads','places'].every(layer=>layers.has(layer)))throw Error('Unexpected Protomaps schema.');
 for(const [lon,lat] of [[-121.6501,38.112],[-122.4,37.928],[-122.478,37.819],[-123.009,37.7]]){
  const z=14;
  const x=Math.floor((lon+180)/360*2**z),y=Math.floor((1-Math.asinh(Math.tan(lat*Math.PI/180))/Math.PI)/2*2**z);
  if(!await archive.getZxy(z,x,y))throw Error('Missing public comparison tile at '+lon+','+lat);
 }
}finally{await file.close();}
await copyFile(input,target);
const bytes=(await stat(input)).size;
await writeFile(resolve(directory,'region.json'),JSON.stringify({
 ...manifest,bytes,schema:'protomaps',maxZoom:header.maxZoom,bounds:[header.minLon,header.minLat,header.maxLon,header.maxLat]
},null,2)+'\n');
console.log('Staged',bytes,'bytes from',manifest.source);

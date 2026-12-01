import argparse
import json,re,time
from urllib.request import urlopen, Request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
parser=argparse.ArgumentParser(description='Fetch official NWS polygons for fixed public MarineCast references.')
parser.add_argument('output',type=Path,help='Write candidate catalog JSON here for manual review')
args=parser.parse_args()
root='https://api.weather.gov'
repo=Path(__file__).resolve().parents[1]
presets=json.loads(re.search(r'spots=(\[\[.*?\]\]);const tz',(Path(__file__).resolve().parents[1]/'index.html').read_text())[1].replace("'",'"'))
extra=[
 ('Pacifica coast',37.62,-122.55),('Pigeon Point coast',37.18,-122.43),
 ('Monterey Bay',36.82,-121.99),('Monterey Peninsula coast',36.65,-122.01),
 ('San Mateo offshore waters',37.65,-123.05),('Monterey offshore waters',36.8,-123.1),
 ('Point Reyes coastal waters',38.01,-123.03),('Point Reyes offshore waters',38.05,-123.47),
 ('San Francisco Bar',37.761,-122.62),('Sausalito waterfront',37.855,-122.475),
 ('Oakland waterfront',37.798,-122.306),('South San Francisco Bay',37.625,-122.181),
 ('San Mateo Bridge',37.594,-122.248),('Mare Island Strait',38.10,-122.26),
 ('Brannan Island',38.111,-121.69),('Pittsburg waterfront',38.039,-121.881),
 ('Stockton channel',37.965,-121.40),('Discovery Bay',37.915,-121.61),
 ('Walnut Grove',38.24,-121.52),('Bodega Bay',38.31,-123.052),
 ('Half Moon Bay',37.5,-122.5),('Santa Cruz coast',36.94,-122.049),
 ('Moss Landing',36.795,-121.83),('Central Bay north',37.9,-122.46),
 ('Central Bay south',37.78,-122.36),('Treasure Island',37.817,-122.37),
 ('San Pablo Bay west',38.025,-122.485),('San Pablo Bay north',38.09,-122.44)
]
# Fixed public Point Sur area samples spanning the close-zoom regression.
extra += [('Point Sur coastal reference',36.5,-122.1),
          ('Point Sur coastal north reference',36.523,-122.1),
          ('Point Sur coastal south reference',36.477,-122.1),
          ('Point Sur coastal east reference',36.5,-122.074),
          ('Point Sur coastal west reference',36.5,-122.126)]
extra += json.loads((repo / "tests/public-weather-probes.json").read_text())
extra += [['Richmond', 37.928, -122.4], ['Central Bay gap probe', 37.84, -122.41], ['South Bay gap probe', 37.53, -122.15], ['San Pablo Bay gap probe', 38.015, -122.36], ['Rio Vista', 38.155, -121.69], ['Delta central probe', 38.035, -121.59], ['Delta eastern probe', 38.065, -121.44], ['Pacifica', 37.62, -122.55], ['Coastal waters probe', 37.33, -122.59], ['Bodega north probe', 38.52, -123.31], ['San Mateo offshore', 37.65, -123.05], ['Offshore gap probe', 37.4, -123.3], ['Far offshore probe', 37.5, -124.25]]

def get(url):
 for _ in range(3):
  try:
   req=Request(url,headers={'User-Agent':'MarineCast public forecast catalog (JLoveallFishing; marine-iq)'})
   with urlopen(req,timeout=14) as r:return json.load(r)
  except Exception as e:last=e;time.sleep(.5)
 raise last
def point(row):
 name,lat,lon,*_=row
 result=get(f'{root}/points/{lat},{lon}')['properties']
 grid=(result.get('forecastGridData') or '').removeprefix(root)
 assert not grid or re.fullmatch(r'/gridpoints/[A-Z]{3}/\d+,\d+',grid)
 zones=[result[k] for k in ('forecastZone','county') if result.get(k)]
 return name,lat,lon,grid,zones
def geometry(url):
 shape=get(url)['geometry']
 if not shape or shape['type'] not in ('Polygon','MultiPolygon'):raise ValueError(f'Missing polygon {url}')
 return shape['coordinates'] if shape['type']=='MultiPolygon' else [shape['coordinates']]
with ThreadPoolExecutor(max_workers=3) as pool:
 rows=list(pool.map(point,presets+extra))
 grids={row[3] for row in rows if row[3]}
 grid_data=dict(zip(sorted(grids),pool.map(geometry,[root+x for x in sorted(grids)])))
 zone_urls=sorted({z for row in rows for z in row[4]} |
                  {f'{root}/zones/forecast/{zone}' for zone in ('PZZ825','PZZ830')})
 zone_data=dict(zip(zone_urls,pool.map(geometry,zone_urls)))
# Preserve official polygons at published precision. Do not send a zone polygon to a provider.
data={'cells':[[name,lat,lon,grid,grid_data[grid],[z.rsplit('/',1)[-1] for z in zs if '/forecast/' in z]] for name,lat,lon,grid,zs in rows if grid],
      'zones':{z.rsplit('/',1)[-1]:zone_data[z] for z in zone_urls}}
args.output.write_text(json.dumps(data,indent=2)+'\n')
print('Validated',len(rows),'public points,',len(grids),'grid polygons,',len(zone_urls),'alert zones')

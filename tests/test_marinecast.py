from datetime import datetime
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import socket
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-07-15"
PUBLIC_CATALOG = json.loads((ROOT / "marine-public-weather.js").read_text().split(
    "const catalog = ",1)[1].split(";\n  const origin",1)[0])
PUBLIC_CELLS = {row[3]:row[4] for row in PUBLIC_CATALOG["cells"]}
STATION = {"id": "TEST", "name": "Test station", "lat": 37.928, "lng": -122.4}
SLOW_PROVIDER = r"""
    const originalFetch = window.fetch;
    window.fetch = async (url, ...options) => {
        if (window.slowMapProvider !== false &&
            /api.weather.gov\/(points|gridpoints)\//.test(String(url))) {
            await new Promise(resolve => setTimeout(resolve, 180));
        }
        return originalFetch(url, ...options);
    };
"""


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/offline-check" or getattr(self.server, "offline_app", False):
            # Simulate a failed origin connection in the worker itself.
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        legacy = getattr(self.server, "legacy_shell", False)
        stale_navigation = getattr(self.server, "stale_navigation", False)
        route = urlparse(self.path).path
        legacy_assets = {"/": "index.html", "/index.html": "index.html", "/sw.js": "sw.js",
                         "/marine-rules.js": "marine-rules.js", "/fishing-rules.json": "fishing-rules.json",
                         "/release.json": "release.json"}
        mixed = getattr(self.server, "mixed_rules_release", False)
        stale_worker = getattr(self.server, "stale_worker", False)
        stale_marker = getattr(self.server, "stale_marker", False) and route == "/release.json"
        if stale_marker or (stale_worker and self.path == "/sw.js") or (legacy and route in legacy_assets) or (stale_navigation and route == "/") or (
            mixed and self.path == "/fishing-rules.json?v=3450"
        ):
            file = ROOT / legacy_assets[route]
            content = (file.read_bytes().replace(b"3.4.5", b"3.3.2")
                       .replace(b"marine-iq-v3452", b"marine-iq-v3320").replace(b"v=3440", b"v=3320").replace(b"v=3450", b"v=3320"))
            content_type = {".js": "text/javascript", ".json": "application/json", ".html": "text/html"}
            self.send_response(200)
            self.send_header("Content-Type", content_type[file.suffix])
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


class MarineCastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        vendor = Path(__file__).resolve().parents[1] / "vendor" / "leaflet"
        cls.leaflet = {name: ((vendor / name).read_bytes(), content_type)
                       for name, content_type in (("leaflet.js", "text/javascript"), ("leaflet.css", "text/css"))}
        handler = functools.partial(Handler, directory=str(ROOT))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        engine = getattr(cls.playwright, os.environ.get("MARINECAST_BROWSER", "chromium"))
        cls.browser = engine.launch(executable_path=os.environ.get("MARINECAST_BROWSER_PATH"),
                                    channel=os.environ.get("MARINECAST_BROWSER_CHANNEL") or None)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(
            **self.playwright.devices["iPhone 13"], reduced_motion="reduce", service_workers="block"
        )
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.requests = []
        self.event_only = False
        self.current_bearing = 90
        self.map_response_status = 200
        self.rate_limit_points = False
        self.show_tiles = False
        self.failed_tile_zoom = None
        self.page.route("https://**/*", self.mock_provider)

    def mock_provider(self, route):
        url = urlparse(route.request.url)
        params = parse_qs(url.query)
        host, path = url.hostname, url.path
        self.requests.append((host, path, params))
        if route.request.resource_type == "image" and host in {
            "www.fws.gov", "www.fisheries.noaa.gov", "thumb.wikimedia.org", "upload.wikimedia.org"
        }:
            return route.fulfill(body=(ROOT / "icon-192.png").read_bytes(), content_type="image/png")
        if host == "unpkg.com":
            asset = self.leaflet.get(Path(path).name)
            if asset:
                return route.fulfill(body=asset[0], content_type=asset[1], headers={"Access-Control-Allow-Origin": "*"})
            return route.abort()
        if host == "tile.openstreetmap.org":
            if self.show_tiles and not path.startswith(f"/{self.failed_tile_zoom}/"):
                return route.fulfill(body=(ROOT / "icon-192.png").read_bytes(), content_type="image/png",
                                     headers={"Cache-Control": "public, max-age=604800"})
            return route.abort()
        if host == "api.weather.gov" and path in PUBLIC_CELLS:
            if self.rate_limit_points:
                return route.fulfill(status=429,headers={
                    "Retry-After":"120","Access-Control-Expose-Headers":"Retry-After"},json={})
            if self.map_response_status != 200:
                return route.fulfill(status=self.map_response_status,json={})
            def field(unit, first, second):
                return {"uom": unit, "values": [
                    {"validTime": DAY + "T07:00:00Z/PT1H", "value": first},
                    {"validTime": DAY + "T08:00:00Z/PT1H", "value": second},
                    {"validTime": "2026-07-16T07:00:00Z/PT1H", "value": first},
                ]}
            payload = {"properties": {
                "windSpeed": field("wmoUnit:km_h-1", 20, None),
                "windDirection": field("wmoUnit:degree_(angle)", 90, None),
                "windGust": field("wmoUnit:km_h-1", None, 40),
            }}
            polygons=PUBLIC_CELLS[path]
            payload["geometry"]={"type":"Polygon","coordinates":polygons[0]} if len(polygons)==1 else {
                "type":"MultiPolygon","coordinates":polygons}
            return route.fulfill(json=payload)
        if host == "api.tidesandcurrents.noaa.gov" and params.get("type") in (["currentpredictions"], ["tidepredictions"]):
            return route.fulfill(json={"stations": [STATION]})
        if host == "api.tidesandcurrents.noaa.gov" and params.get("product") == ["currents_predictions"]:
            if self.event_only:
                return route.fulfill(json={"current_predictions": {"cp": [
                    {"Time": DAY + " 07:54", "Velocity_Major": 2, "meanFloodDir": 90, "Type": "flood"},
                    {"Time": DAY + " 12:05", "Velocity_Major": 0, "Type": "slack"},
                ]}})
            return route.fulfill(json={"current_predictions": {"cp": [
                {"Time": DAY + " 07:00:00", "Velocity_Major": 2, "meanFloodDir": self.current_bearing},
                {"Time": DAY + " 08:00:00", "Velocity_Major": -1, "meanEbbDir": 270},
            ]}})
        if host == "api.tidesandcurrents.noaa.gov" and params.get("product") == ["predictions"]:
            return route.fulfill(json={"predictions": [{"t": DAY + " 07:00", "v": "1.4"}]})
        if host == "api.weather.gov" and path == "/alerts/active":
            return route.fulfill(json={"features": []})
        return route.fulfill(status=503, json={})

    def open_map(self):
        self.page.goto(self.url)
        self.assertTrue(self.page.evaluate("Boolean(window.L)"))
        self.page.locator("#day").fill(DAY)
        self.page.evaluate("location.hash = 'locations'")
        expect(self.page.locator("#page-map")).to_be_visible()
        expect(self.page.locator("#marineStatus")).to_contain_text("loaded points")
        expect(self.page.locator("#marineRefresh")).to_be_enabled()

    def set_hour(self, hour):
        self.page.locator("#marineTime").evaluate(
            "(input, hour) => { input.value = hour * 60; input.dispatchEvent(new Event('input')); }",
            hour,
        )

    canvas_has_color = """() => {
        const canvas = document.querySelector('.marine-flow:not(.marine-heat)');
        return canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height)
            .data.some((value, i) => i % 4 === 3 && value > 0);
    }"""

    heat_has_color = canvas_has_color.replace('.marine-flow:not(.marine-heat)', '.marine-heat')

    def test_wind_layers_and_playback(self):
        self.open_map()
        pins = self.page.locator(".marine-pin")
        expect(pins.first).to_contain_text("12 mph")
        self.assertGreater(pins.count(), 8)
        expect(self.page.locator(".marine-moving").first).to_have_css("animation-name", "none")
        self.page.locator("#marineLayer").select_option("Wind heatmap")
        expect(self.page.locator("#marineStatus")).to_contain_text("interpolated only between available samples")
        expect(self.page.locator("#marineLegend")).to_contain_text("Wind speed (MPH)")
        expect(self.page.locator("#marineLegend")).to_contain_text("40+")
        self.assertTrue(self.page.evaluate(self.heat_has_color))
        expect(self.page.locator("#marineMotion")).to_be_disabled()
        expect(pins.first).to_contain_text("12 mph")
        self.page.locator("#marineLayer").select_option("Gusts")
        expect(pins).to_have_count(0)
        player = self.page.locator("#marinePlay")
        player.click()
        expect(pins.first).to_contain_text("25 mph")
        player.click()
        self.page.locator("#marineLayer").select_option("Wind")
        expect(pins).to_have_count(0)
        self.assertGreaterEqual(self.page.locator("#marineLayer").bounding_box()["height"], 44)

    def test_interpolation_leaves_missing_cells_empty(self):
        self.page.goto(self.url)
        observed = self.page.evaluate("""() => {
            const grid = {latitudes: [1, 0], longitudes: [0, 1, 2]};
            const sample = MarineMotion.field(grid, [
                [{speed: 0, vector: [0, 0]}, {speed: 10, vector: [10, 0]}, null],
                [{speed: 10, vector: [0, 10]}, {speed: 20, vector: [10, 10]}, {speed: 30, vector: null}]
            ], ([lat, lon]) => ({x: lon, y: 1 - lat}));
            return [sample(.5, .5), sample(.5, .5, true), sample(1.25, .75), sample(1.75, .25), sample(-1, .5)];
        }""")
        self.assertEqual(observed, [10, [5, 5], 20, None, None])

    def test_map_crosshair_mouse_drag_saves_exact_location_and_loads_stations(self):
        ctx = self.browser.new_context(viewport={"width":1280,"height":850},service_workers="block",
                                       reduced_motion="reduce")
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.route("https://**/*",self.mock_provider)
        page.add_init_script("localStorage.setItem('marinecastLastSpot',JSON.stringify(['Richmond',37.928,-122.4]))")
        page.goto(self.url+"#locations")
        # Keep the simulated drag within range of the mocked tide/current station in both engines.
        page.evaluate("map.options.inertia=false; map.setView([37.928,-122.4],9,{animate:false})")
        page.get_by_role("button",name="Select Location",exact=True).click()
        reticle = page.locator("#locationCrosshair")
        expect(reticle).to_be_visible()
        expect(reticle).to_have_css("pointer-events","none")
        before = reticle.bounding_box()
        center = page.locator("#map").bounding_box()
        x,y = center["x"]+center["width"]/2,center["y"]+center["height"]/2
        page.mouse.move(x,y)
        page.mouse.down()
        page.mouse.move(x+24,y+15,steps=6)
        page.mouse.up()
        self.assertEqual(reticle.bounding_box(),before)
        page.evaluate("""document.addEventListener('click', event => {
            if (event.target.id !== 'useMapLocation') return;
            const p=map.containerPointToLatLng(map.getSize().divideBy(2));
            window.testMapPick=[p.lat,p.lng];
        }, true)""")
        page.get_by_role("button",name="Use This Location",exact=True).click()
        expect(reticle).to_be_hidden()
        expect(page.locator("#pinstatus")).to_contain_text("Selected")
        target = page.evaluate("window.testMapPick")
        self.assertNotEqual(target,[37.928,-122.4])
        selected = page.evaluate("JSON.parse(localStorage.marinecastLastSpot)")
        self.assertEqual(selected[1:],target)
        saved = page.evaluate("JSON.parse(localStorage.marinecastCustomSpots).at(-1)")
        self.assertEqual(saved[1:3],target)
        expect(page.locator("#pagecontext")).to_have_attribute("title",saved[0])
        expect(page.locator("#tide")).to_contain_text("Test station")
        expect(page.locator("#flow")).to_contain_text("Test station")
        self.assertFalse(any(path.startswith("/points/") for _,path,_ in self.requests))
        self.assertFalse(any("point" in params for _,path,params in self.requests if path=="/alerts/active"))
        for product in ("predictions","currents_predictions"):
            self.assertTrue(any(params.get("station")==["TEST"] and params.get("product")==[product]
                                for _,_,params in self.requests),product)
        page.get_by_role("button",name="Save to Favorites").click()
        expect(page.locator("#pinstatus")).to_contain_text("Saved to Favorites")
        page.goto(self.url+"#favorites")
        expect(page.locator("#favorites")).to_contain_text(saved[0])
        self.assertFalse(any(host == "photon.komoot.io" for host, _, _ in self.requests))

    def test_map_crosshair_touch_works_without_external_geocoding(self):
        page = self.page
        page.goto(self.url+"#locations")
        page.get_by_label("Map layer").select_option("Locations")
        page.get_by_role("button",name="Expand",exact=True).tap()
        page.get_by_role("button",name="Select Location",exact=True).tap()
        if self.browser.browser_type.name=="chromium":
            reticle = page.locator("#locationCrosshair").bounding_box()
            x,y = reticle["x"]+reticle["width"]/2,reticle["y"]+reticle["height"]/2
            session = page.context.new_cdp_session(page)
            before = page.evaluate("map.getCenter().lng")
            session.send("Input.dispatchTouchEvent",{"type":"touchStart","touchPoints":[{"x":x,"y":y}]})
            for dx in (10,20,35,50):
                session.send("Input.dispatchTouchEvent",{"type":"touchMove","touchPoints":[{"x":x+dx,"y":y}]})
            session.send("Input.dispatchTouchEvent",{"type":"touchEnd","touchPoints":[]})
            page.wait_for_function("before => map.getCenter().lng !== before",arg=before)
        page.get_by_role("button",name="Zoom in").tap()
        expect(page.locator("#locationCrosshair")).to_be_visible()
        page.get_by_role("button",name="Use This Location",exact=True).tap()
        expect(page.locator("#pinstatus")).to_contain_text("Selected")
        saved = page.evaluate("JSON.parse(localStorage.marinecastLastSpot)")
        self.assertTrue(saved[0].startswith("Fishing spot · "))
        self.assertTrue(all(isinstance(value,(int,float)) for value in saved[1:]))
        expect(page.locator("#favoriteMapLocation")).to_be_visible()
        page.get_by_role("button",name="Close",exact=True).tap()

    def test_public_weather_egress_for_gps_favorites_restore_and_map(self):
        page=self.page
        self.context.grant_permissions(["geolocation"],origin=self.url.rstrip("/"))
        self.context.set_geolocation({"latitude":37.928123,"longitude":-122.400234})
        page.goto(self.url)
        page.locator("#gps").click()
        page.wait_for_function("""() => JSON.parse(localStorage.marinecastLastSpot||'null')?.[1]===37.928123""")
        expect(page.locator("#forecast-reference")).to_contain_text("Richmond")
        page.locator("#favorite").click()
        page.goto(self.url+"#favorites")
        page.locator("#favorites button").last.click()
        page.reload()
        expect(page.locator("#forecast-reference")).to_contain_text("Richmond")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastLastSpot).slice(1)"),[37.928123,-122.400234])
        for lat,lon,path,zone in [
            (38.155001,-121.690001,"/gridpoints/STO/30,51","CAZ155"),
            (37.620001,-122.550001,"/gridpoints/MTR/79,99","PZZ545"),
            (37.650001,-123.050001,"/gridpoints/MTR/62,104","PZZ571"),
        ]:
            offset=len(self.requests)
            page.evaluate("([lat,lon])=>choosePlace(['Synthetic privacy fixture',lat,lon])",[lat,lon])
            expect(page.locator("#weather")).to_contain_text("NWS forecast cell")
            actual=self.requests[offset:]
            self.assertTrue(any(h=="api.weather.gov" and p==path for h,p,_ in actual),path)
            self.assertTrue(any(p=="/alerts/active" and zone in q.get("zone",[""])[0].split(",")
                                for _,p,q in actual),zone)
        page.locator("#day").fill(DAY)
        page.goto(self.url+"#locations")
        page.evaluate("map.setView([37.65,-123.05],10,{animate:false});map.panBy([40,10],{animate:false})")
        expect(page.locator("#marineStatus")).to_contain_text("loaded points")
        weather=[(p,q) for host,p,q in self.requests if host=="api.weather.gov"]
        self.assertTrue(weather)
        for path,query in weather:
            self.assertTrue(path in PUBLIC_CELLS or path=="/alerts/active" or
                path.endswith("/stations") and path[:-9] in PUBLIC_CELLS or
                re.fullmatch(r"/stations/[A-Z0-9]+/observations",path),path)
            self.assertNotIn("point",query)

    def test_public_weather_matches_verified_reference_and_labels_regional_fallback(self):
        page=self.page
        page.goto(self.url)
        result=page.evaluate("""() => {
            const local=MarinePublicWeather.resolve(37.928123,-122.400234,true);
            const fallback=MarinePublicWeather.resolve(37.93,-122.43,true);
            return [MarinePublicWeather.gridUrl(local),local.regional,fallback?.regional,
                MarinePublicWeather.resolve(35,-125,true)];
        }""")
        self.assertEqual(result,["https://api.weather.gov/gridpoints/MTR/87,112",False,True,None])
        page.evaluate("choosePlace(['Synthetic regional test',37.93,-122.43])")
        expect(page.locator("#forecast-reference")).to_contain_text("Regional fallback")
        page.evaluate("choosePlace(['Synthetic no-coverage test',35,-125])")
        expect(page.locator("#forecast-reference")).to_contain_text("unavailable")

    def test_public_grid_catalog_matches_thirty_two_official_probes(self):
        self.page.goto(self.url)
        probes = json.loads((ROOT / "tests" / "public-weather-probes.json").read_text())
        actual = self.page.evaluate("""probes => probes.map(([,lat,lon]) => [
          MarinePublicWeather.resolve(lat,lon)?.cell.path.split('/').slice(-2).join('/') || null,
          MarinePublicWeather.advisoryZones(lat,lon)
        ])""", probes)
        for ([name, _, _, expected, zone], [grid, zones]) in zip(probes, actual):
            with self.subTest(place=name):
                self.assertEqual(grid, expected)
                self.assertIn(zone, zones)

    def test_home_restores_location_and_shares_hour_with_forecast(self):
        page = self.page
        page.clock.set_fixed_time(datetime.fromisoformat(DAY + "T15:00:00+00:00"))
        page.add_init_script("""() => {
          if (!localStorage.getItem('marinecastLastSpot')) {
            localStorage.setItem('marinecastLastSpot',JSON.stringify(['Richmond',37.928,-122.4]));
          }
          Object.defineProperty(navigator,'geolocation',{value:{getCurrentPosition(){window.gpsRequested=true}}});
        }""")
        page.goto(self.url)
        expect(page.locator('#pagecontext')).to_contain_text('Richmond')
        expect(page.locator('#home-date')).to_have_value(DAY)
        expect(page.locator('#home-wind button').first).to_contain_text('mph')
        expect(page.locator('#home-quick-wind')).to_have_text('12 mph')
        self.assertTrue(page.evaluate("""() => {
            const box = document.querySelector('.home-readings').getBoundingClientRect();
            const logo = document.querySelector('#brandlogo').getBoundingClientRect();
            return box.top >= 0 && box.bottom < innerHeight && logo.height <= 28 &&
                document.documentElement.scrollWidth <= innerWidth &&
                !document.querySelector('#home-layout-options').open;
        }"""))
        page.locator('#home-wind button').nth(1).click()
        expect(page.locator('#mastertime')).to_have_value('60')
        expect(page.locator('#home-time-label')).to_contain_text('1:00 AM')
        page.locator('#home-date').fill(DAY)
        page.locator('#home-date').dispatch_event('change')
        self.assertFalse(page.evaluate("Boolean(window.gpsRequested)"))
        self.assertFalse(any(path.startswith('/points/') for _,path,_ in self.requests))

    def test_home_disregards_late_readings_after_location_change(self):
        page = self.page
        page.clock.set_fixed_time(datetime.fromisoformat(DAY + "T15:00:00+00:00"))
        page.add_init_script("""() => {
          const fetchSource=window.fetch;
          let firstGrid=true;
          window.fetch=async (url,...options)=>{
            if(!firstGrid||!String(url).includes('/gridpoints/'))return fetchSource(url,...options);
            firstGrid=false;
            const response=await fetchSource(url,...options);
            const original=await response.json();
            original.properties.windSpeed.values.forEach(row=>row.value=199);
            await new Promise(resolve=>setTimeout(resolve,500));
            return new Response(JSON.stringify(original));
          };
        }""")
        page.goto(self.url)
        page.locator('#spot').select_option(label='Rio Vista')
        expect(page.locator('#pagecontext')).to_contain_text('Rio Vista')
        expect(page.locator('#home-wind button').first).to_contain_text('mph')
        expect(page.locator('#status')).to_contain_text('Retrieved')
        expect(page.locator('#home-wind')).not_to_contain_text('124 mph')

    def test_home_keeps_dashboard_and_favorite_zone_on_device(self):
        page = self.page
        page.goto(self.url)
        page.locator('#home-layout-options summary').click()
        page.locator('#home-layout').select_option('Delta')
        expect(page.locator('#home-dashboard > :first-child')).to_have_attribute('id','home-currents')
        page.locator('#home-water-first').check()
        page.locator('#home-tides summary').click()
        page.locator('#home-zone').select_option('PZZ825')
        page.locator('#home-zone-favorite').click()
        page.reload()
        expect(page.locator('#home-layout')).to_have_value('Delta')
        expect(page.locator('#home-dashboard > :first-child')).to_have_attribute('id','home-tides')
        expect(page.locator('#home-tides')).not_to_have_attribute('open','')
        expect(page.locator('#home-zone-favorites button')).to_have_text('Open PZZ825')

    def test_home_nearshore_offshore_cache_is_labeled(self):
        page = self.page
        page.clock.set_fixed_time(datetime.fromisoformat(DAY + "T15:00:00+00:00"))
        page.add_init_script("""Object.defineProperty(navigator,'onLine',{get:()=>!localStorage.getItem('testOffline')})""")
        for zone in ('PZZ545','PZZ571'):
            page.route(f'https://api.weather.gov/zones/marine/{zone}/forecast',
                lambda route: route.fulfill(json={'properties':{
                    'zone':'https://api.weather.gov/zones/forecast/'+route.request.url.split('/')[-2],
                    'updated':DAY+'T14:00:00Z',
                    'periods':[{'name':'Today','detailedForecast':'NW wind 10 to 20 kt. Seas 7 ft.'}]
                }}))
        page.goto(self.url)
        wind = page.locator('#home-wind button').first
        expect(wind).to_contain_text('mph')
        for zone in ('PZZ545','PZZ571'):
            page.locator('#home-zone').select_option(zone)
            panel=page.locator('#offshore-bulletin')
            expect(panel.locator('pre')).to_have_text('Today — NW wind 12 to 23 mph. Seas 7 ft.')
        page.locator('#home-zone-favorite').click()
        page.evaluate("localStorage.setItem('testOffline','1')")
        page.reload()
        expect(page.locator('#home-conditions-status')).to_contain_text('Cached')
        expect(wind).to_contain_text('mph')
        page.locator('#home-zone-favorites button').click()
        expect(page.locator('#offshore-bulletin')).to_contain_text('Cached copy · may be outdated.')
        self.assertFalse(page.evaluate("localStorage.marinecastPublicForecastSnapshots.includes('Richmond')"))

    def test_home_dashboard_portable_backup(self):
        page=self.page
        dashboard={'layout':'Ocean','layouts':{'Ocean':{'tides':True,'waterFirst':False}},'zones':['PZZ571']}
        page.goto(self.url+'#backups')
        page.evaluate("data=>localStorage.setItem('marinecastHomeDashboard',JSON.stringify(data))",dashboard)
        with page.expect_download() as download:
            page.locator('#backup').click()
        payload=json.loads(Path(download.value.path()).read_text())
        self.assertEqual(payload['dashboard'],dashboard)
        page.evaluate("localStorage.removeItem('marinecastHomeDashboard')")
        page.locator('#restore').set_input_files({'name':'backup.json','mimeType':'application/json','buffer':json.dumps(payload).encode()})
        page.locator('#restore-preferences').check()
        page.get_by_role('button',name='Restore backup',exact=True).click()
        expect(page.locator('#backup-status')).to_have_text('Backup merged into this device.')
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastHomeDashboard)"),dashboard)

    def test_public_offshore_bulletin_is_regional_fresh_and_scoped(self):
        page = self.page
        page.goto(self.url)
        now = "2026-12-01T12:00:00Z"
        product = {
            "issuingOffice": "KWBC", "productCode": "OFF", "issuanceTime": "2026-12-01T10:04:00Z",
            "productText": "PZZ825-012115-\nNorth area\n.TODAY...N winds 10 to 20 kt.\n$$\nPZZ830-012115-\nSouth area\n.TODAY...E winds 25 kt.\n$$",
        }
        actual = page.evaluate("""([product,now]) => [
          MarinePublicWeather.offshoreZone(37,-124.5),
          MarinePublicWeather.bulletin(product,'PZZ830',Date.parse(now)).text,
          MarinePublicWeather.bulletin(product,'PZZ830',Date.parse('2026-12-01T22:00:00Z')),
          MarinePublicWeather.bulletin(product,'PZZ831',Date.parse(now))
        ]""", [product, now])
        self.assertEqual(actual, ["PZZ830", "South area\n.TODAY...E winds 29 mph.", None, None])
        page.clock.set_fixed_time(datetime.fromisoformat(now))
        product_id = "cbbbb784-7f14-4e67-89c9-85bae3a32aea"
        def list_offshore(route):
            self.assertEqual(urlparse(route.request.url).query, "")
            route.fulfill(json={"@graph": [{"id": product_id}]})
        page.route(re.compile(r"api\.weather\.gov/products/types/OFF/locations/PZ6"), list_offshore)
        page.route("https://api.weather.gov/products/" + product_id, lambda route: route.fulfill(json=product))
        page.evaluate("choosePlace(['Public regional test point',37,-124.5])")
        panel = page.locator("#offshore-bulletin")
        expect(panel.locator("summary")).to_contain_text("NOAA regional offshore forecast · PZZ830")
        panel.locator("summary").click()
        expect(panel.locator("pre")).to_have_text("South area\n.TODAY...E winds 29 mph.")
        expect(page.locator("#forecast-reference")).to_contain_text("NWS forecast unavailable")


    def test_pan_and_zoom_load_new_points(self):
        self.open_map()
        grids = lambda: {path for host,path,_ in self.requests
                         if host=="api.weather.gov" and path in PUBLIC_CELLS}
        initial=grids()
        self.assertGreater(len(initial),3)
        with self.page.expect_request(lambda r: urlparse(r.url).path in PUBLIC_CELLS and urlparse(r.url).path not in initial):
            self.page.evaluate("map.setView([36.82, -122.02], 9, {animate:false})")
        expect(self.page.locator("#marineRefresh")).to_be_enabled()
        self.assertGreater(len(grids()),len(initial))
        self.page.evaluate("map.setZoom(11, {animate:false})")
        self.page.wait_for_timeout(220)
        expect(self.page.locator("#marineRefresh")).to_be_enabled()
        self.assertFalse(any(path.startswith("/points/") for _,path,_ in self.requests))

    def test_slow_cached_pan_zoom_and_layer_switch(self):
        self.page.add_init_script(SLOW_PROVIDER)
        self.open_map()
        self.page.locator("#marineLayer").select_option("Wind heatmap")
        self.assertTrue(self.page.evaluate(self.heat_has_color))
        before = len(self.requests)
        retained = self.page.evaluate("""() => {
            for (const dx of [32, -32, 32, -32]) {
                map.panBy([dx, 0], {animate: false});
                if (!document.querySelector('.marine-pin')) return false;
            }
            return true;
        }""")
        self.assertTrue(retained)
        self.assertTrue(self.page.evaluate(self.heat_has_color))
        self.page.wait_for_timeout(260)
        self.assertFalse(any(path.startswith(("/points/", "/gridpoints/"))
                             for _, path, _ in self.requests[before:]))
        self.page.locator("#marineLayer").select_option("Gusts")
        self.set_hour(1)
        expect(self.page.locator(".marine-pin").first).to_contain_text("25 mph")
        self.assertFalse(any(path.startswith(("/points/", "/gridpoints/"))
                             for _, path, _ in self.requests[before:]))
        self.page.locator("#marineLayer").select_option("Wind")
        self.set_hour(0)
        self.page.emulate_media(reduced_motion="no-preference")
        self.page.locator("#map").scroll_into_view_if_needed()
        self.page.wait_for_function(self.canvas_has_color)
        self.page.evaluate("map.setZoom(10, {animate: false})")
        self.assertTrue(self.page.evaluate(self.canvas_has_color))
        expect(self.page.locator(".marine-pin").first).to_be_attached()

    def test_slow_new_area_loads_progressively_and_deduplicates(self):
        self.page.add_init_script(SLOW_PROVIDER)
        self.open_map()
        offset = len(self.requests)
        with self.page.expect_request(lambda r: urlparse(r.url).path in PUBLIC_CELLS):
            self.page.evaluate("""() => {
                map.panTo([36.7, -122.2], {animate: false});
                map.panTo([36.6, -122.1], {animate: false});
                map.panTo([36.82, -122.02], {animate: false});
            }""")
        self.page.wait_for_function("""() => {
            const status = document.querySelector('#marineStatus').textContent;
            return status.includes('loaded points') && status.includes('Loading additional coverage');
        }""")
        self.assertTrue(self.page.locator("#marineRefresh").is_disabled())
        expect(self.page.locator("#marineRefresh")).to_be_enabled(timeout=10000)
        requests = [path for _, path, _ in self.requests[offset:] if path in PUBLIC_CELLS]
        self.assertGreater(len(requests), 1)
        self.assertEqual(len(requests), len(set(requests)))
        self.assertFalse(any(path.startswith("/points/") for _,path,_ in self.requests[offset:]))

    def test_rate_limit_suspends_new_provider_requests(self):
        self.open_map()
        self.rate_limit_points = True
        offset = len(self.requests)
        with self.page.expect_request(lambda r: urlparse(r.url).path in PUBLIC_CELLS):
            self.page.evaluate("map.setView([36.82,-122.02],9,{animate:false})")
        expect(self.page.locator("#marineRefresh")).to_be_enabled()
        expect(self.page.locator("#marineStatus")).to_contain_text("could not be refreshed")
        first = [path for _, path, _ in self.requests[offset:] if path in PUBLIC_CELLS]
        self.assertGreaterEqual(len(first), 1)
        self.assertLessEqual(len(first), 3)
        self.page.evaluate("map.panTo([37.2,-123], {animate:false})")
        self.page.wait_for_timeout(350)
        requests = [path for _, path, _ in self.requests[offset:] if path in PUBLIC_CELLS]
        self.assertEqual(requests, first)

    def test_stale_holdover_and_unavailable_new_hour(self):
        self.page.add_init_script(SLOW_PROVIDER)
        self.open_map()
        self.map_response_status = 503
        self.page.evaluate("window.originalNow = Date.now; Date.now = () => originalNow() + 11 * 60000")
        self.page.locator("#marineRefresh").click()
        expect(self.page.locator(".marine-pin").first).to_contain_text("12 mph")
        expect(self.page.locator("#marineStatus")).to_contain_text("stale cached")
        expect(self.page.locator("#marineRefresh")).to_be_enabled(timeout=15000)
        expect(self.page.locator("#marineStatus")).to_contain_text("could not be refreshed")
        expect(self.page.locator(".marine-pin-stale").first).to_be_attached()
        self.set_hour(1)
        expect(self.page.locator(".marine-pin")).to_have_count(0)
        expect(self.page.locator("#marineStatus")).to_contain_text("unavailable")

    def test_station_layers_reuse_cache_during_repeated_pans(self):
        self.open_map()
        for layer, label, product in (("Tides", "1.4 ft", "predictions"),
                                      ("Currents", "2.30 mph", "currents_predictions")):
            self.page.locator("#marineLayer").select_option(layer)
            expect(self.page.locator(".marine-pin").first).to_contain_text(label)
            expect(self.page.locator("#marineRefresh")).to_be_enabled()
            offset = len(self.requests)
            self.page.evaluate("map.panBy([25, 0], {animate: false}); map.panBy([-25, 0], {animate: false})")
            expect(self.page.locator(".marine-pin").first).to_contain_text(label)
            self.page.wait_for_timeout(260)
            self.assertFalse(any(params.get("product") == [product] for _, _, params in self.requests[offset:]))

    def test_wind_labels_do_not_overlap_at_multiple_zooms(self):
        self.open_map()
        measure = """() => {
            const bounds = document.querySelector('#map').getBoundingClientRect();
            const boxes = [...document.querySelectorAll('.marine-wind-pin b')]
                .filter(label => getComputedStyle(label).visibility === 'visible')
                .map(label => label.getBoundingClientRect())
                .filter(box => box.right > bounds.left && box.left < bounds.right &&
                               box.bottom > bounds.top && box.top < bounds.bottom);
            const overlaps = boxes.some((a, i) => boxes.slice(i + 1).some(b =>
                a.right > b.left && a.left < b.right && a.bottom > b.top && a.top < b.bottom));
            return {count: boxes.length, overlaps,
                    shown: [...document.querySelectorAll('.marine-wind-pin b')].filter(
                        label => getComputedStyle(label).visibility === 'visible').length};
        }"""
        normal = self.page.evaluate(measure)
        self.assertGreater(normal["count"], 2)
        self.assertFalse(normal["overlaps"])
        self.page.evaluate("map.setZoom(8, {animate: false})")
        wide = self.page.evaluate(measure)
        self.assertGreater(wide["count"], 0)
        self.assertLess(wide["shown"], normal["shown"])
        self.assertFalse(wide["overlaps"])
        self.page.evaluate("map.setZoom(10, {animate: false})")
        self.page.wait_for_timeout(300)
        expect(self.page.locator("#marineRefresh")).to_be_enabled()
        self.assertFalse(self.page.evaluate(measure)["overlaps"])

    def test_heatmap_opacity_is_local_and_persists(self):
        self.open_map()
        self.page.locator("#marineLayer").select_option("Wind heatmap")
        self.assertTrue(self.page.evaluate(self.heat_has_color))
        offset = len(self.requests)
        self.page.locator("#marineOpacity").evaluate("""input => {
            input.value = 0;
            input.dispatchEvent(new Event('input'));
            input.dispatchEvent(new Event('change'));
        }""")
        expect(self.page.locator("#marineOpacityValue")).to_have_text("0%")
        expect(self.page.locator(".marine-heat")).to_have_css("opacity", "0")
        self.page.locator("#marineLayer").select_option("Wind")
        expect(self.page.locator(".marine-flow:not(.marine-heat)")).to_have_css("opacity", "1")
        self.assertFalse(any(path.startswith(("/points/", "/gridpoints/"))
                             for _, path, _ in self.requests[offset:]))
        self.page.reload()
        self.page.locator("#marineLayer").select_option("Wind heatmap")
        expect(self.page.locator("#marineOpacity")).to_have_value("0")

    def test_map_date_shares_trip_date_and_invalidates_old_readings(self):
        self.open_map()
        picker = self.page.get_by_role("combobox", name="Date (PT)", exact=True)
        expect(picker).to_have_value(DAY)
        valid_day = self.page.locator("#day").get_attribute("min")
        picker.select_option(valid_day)
        expect(self.page.locator("#day")).to_have_value(valid_day)
        expect(self.page.locator(".marine-pin")).to_have_count(0)
        expect(self.page.locator("#marineStatus")).to_contain_text("unavailable")
        self.page.evaluate("""day => {
            const input = document.querySelector('#day');
            input.value = day;
            input.dispatchEvent(new Event('change', {bubbles:true}));
        }""", DAY)
        expect(picker).to_have_value(DAY)
        expect(self.page.locator(".marine-pin").first).to_contain_text("12 mph")

    def test_foreground_service_worker_upgrade_preserves_open_page_and_storage(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        self.server.legacy_shell = True
        self.addCleanup(setattr, self.server, "legacy_shell", False)
        self.addCleanup(setattr, self.server, "stale_navigation", False)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url)
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        self.assertIn("Beta · 3.3.2", page.locator(".beta-label").text_content())
        page.evaluate("""() => {
            window.openPageFixture = true;
            window.upgradeActivated = false;
            navigator.serviceWorker.addEventListener('controllerchange', () => { window.upgradeActivated = true; });
            localStorage.setItem('marinecastAppearance', 'light');
        }""")
        self.server.legacy_shell = False
        page.evaluate("""() => {
            const now = Date.now.bind(Date);
            Date.now = () => now() + 6 * 60000;
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        self.assertTrue(page.evaluate("""async () => {
            for (let i = 0; i < 120; i++) {
                const response = await caches.match('./index.html?v=3450', {cacheName: 'marine-iq-v3452'});
                if (window.upgradeActivated && response && (await response.text()).includes('Beta · 3.4.5')) {
                    return true;
                }
                await new Promise(resolve => setTimeout(resolve, 100));
            }
            return false;
        }"""))
        expect(page.locator("#updateNotice")).to_be_visible()
        expect(page.locator("#updateNotice")).to_contain_text("3.4.5 is ready")
        self.assertTrue(page.evaluate("window.openPageFixture"))
        self.assertIn("Beta · 3.3.2", page.locator(".beta-label").text_content())
        self.assertTrue(page.goto(self.url + "offline-check").ok)
        self.assertIn("Beta · 3.4.5", page.locator(".beta-label").text_content())
        expect(page.locator("body")).to_have_class("light")
        self.server.stale_navigation = True
        page.goto(self.url)
        expect(page.locator('meta[name="marinecast-version"]')).to_have_attribute("content", "3.4.5")

    def test_manual_update_applies_active_shell_at_permanent_url(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        self.server.legacy_shell = True
        self.addCleanup(setattr, self.server, "legacy_shell", False)
        self.addCleanup(setattr, self.server, "stale_navigation", False)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url + "#settings")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        saved = {"marinecastFishingLog": "[]", "marineIQfavorites": "[1]",
                 "marinecastCustomSpots": '[["Test Harbor",37.9,-122.4,""]]', "marinecastAppearance": "light"}
        page.evaluate("saved => Object.entries(saved).forEach(([k,v]) => localStorage.setItem(k,v))", saved)
        self.server.legacy_shell = False
        self.server.stale_navigation = True
        page.get_by_role("button", name="Check for Updates").click()
        expect(page.locator("#updateStatus")).to_contain_text("3.4.5 is ready", timeout=16000)
        page.locator("#applyNoticeUpdate").click()
        expect(page.locator('meta[name="marinecast-version"]')).to_have_attribute("content", "3.4.5")
        expect(page).to_have_url(self.url + "#settings")
        for key, value in saved.items():
            stored = page.evaluate("key => localStorage.getItem(key)", key)
            if key=="marinecastCustomSpots":
                updated = json.loads(stored)
                self.assertEqual([item[:4] for item in updated],json.loads(value))
                self.assertTrue(updated[0][4])
            else:
                self.assertEqual(stored,value)
        page.get_by_role("button", name="Check for Updates").click()
        expect(page.locator("#updateStatus")).to_contain_text("up to date", timeout=16000)

    def test_rules_and_more_navigation_preserve_existing_pages(self):
        page = self.page
        page.goto(self.url)
        nav = page.get_by_role("navigation", name="Main navigation")
        self.assertEqual(nav.get_by_role("link").all_text_contents(),
                         ["⌂Home", "⌖Map", "≋Forecast", "◈MPAs", "§Rules", "⋯More"])
        nav.get_by_role("link", name="More").click()
        menu = page.get_by_role("navigation", name="More pages")
        for title, section in [
            ("Seven-day forecast", "#week"), ("Fishing log", "#log"),
            ("Fishing statistics", "#logstats"), ("Favorites", "[data-more-view=favorites] section"), ("Settings", "#backups")
        ]:
            menu.get_by_role("link", name=title).click()
            expect(page.locator(section)).to_be_visible()
            expect(nav.get_by_role("link", name="More")).to_have_attribute("aria-current", "page")
        page.goto(self.url + "#log")
        expect(page.get_by_role("button", name="Save fishing log entry")).to_be_visible()
        nav.get_by_role("link", name="MPAs").click()
        expect(page.locator("#page-mpa")).to_be_visible()
        expect(page.locator("#page-rules")).to_be_hidden()

    def test_rules_use_trip_date_and_keep_unknown_and_stale_values_hidden(self):
        page = self.page
        page.add_init_script("""
            window.rulesNow = Date.parse("2026-11-28T20:00:00Z");
            Date.now = () => window.rulesNow;
        """)
        page.goto(self.url)
        page.locator("#day").fill("2026-11-28")
        page.get_by_role("link", name="Rules", exact=True).click()
        expect(page.locator("#rules-context")).to_contain_text("San Francisco Bay")
        expect(page.locator("#rules-trip")).to_contain_text("11/28/2026")
        search = page.get_by_role("searchbox", name="Search fish and shellfish")
        search.fill("dungeness")
        card = page.locator(".rule-card")
        expect(card).to_have_count(1)
        card.locator(":scope > summary").click()
        expect(card).to_contain_text("prohibited in San Francisco and San Pablo bays")
        region = page.get_by_label("Regulatory region")
        region.select_option("north")
        expect(card).to_contain_text("41° 17.6′ N")
        expect(card).to_contain_text("Last verified 11/28/2026")
        search.fill("pacific halibut")
        expect(card.locator(":scope > summary")).to_contain_text("Pacific halibut")
        card.locator(":scope > summary").click()
        expect(card).to_contain_text("closed north of Point Arena")
        card.get_by_text("Additional Regulations", exact=True).click()
        expect(card.get_by_role("link", name="Photo: Jlikes2Fish")).to_have_attribute(
            "href", "https://commons.wikimedia.org/wiki/File:Pacific_Halibut.JPG"
        )
        region.select_option("sf")
        expect(card).to_contain_text("subject to earlier quota closure")
        expect(card).not_to_contain_text("closed north of Point Arena")
        region.select_option("inland")
        expect(card.locator(".rule-status")).to_have_text("Unverified")
        card.get_by_text("Additional Regulations", exact=True).click()
        expect(card.get_by_role("link", name="CDFW Inland", exact=False)).to_be_visible()
        expect(card).not_to_contain_text("41° 17.6′ N")
        page.reload()
        expect(region).to_have_value("inland")
        search.fill("striper")
        expect(card.locator(":scope > summary")).to_contain_text("Striped bass")
        region.select_option("bay")
        page.evaluate("""() => {
            const date = document.getElementById('day');
            date.value = '2027-01-08';
            date.dispatchEvent(new Event('change', {bubbles:true}));
        }""")
        card.locator(":scope > summary").click()
        expect(card).to_contain_text("Published reference")
        expect(card).to_contain_text("18 inches total length")
        expect(card.locator(":scope > summary")).not_to_contain_text("18 inches total length")
        page.evaluate("window.rulesNow = Date.parse('2026-12-08T18:00:00Z')")
        page.evaluate("""() => {
            const date = document.getElementById('day');
            date.value = '2026-11-28';
            date.dispatchEvent(new Event('change', {bubbles:true}));
        }""")
        expect(card.locator(":scope > summary")).to_contain_text("18 inches total length")
        search.fill("dungeness")
        region.select_option("north")
        card.locator(":scope > summary").click()
        expect(card).not_to_contain_text("41° 17.6′ N")
        expect(card).to_contain_text("Check current official notices")

    def test_delta_rules_date_and_favorite_species(self):
        page = self.page
        page.add_init_script("Date.now = () => Date.parse('2026-11-28T20:00:00Z')")
        page.goto(self.url + "#rules")
        region = page.get_by_label("Regulatory region")
        region.select_option("delta")
        page.get_by_role("button", name="Today", exact=True).click()
        expect(page.locator("#rules-date")).to_have_value("2026-11-28")
        search = page.get_by_role("searchbox", name="Search fish and shellfish")
        search.fill("striper")
        card = page.locator(".rule-card")
        expect(card.locator(":scope > summary")).to_contain_text("18 inches total length")
        expect(card.locator(":scope > summary")).to_contain_text("2 fish")
        favorite = page.get_by_role("button", name="Favorite Striped bass")
        favorite.click()
        expect(favorite).to_have_attribute("aria-pressed", "true")
        page.reload()
        expect(region).to_have_value("delta")
        page.get_by_label("Favorite species only").check()
        expect(page.locator(".rule-card")).to_have_count(1)
        expect(favorite).to_have_attribute("aria-pressed", "true")
        favorite.click()
        expect(page.locator(".rule-card")).to_have_count(0)

    def test_mixed_deployment_keeps_previous_worker_until_assets_match(self):
        browser = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(browser.close)
        self.server.legacy_shell = True
        self.addCleanup(setattr, self.server, "legacy_shell", False)
        self.addCleanup(setattr, self.server, "mixed_rules_release", False)
        page = browser.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url + "#settings")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        self.server.legacy_shell = False
        self.server.mixed_rules_release = True
        status = page.locator("#updateStatus")
        page.get_by_role("button", name="Check for Updates").click()
        expect(status).to_contain_text("The update could not be installed", timeout=16000)
        expect(page.locator("#updateNotice")).to_be_hidden()
        page.reload(wait_until="domcontentloaded")
        expect(page.locator('meta[name="marinecast-version"]')).to_have_attribute("content", "3.3.2")
        self.server.mixed_rules_release = False
        page.get_by_role("button", name="Check for Updates").click()
        expect(page.locator("#updateNotice")).to_be_visible(timeout=16000)

    def test_stale_canonical_worker_uses_release_qualified_worker(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        self.server.legacy_shell = True
        self.addCleanup(setattr, self.server, "legacy_shell", False)
        self.addCleanup(setattr, self.server, "stale_worker", False)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url + "#settings")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        expect(page.locator('meta[name="marinecast-version"]')).to_have_attribute("content", "3.3.2")
        self.server.legacy_shell = False
        self.server.stale_worker = True
        page.get_by_role("button", name="Check for Updates").click()
        expect(page.locator("#updateNotice")).to_contain_text("3.4.5 is ready", timeout=18000)
        self.assertTrue(page.evaluate("navigator.serviceWorker.controller.scriptURL.endsWith('?release=3.4.5')"))
        page.locator("#applyNoticeUpdate").click()
        expect(page).to_have_url(self.url + "#settings")
        expect(page.locator('meta[name="marinecast-version"]')).to_have_attribute("content", "3.4.5")

    def test_qualified_old_worker_updates_even_when_release_marker_is_stale(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        self.server.legacy_shell = True
        self.addCleanup(setattr, self.server, "legacy_shell", False)
        self.addCleanup(setattr, self.server, "stale_marker", False)
        page.goto(self.url + "#settings")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        page.evaluate("""async () => {
            localStorage.setItem('marinecastAppearance','light');
            await navigator.serviceWorker.register('./sw.js?release=3.3.2', {updateViaCache:'none'});
        }""")
        page.wait_for_function("navigator.serviceWorker.controller.scriptURL.endsWith('?release=3.3.2')")
        self.server.legacy_shell = False
        self.server.stale_marker = True
        page.get_by_role("button", name="Check for Updates").click()
        expect(page.locator("#updateNotice")).to_contain_text("3.4.5 is ready", timeout=18000)
        page.locator("#applyNoticeUpdate").click()
        expect(page.locator('meta[name="marinecast-version"]')).to_have_attribute("content", "3.4.5")
        expect(page).to_have_url(self.url + "#settings")
        self.assertEqual(page.evaluate("localStorage.getItem('marinecastAppearance')"), "light")

    def test_rules_warn_for_mismatched_region_and_skip_trip_network(self):
        page = self.page
        page.goto(self.url + "#rules")
        expect(page.locator("#rules-context")).to_contain_text("San Francisco Bay")
        self.assertFalse(any(host in {"api.weather.gov", "api.tidesandcurrents.noaa.gov"}
                             for host, _, _ in self.requests))
        region = page.get_by_label("Regulatory region")
        region.select_option("delta")
        expect(page.locator("#rules-context")).to_contain_text("Region mismatch")
        expect(page.locator("#rules-context")).to_contain_text("Sacramento–San Joaquin Delta")
        expect(page.locator("#rules-snapshot")).to_contain_text("11/28/2026")
        region.select_option("trip")
        expect(page.locator("#rules-context")).not_to_contain_text("Region mismatch")
        page.get_by_role("link", name="Forecast", exact=True).click()
        expect(page.locator("#combined svg").first).to_be_visible()
        self.assertTrue(any(host == "api.weather.gov" for host, *_ in self.requests))

    def test_beta_feedback_download_and_compact_layout(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 725})
        page.goto(self.url + "#feedback")
        expect(page.locator(".beta-label")).to_have_text("Beta · 3.4.5")
        action = page.get_by_role("link", name="Change location/date", exact=True)
        box = action.bounding_box()
        self.assertLessEqual(box["x"] + box["width"], 320)
        page.get_by_label("What happened?").fill("The map was blank.")
        with page.expect_download() as download:
            page.get_by_role("button", name="Download report").click()
        path = download.value.path()
        self.assertEqual(json.loads(path.read_text()), {
            "version": "3.4.5", "type": "Bug", "description": "The map was blank."
        })
        self.assertFalse(self.requests)
        for route, heading in [
            ("overview", "#page-home"), ("locations", "#page-map"), ("timeline", "#page-forecast"),
            ("mpa", "#page-mpa"), ("rules", "#page-rules"), ("more", "#page-more")
        ]:
            page.evaluate("route => location.hash = route", route)
            expect(page.locator(heading)).to_be_visible()
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), route)
        page.evaluate("location.hash = 'settings'")
        page.get_by_label("Appearance").select_option("light")
        expect(page.locator("body")).to_have_class("light")
        expect(page.locator(".beta-label")).to_be_visible()

    def test_offline_retains_log_favorites_and_rules(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url + "#rules")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        expect(page.locator(".rule-card").first).to_be_visible()
        page.evaluate("""() => {
            localStorage.setItem('marineIQfavorites','[0]');
            localStorage.setItem('marinecastFishingLog',JSON.stringify([
              {species:'Lingcod',count:1,location:'Test harbor',date:'2026-11-28'}
            ]));
        }""")
        self.addCleanup(setattr, self.server, "offline_app", False)
        self.server.offline_app = True
        page.add_init_script("Object.defineProperty(Navigator.prototype, 'onLine', {get: () => false})")
        self.assertTrue(page.goto(self.url + "offline-check#rules").ok)
        expect(page.locator(".rule-card").first).to_be_visible()
        page.evaluate("location.hash = 'log'")
        expect(page.locator("#logentries")).to_contain_text("Lingcod")
        page.evaluate("location.hash = 'favorites'")
        expect(page.locator("#favorites")).to_contain_text("Richmond")
        page.evaluate("location.hash = 'timeline'")
        expect(page.locator("#combined")).to_contain_text("Unavailable offline")

    def test_solar_times_use_pacific_time_without_sending_coordinates(self):
        self.page.goto(self.url + "#astro")
        readings = self.page.evaluate("""() => {
            const times = {};
            extraAstro(['San Francisco',37.77,-122.42], '2026-07-15',
                (id,value) => { times[id] = value; });
            return times;
        }""")
        self.assertRegex(readings["sunquick"], r"^(5:5[6-9]|6:0[0-3]) AM$")
        self.assertRegex(readings["setquick"], r"^8:(2[8-9]|3[0-4]) PM$")
        self.assertIn("Approximate sunrise", readings["astrodata"])
        self.assertFalse(any("sunrise-sunset.org" in host for host, *_ in self.requests))

    def test_home_gps_status_and_static_markup(self):
        page = self.page
        page.add_init_script("""Object.defineProperty(navigator, 'geolocation', {value:{
            getCurrentPosition(success, failure) {
                if (window.gpsDenied) failure({message:'Permission denied'});
                else success({coords:{latitude:38.12,longitude:-121.70}});
            }
        }})""")
        page.goto(self.url)
        status = page.locator("#gpsstatus")
        expect(status).to_have_attribute("aria-live", "polite")
        expect(page.locator("body")).not_to_contain_text('aria-live="polite" class="muted"')
        self.assertEqual(page.evaluate("""() => {
            const ids = [...document.querySelectorAll('[id]')].map(el => el.id);
            return ids.filter((id,i) => ids.indexOf(id) !== i);
        }"""), [])
        page.get_by_role("button", name="Use my location", exact=True).click()
        expect(status).to_contain_text("GPS location saved locally")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastCustomSpots).at(-1).slice(0,3)"),
                         ["My GPS location", 38.12, -121.70])
        page.evaluate("window.gpsDenied = true")
        page.get_by_role("button", name="Use my location", exact=True).click()
        expect(status).to_contain_text("Permission denied")

    def test_groundfish_sublimits_region_method_and_expiry(self):
        page = self.page
        page.add_init_script("""window.rulesNow=Date.parse('2026-11-28T20:00:00Z');
            Date.now=()=>window.rulesNow;""")
        page.goto(self.url + "#rules")
        page.get_by_role("button", name="Today", exact=True).click()
        region = page.get_by_label("Regulatory region")
        region.select_option("north")
        page.get_by_role("searchbox", name="Search fish and shellfish").fill("yelloweye")
        card = page.locator(".rule-card")
        card.locator(":scope > summary").click()
        expect(card.locator(".rule-quick-limits")).to_contain_text("10 fish combined")
        expect(card.get_by_text("Individual species bag limits", exact=True)).to_be_visible()
        expect(card.get_by_text("Prohibited retention", exact=True)).to_be_visible()
        expect(card.locator(".rule-status")).to_have_text("Conditional")
        expect(card.get_by_text("Additional Regulations", exact=True)).to_be_visible()
        expect(card.get_by_role("heading", name="Official regulatory sources")).to_be_hidden()
        expect(card).to_contain_text("4 per person")
        expect(card).to_contain_text("Quillback rockfish")
        photo = card.locator(".rule-prohibited").get_by_role("button", name="Enlarge Quillback rockfish photo")
        expect(photo).to_be_visible()
        photo.click()
        expect(page.get_by_role("dialog")).to_be_visible()
        page.get_by_role("button", name="Close photo").click()
        expect(card.get_by_text("Cowcod · Verified photo pending")).to_be_visible()
        expect(card.get_by_text("Sunset rockfish · Verified photo pending")).to_be_visible()
        expect(card.get_by_text("10 fish combined", exact=True)).to_have_count(1)
        expect(card.get_by_text("Additional Regulations", exact=True)).to_have_count(1)
        region.select_option("south")
        expect(card).to_contain_text("2 per person")
        expect(card).not_to_contain_text("4 per person")
        expect(card).to_contain_text("seaward of the 50-fathom boundary")
        expect(card).to_contain_text("No boat retention")
        page.get_by_label("Groundfish fishing method").select_option("shore")
        expect(card).to_contain_text("Shore exemption")
        page.evaluate("window.rulesNow=Date.parse('2026-12-08T20:00:00Z')")
        page.get_by_role("button", name="Today", exact=True).click()
        expect(card.locator(".rule-status")).to_have_text("Unverified")
        expect(card).not_to_contain_text("2 per person")
        expect(card).to_contain_text("Unverified")

    def test_salmon_tabs_require_matching_waters_reach_and_date(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.add_init_script("Date.now = () => Date.parse('2026-11-28T20:00:00Z')")
        page.goto(self.url + "#rules")
        page.get_by_label("Regulatory region").select_option("sf")
        page.get_by_role("searchbox", name="Search fish and shellfish").fill("salmon")
        page.get_by_role("button", name="Today", exact=True).click()
        panel = page.get_by_role("tabpanel")
        chinook = panel.locator('[data-species=chinook].rule-card')
        coho = panel.locator('[data-species=coho].rule-card')
        expect(panel).to_contain_text("Point Arena to Pigeon Point")
        expect(chinook.locator(".rule-status")).to_have_text("Closed")
        expect(coho.locator(".rule-status")).to_have_text("No retention")
        expect(coho.locator(":scope > summary")).to_contain_text("0 fish")
        expect(chinook.get_by_role("button", name="Enlarge Ocean Chinook (King Salmon) photo")).to_be_visible()
        expect(panel.get_by_text("Ocean-phase Coho · Verified photo pending")).to_be_visible()
        expect(panel.get_by_role("img")).to_have_count(1)
        panel.get_by_text("Salmon identification photos and tips", exact=True).click()
        expect(panel.get_by_role("link", name="Chinook and Coho photo comparison", exact=False)).to_be_visible()
        expect(panel).to_contain_text("spots on both tail lobes")
        page.get_by_role("tab", name="Ocean Salmon").press("ArrowRight")
        expect(page.get_by_role("tab", name="River Salmon")).to_have_attribute("aria-selected", "true")
        expect(chinook.locator(".rule-status")).to_have_text("Unverified")
        expect(chinook.get_by_role("button", name="Enlarge River Chinook photo")).to_be_visible()
        expect(coho.get_by_role("button", name="Enlarge River Coho photo")).to_be_visible()
        expect(chinook).not_to_contain_text("season closed")
        for card in (chinook, coho):
            photo = card.get_by_role("img")
            photo.scroll_into_view_if_needed()
            self.assertTrue(photo.evaluate("(image) => image.decode().then(() => image.naturalWidth > 0)"))
        reach = page.get_by_label("River section")
        reach.select_option("sac-carquinez")
        expect(chinook.locator(":scope > summary")).to_contain_text("2 Chinook")
        expect(chinook.locator(":scope > summary")).to_contain_text("4 Chinook")
        reach.select_option("trinity-lower")
        expect(chinook.locator(":scope > summary")).to_contain_text("23 inches")
        reach.select_option("klamath-spit")
        expect(chinook.locator(".rule-status")).to_have_text("Closed")
        page.locator("#rules-date").fill("2027-01-01")
        expect(chinook.locator(".rule-status")).to_have_text("Unverified")
        expect(chinook.locator(":scope > summary")).not_to_contain_text("0 Chinook")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))

    def test_rockfish_comparisons_and_removed_freshwater_cards(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.add_init_script("""localStorage.setItem('marinecastFishingLog',JSON.stringify([
            {date:'2026-11-28',location:'Saved spot',species:'Black bass',count:2}
        ]))""")
        page.goto(self.url + "#rules")
        rockfish = page.locator('.rule-card[data-species="rockfish"]')
        comparison = rockfish.locator("#rule-comparisons")
        expect(comparison.locator(":scope > summary")).to_be_hidden()
        rockfish.locator(":scope > summary").click()
        expect(comparison).not_to_have_attribute("open", "")
        expect(page.locator("#rule-comparisons")).to_have_count(1)
        expect(comparison.locator("article")).to_have_count(0)
        comparison.get_by_text("Compare Species", exact=True).click()
        expect(comparison.locator("article")).to_have_count(3)
        expect(comparison).to_contain_text("Juveniles typically have two pale stripes")
        selector = comparison.get_by_label("Rockfish group")
        expect(selector.locator('option[value="deacon"]')).to_have_count(0)
        selector.select_option("tail")
        expect(selector).to_contain_text("Yellowtail vs. Olive")
        expect(comparison.get_by_role("article")).to_have_count(2)
        expect(comparison.get_by_role("heading", name="Widow", exact=True)).to_have_count(0)
        expect(comparison).to_contain_text("nine soft anal-fin rays")
        for key, count in [("red", 3), ("copper", 3), ("dark", 3), ("black", 2), ("tail", 2)]:
            selector.select_option(key)
            expect(comparison.get_by_role("article")).to_have_count(count)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
        selector.select_option("dark")
        quillback = comparison.get_by_role("button", name="Enlarge Quillback rockfish photo")
        quillback.click()
        expect(page.get_by_role("dialog")).to_contain_text("EDSClikes2hunt")
        page.get_by_role("button", name="Close photo").click()
        comparison.get_by_text("Identification guides", exact=True).click()
        expect(comparison.get_by_role("link", name="Common Groundfish of Northern California")).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
        search = page.get_by_role("searchbox", name="Search fish and shellfish")
        for name in ("black bass", "sunfish", "bluegill", "crappie"):
            search.fill(name)
            expect(page.locator("#rules-cards")).to_contain_text("No matching species")
        search.fill("rockfish")
        expect(rockfish).to_have_count(1)
        rockfish.locator(":scope > summary").click()
        comparison.locator(":scope > summary").click()
        expect(selector).to_be_hidden()
        page.goto(self.url + "#log")
        expect(page.locator("#logentries")).to_contain_text("Black bass")

    def test_approved_handoff_images_decode_and_open_at_iphone_size(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.url + "#rules")
        card = page.locator('.rule-card[data-species="rockfish"]')
        card.locator(":scope > summary").click()

        def check_photo(container, label, credit, license):
            button = container.get_by_role("button", name=f"Enlarge {label} photo", exact=True)
            button.scroll_into_view_if_needed()
            expect(button).to_be_visible()
            self.assertTrue(button.get_by_role("img").evaluate("(img) => img.decode().then(() => img.naturalWidth > 0)"))
            button.click()
            dialog = page.get_by_role("dialog", name=label, exact=True)
            expect(dialog).to_be_visible()
            self.assertTrue(dialog.get_by_role("img").evaluate("(img) => img.decode().then(() => img.naturalWidth > 0)"))
            expect(dialog.get_by_role("link", name=credit)).to_be_visible()
            expect(dialog.get_by_role("link", name=license)).to_be_visible()
            dialog.get_by_role("button", name="Close photo").click()

        table = card.locator(".groundfish-table")
        check_photo(table, "Blue rockfish", "Photo: Konshau Duman", "CC BY 4.0")
        check_photo(table, "Kelp greenling", "Photo: Matt Muir", "CC BY 4.0")
        check_photo(table, "Rock greenling · western Pacific red form", re.compile("Valeria Kovaleva"), "CC BY 4.0")
        check_photo(table, "Bocaccio", "Photo: Dominic Alianelli", "CC0 1.0")
        comparison = card.locator("#rule-comparisons")
        comparison.get_by_text("Compare Species", exact=True).click()
        comparison.get_by_label("Rockfish group").select_option("copper")
        check_photo(comparison, "Gopher rockfish", "Photo: Konshau Duman", "CC BY 4.0")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))

    def test_catch_tracker_caps_warnings_and_stale_rules(self):
        page = self.page
        page.add_init_script("""window.catchNow=Date.parse('2026-11-28T20:00:00Z');
            Date.now=()=>window.catchNow;""")
        page.goto(self.url)
        page.get_by_role("link", name="Start Tracking Catch").click()
        page.get_by_label("Trip location").select_option("2")
        page.get_by_label("Trip date (Pacific)").fill("2026-11-28")
        page.get_by_label("Regulatory waters").select_option("sf")
        page.get_by_label("Trip groundfish method").select_option("boat")
        page.get_by_role("button", name="Start trip").click()

        for species in ("copper-rockfish","blue-rockfish","quillback-rockfish","chinook"):
            page.get_by_label("Species category").select_option("salmon" if species=="chinook" else "rockfish")
            page.get_by_label("Target species").select_option(species)
            page.get_by_role("button", name="Add species").click()
        copper = page.locator('[data-catch-species="copper-rockfish"]')
        expect(copper).to_contain_text("1 under sublimit")
        add_copper = copper.get_by_role("button", name="Add retained Copper rockfish")
        add_copper.click()
        expect(copper).to_contain_text("Sublimit reached")
        add_copper.click()
        expect(copper).to_contain_text("Limit exceeded · 2 / 1")
        for _ in range(8):
            page.get_by_role("button", name="Add retained Blue rockfish").click()
        expect(page.locator("#catch-combined")).to_contain_text("10 / 10 · Limit reached")
        page.get_by_role("button", name="Add retained Blue rockfish").click()
        expect(page.locator("#catch-combined")).to_contain_text("11 / 10 · Limit exceeded")
        blue = page.locator('[data-catch-species="blue-rockfish"]')
        blue.get_by_role("button", name="Enlarge Blue rockfish photo").click()
        expect(page.get_by_role("dialog", name="Blue rockfish")).to_be_visible()
        page.get_by_role("button", name="Close photo").click()
        quillback = page.locator('[data-catch-species="quillback-rockfish"]')
        expect(quillback).to_contain_text("Retention prohibited")
        quillback.get_by_role("button", name="Add retained Quillback rockfish").click()
        expect(quillback).to_contain_text("Limit exceeded · 1 / 0")
        expect(page.locator('[data-catch-species="chinook"]')).to_contain_text("Season closed")
        copper.get_by_text("Released · 0", exact=True).click()
        copper.get_by_role("button", name="Add released Copper rockfish").click()
        expect(copper.get_by_text("Released · 1", exact=True)).to_be_visible()
        expect(page.locator("#catch-combined")).to_contain_text("12 / 10")
        page.evaluate("window.catchNow=Date.parse('2026-12-08T20:00:00Z')")
        copper.get_by_role("button", name="Remove retained Copper rockfish").click()
        expect(page.locator("#catch-combined")).to_contain_text("Verified allowance unavailable")
        expect(copper).not_to_contain_text("sublimit")
        page.evaluate("""() => {
            window.catchNow=Date.parse('2026-11-28T20:00:00Z');
            localStorage.setItem('marinecastFishingLog',JSON.stringify([
                {tripId:'previous',date:'2026-11-28',location:'Pier',species:'Sunset rockfish',count:2,
                 catches:[{id:'sunset-rockfish',name:'Sunset rockfish',groundfish:'Vermilion and sunset rockfish',retained:2,released:0}]}
            ]));
        }""")
        page.get_by_label("Species category").select_option("rockfish")
        page.get_by_label("Target species").select_option("vermilion-rockfish")
        page.get_by_role("button", name="Add species").click()
        vermilion = page.locator('[data-catch-species="vermilion-rockfish"]')
        expect(vermilion).to_contain_text("Sublimit reached · 2 / 2")
        vermilion.get_by_role("button", name="Add retained Vermilion rockfish").click()
        expect(vermilion).to_contain_text("Limit exceeded · 3 / 2")

    def test_bay_boat_combined_warning_survives_collapsing_rockfish(self):
        page = self.page
        page.add_init_script("Date.now=()=>Date.parse('2026-11-28T20:00:00Z')")
        page.goto(self.url+"#catch")
        page.get_by_label("Trip location").select_option("0")
        page.get_by_label("Trip date (Pacific)").fill("2026-11-28")
        page.get_by_label("Regulatory waters").select_option("bay")
        page.get_by_label("Trip groundfish method").select_option("boat")
        page.get_by_role("button",name="Start trip").click()
        categories = page.get_by_label("Species category")
        expect(categories.locator("option")).to_have_text([
            "Choose a category","Rockfish","Salmon","Halibut","Sturgeon","Lingcod","Striped Bass","Other supported species"])
        expect(page.get_by_label("Target species")).to_be_hidden()
        categories.select_option("rockfish")
        species = page.get_by_label("Target species")
        expect(species.locator('option[value="gopher-rockfish"]')).to_have_count(1)
        expect(species.locator('option[value="cabezon"]')).to_have_count(0)
        species.select_option("black-rockfish")
        page.get_by_role("button",name="Add species").click()
        cap = page.locator("#catch-combined")
        expect(cap).to_have_attribute("data-state","below")
        for _ in range(10):
            page.get_by_role("button",name="Add retained Black rockfish").click()
        expect(cap).to_have_attribute("data-state","reached")
        for _ in range(2):
            page.get_by_role("button",name="Add retained Black rockfish").click()
        expect(cap).to_have_attribute("data-state","exceeded")
        expect(cap).to_contain_text("12 / 10 · Limit exceeded")
        page.locator("#catch-rockfish-title").click()
        expect(page.get_by_role("button",name="Add retained Black rockfish")).to_be_hidden()
        expect(cap).to_be_visible()
        for category, choice, fish in [("other","cabezon","Cabezon"),
                ("other","kelp-greenling","Kelp greenling"),("lingcod",None,"Lingcod")]:
            categories.select_option(category)
            if choice:
                species.select_option(choice)
            page.get_by_role("button",name="Add species").click()
            page.get_by_role("button",name=f"Add retained {fish}").click()
        expect(cap).to_contain_text("14 / 10")

    def test_species_picker_lists_closed_salmon_and_marks_duplicates(self):
        page = self.page
        page.add_init_script("Date.now=()=>Date.parse('2026-11-28T20:00:00Z')")
        page.goto(self.url+"#catch")
        page.get_by_label("Trip location").select_option("2")
        page.get_by_label("Trip date (Pacific)").fill("2026-11-28")
        page.get_by_label("Regulatory waters").select_option("sf")
        page.get_by_role("button",name="Start trip").click()
        category = page.get_by_label("Species category")
        target = page.get_by_label("Target species")
        add = page.get_by_role("button",name="Add species")
        groups = {
            "salmon": {"chinook","coho"}, "halibut": {"ca-halibut","pacific-halibut"},
            "sturgeon": {"white-sturgeon","green-sturgeon"},
            "other": {"cabezon","kelp-greenling","rock-greenling","leopard-shark","dungeness-crab"},
            "rockfish": {"black-rockfish","black-and-yellow-rockfish","blue-rockfish","bocaccio",
                         "bronzespotted-rockfish","canary-rockfish","china-rockfish","copper-rockfish",
                         "cowcod","gopher-rockfish","olive-rockfish","quillback-rockfish",
                         "sunset-rockfish","unidentified-rockfish","vermilion-rockfish",
                         "yelloweye-rockfish","yellowtail-rockfish"},
            "lingcod": {"lingcod"}, "striped-bass": {"striped-bass"},
        }
        for key, expected in groups.items():
            category.select_option(key)
            self.assertEqual(set(target.locator('option:not([value=""])').evaluate_all("(items)=>items.map(o=>o.value)")),expected)
        for key, title, warning in [
            ("chinook","Chinook Salmon (King Salmon)","Season closed"),
            ("coho","Coho Salmon (Silver Salmon)","Retention prohibited"),
        ]:
            category.select_option("salmon")
            target.select_option(key)
            add.click()
            row = page.locator(f'[data-catch-species="{key}"]')
            expect(row).to_contain_text(warning)
            expect(target.locator(f'option[value="{key}"]')).to_have_text(title+" · Already added")
            expect(target.locator(f'option[value="{key}"]')).to_be_disabled()
            expect(add).to_be_disabled()
            page.locator("#catch-add").evaluate("""(form,key)=>{
                form.querySelector('#catch-species').value=key;
                form.dispatchEvent(new Event('submit',{cancelable:true}));
            }""",key)
            expect(row).to_have_count(1)
            row.get_by_text("Released · 0").click()
            row.get_by_role("button",name="Add released "+title).click()
            expect(row.get_by_text("Released · 1")).to_be_visible()
        category.select_option("lingcod")
        add.click()
        expect(page.locator("#catch-picker-note")).to_contain_text("already added")
        expect(add).to_be_disabled()

    def test_home_tracker_card_resumes_same_trip_and_shows_current_warnings(self):
        page = self.page
        page.add_init_script("window.catchNow=Date.parse('2026-11-28T20:00:00Z'); Date.now=()=>window.catchNow")
        page.goto(self.url)
        card = page.locator("#home-catch")
        for width in (320,1280):
            page.set_viewport_size({"width":width,"height":850})
            self.assertTrue(card.evaluate("""el=>el.previousElementSibling.id==='tripsetup' &&
                el.nextElementSibling.id==='overview' && document.documentElement.scrollWidth===innerWidth"""))
            expect(card.locator(".feature-icon")).to_have_css("width","28px")
            expect(card.locator(".feature-icon")).to_have_css("height","28px")
        expect(card.locator("#home-catch-summary")).to_be_hidden()
        card.get_by_role("link",name="Start Tracking Catch").click()
        self.assertIsNone(page.evaluate("localStorage.getItem('marinecastCatchTrip')"))
        page.get_by_label("Trip location").select_option("2")
        page.get_by_label("Trip date (Pacific)").fill("2026-11-28")
        page.get_by_label("Regulatory waters").select_option("sf")
        page.get_by_label("Trip groundfish method").select_option("boat")
        page.get_by_role("button",name="Start trip").click()
        page.get_by_label("Species category").select_option("rockfish")
        page.get_by_label("Target species").select_option("copper-rockfish")
        page.get_by_role("button",name="Add species").click()
        page.get_by_role("button",name="Add retained Copper rockfish").click()
        page.get_by_text("Released · 0",exact=True).click()
        page.get_by_role("button",name="Add released Copper rockfish").click()
        saved = page.evaluate("localStorage.getItem('marinecastCatchTrip')")
        page.locator('[data-nav="home"]').click()
        expect(card.locator("#home-catch-totals")).to_have_text("1 retained · 1 released")
        expect(card.locator("#home-catch-warnings li")).to_have_text("Copper rockfish · Sublimit reached · 1 / 1")
        card.get_by_role("link",name="Resume Catch Tracker").click()
        self.assertEqual(page.evaluate("localStorage.getItem('marinecastCatchTrip')"),saved)
        page.evaluate("window.catchNow=Date.parse('2026-12-08T20:00:00Z')")
        page.locator('[data-nav="home"]').click()
        expect(card.locator("#home-catch-warnings")).to_contain_text("Verified allowance unavailable")
        expect(card.locator("#home-catch-warnings")).not_to_contain_text("Sublimit reached")
        page.reload()
        expect(card.get_by_role("link",name="Resume Catch Tracker")).to_be_visible()
        expect(card.locator("#home-catch-totals")).to_have_text("1 retained · 1 released")
        page.locator("body").evaluate("(body)=>body.classList.add('light')")
        expect(card).to_have_css("background-color","rgb(245, 250, 252)")
        card.get_by_role("link",name="Resume Catch Tracker").click()
        page.get_by_role("button",name="Complete trip").click()
        page.locator('[data-nav="home"]').click()
        expect(card.get_by_role("link",name="Review Completed Trip")).to_be_visible()

    def test_primary_navigation_is_reachable_without_horizontal_overflow(self):
        for width in (320,1440):
            with self.subTest(width=width):
                page = self.page
                page.set_viewport_size({"width":width,"height":850})
                page.goto(self.url)
                nav = page.get_by_role("navigation",name="Main navigation")
                for route in ("map","forecast","mpa","rules","more","home"):
                    tab = nav.locator(f'[data-nav="{route}"]')
                    tab.click()
                    expect(tab).to_have_attribute("aria-current","page")
                    expect(page.locator(f'.app-page[data-page="{route}"]')).to_be_visible()
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth===innerWidth"))
                    self.assertTrue(tab.evaluate("""el=> {
                        const text=document.createRange();
                        text.selectNode(el.lastChild);
                        const label=text.getBoundingClientRect(),box=el.getBoundingClientRect();
                        return label.left>=box.left-1 && label.right<=box.right+1;
                    }"""))

    def test_weather_comparison_is_a_deliberate_private_external_link(self):
        page = self.page
        outgoing = []
        def capture(route):
            outgoing.append((route.request.url,route.request.headers))
            route.fulfill(status=200,body="External forecast fixture")
        page.context.route("https://windy.com/**",capture)
        page.goto(self.url)
        expect(page.get_by_role("link",name="Open Windy.com")).to_have_count(0)
        for width in (320,1280):
            page.set_viewport_size({"width":width,"height":850})
            page.goto(self.url+"#forecast")
            expect(page.get_by_role("link",name="Open Windy.com")).to_have_count(0)
            page.evaluate("location.hash='locations'")
            card = page.locator(".forecast-comparison")
            expect(card).to_be_visible()
            expect(card.get_by_role("heading",name="Compare forecasts")).to_be_visible()
            expect(card).to_contain_text("External website. Not affiliated with MarineCast.")
            self.assertTrue(card.evaluate("(el)=>el===document.querySelector('#page-map').lastElementChild && document.querySelector('#locations').getBoundingClientRect().bottom<=el.getBoundingClientRect().top && el.getBoundingClientRect().right<=innerWidth"))
            expect(card.locator("iframe,img")).to_have_count(0)
            expect(card.locator(".feature-icon")).to_have_css("width","28px")
            expect(card.locator(".feature-icon")).to_have_css("height","28px")
            expect(card.locator(".feature-external-icon")).to_have_css("width","16px")
            expect(card.locator(".feature-external-icon")).to_have_css("height","16px")
            page.get_by_role("button",name="Expand",exact=True).click()
            expect(card).to_be_hidden()
            expect(page.get_by_role("link",name="Open Windy.com")).to_have_count(0)
            expect(page.locator("#map")).to_be_visible()
            page.get_by_role("button",name="Close",exact=True).click()
            expect(card).to_be_visible()
        page.locator("body").evaluate("(body)=>body.classList.add('light')")
        expect(card.get_by_role("link")).to_have_css("color","rgb(255, 255, 255)")
        self.assertEqual(outgoing,[])
        link = card.get_by_role("link",name="Open Windy.com")
        expect(link).to_have_attribute("href","https://windy.com")
        expect(link).to_have_attribute("rel","noopener noreferrer")
        with page.expect_popup() as popup:
            link.click()
        popup.value.wait_for_load_state()
        self.assertEqual(len(outgoing),1)
        self.assertEqual(outgoing[0][0],"https://windy.com/")
        self.assertNotIn("referer",outgoing[0][1])

    def test_catch_tracker_keeps_photos_and_totals_stable(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.add_init_script("""localStorage.setItem('marinecastFishingLog',JSON.stringify([
            {tripId:'saved',date:'2026-11-27',location:'Pier',species:'Blue rockfish',count:1}
        ]))""")
        page.goto(self.url+"#catch")
        completed = page.evaluate("localStorage.marinecastFishingLog")
        page.get_by_role("button", name="Start trip").click()
        for species in ("blue-rockfish","bocaccio","quillback-rockfish","chinook"):
            page.get_by_label("Species category").select_option("salmon" if species=="chinook" else "rockfish")
            page.get_by_label("Target species").select_option(species)
            page.get_by_role("button", name="Add species").click()
        row = page.locator('[data-catch-species="blue-rockfish"]')
        image = row.get_by_role("img")
        image.scroll_into_view_if_needed()
        expect(image).to_have_js_property("naturalWidth",1200)
        image.evaluate("(img) => window.originalFishPhoto = img")
        image_before = image.bounding_box()
        heading_before = row.get_by_role("heading").bounding_box()
        self.assertLess(image_before["x"]+image_before["width"], heading_before["x"])
        row.get_by_role("button", name="Add retained Blue rockfish").click()
        row.get_by_text("Released · 0", exact=True).click()
        row.get_by_role("button", name="Add released Blue rockfish").click()
        expect(page.locator("#catch-totals")).to_have_text("1 retained · 1 released this trip")
        self.assertTrue(image.evaluate("(img) => img === window.originalFishPhoto && img.complete"))
        page.locator('[data-nav="home"]').click()
        page.get_by_role("link", name="Resume Catch Tracker").click()
        expect(row.get_by_text("Released · 1", exact=True)).to_be_visible()
        self.assertTrue(image.evaluate("(img) => img === window.originalFishPhoto"))
        page.locator('[data-catch-species="chinook"]').evaluate("(el) => el.scrollIntoView({block:'end'})")
        summary = page.locator("#catch-summary")
        self.assertTrue(summary.evaluate("(el) => {const r=el.getBoundingClientRect(); return scrollY>80 && r.top>=-1 && r.top<=25}"))
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
        page.locator("body").evaluate("(body) => body.classList.add('light')")
        expect(summary).to_have_css("background-color","rgb(245, 250, 252)")
        empty = page.locator('[data-catch-species="bocaccio"]')
        empty.get_by_role("button", name="Remove species Bocaccio").click()
        expect(empty).to_have_count(0)
        page.get_by_label("Species category").select_option("rockfish")
        expect(page.locator('#catch-species option[value="bocaccio"]')).to_have_count(1)
        page.once("dialog",lambda dialog:dialog.dismiss())
        row.get_by_role("button", name="Remove species Blue rockfish").click()
        expect(page.locator("#catch-totals")).to_have_text("1 retained · 1 released this trip")
        page.once("dialog",lambda dialog:dialog.accept())
        row.get_by_role("button", name="Remove species Blue rockfish").click()
        expect(row).to_have_count(0)
        expect(page.locator("#catch-combined")).to_contain_text("0 retained")
        page.get_by_label("Target species").select_option("blue-rockfish")
        page.get_by_role("button", name="Add species").click()
        expect(row).to_have_count(1)
        expect(page.locator("#catch-totals")).to_have_text("0 retained · 0 released this trip")
        self.assertEqual(page.evaluate("localStorage.marinecastFishingLog"),completed)

    def test_complete_backup_moves_between_origins_and_viewports(self):
        source = self.browser.new_context(viewport={"width":1280,"height":850},service_workers="block")
        self.addCleanup(source.close)
        page = source.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url+"#backups")
        sample = {
            "marinecastCustomSpots": [["Private reef",37.123456789,-122.234567891,""]],
            "marineIQfavorites":[0,13],
            "marinecastFavoriteSpecies":["chinook"],
            "marinecastFishingLog":[
                {"date":DAY,"location":"Private reef","species":"Lingcod","count":2,
                 "notes":"Private note","conditions":{"type":"Forecast, not observed"}},
                {"date":DAY,"location":"Private reef","species":"Copper rockfish","count":3,"tripId":"completed-trip",
                 "catches":[{"id":"copper-rockfish","name":"Copper rockfish","groundfish":"Copper rockfish","retained":1,"released":2}]},
            ],
            "marinecastCatchTrip":{
                "version":1,"id":"source-active-trip","state":"active","date":DAY,"region":"sf","method":"boat",
                "location":{"name":"Private reef","latitude":37.123456789,"longitude":-122.234567891,"suggested":""},
                "catches":[{"id":"blue-rockfish","name":"Blue rockfish","groundfish":"Blue rockfish","retained":3,"released":4}]
            },
            "marinecastLastSpot":["Private reef",37.123456789,-122.234567891],
            "marinecastRecentPlaces":[["Nearby spot",37.3,-122.4]],
        }
        prefs = {"marinecastAppearance":"light","marinecastRulesRegion":"sf","marinecastHeatOpacity":"43",
                 "marinecastWindFlow":"false","marinecastCurrentFlow":"false","marinecastWindLabels":"false",
                 "marinecastWindHeat":'{"Wind":false}'}
        page.evaluate("([data,prefs])=>{for(const [k,v] of Object.entries(data))localStorage.setItem(k,JSON.stringify(v)); for(const [k,v] of Object.entries(prefs))localStorage.setItem(k,v)}",[sample,prefs])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)/"backup.json"
        with page.expect_download() as download:
            page.get_by_role("button",name="Export full backup (JSON)").click()
        download.value.save_as(path)
        payload = json.loads(path.read_text())
        self.assertEqual(payload["statistics"]["fishRecorded"],5)
        self.assertEqual(payload["statistics"]["loggedEntries"],2)
        self.assertEqual(payload["preferences"],prefs)
        self.assertTrue(payload["locations"][0]["id"])
        self.assertTrue(all(row["id"] for row in payload["entries"]))

        second = ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Handler,directory=str(ROOT)))
        threading.Thread(target=second.serve_forever,daemon=True).start()
        self.addCleanup(second.server_close)
        self.addCleanup(second.shutdown)
        other = self.browser
        if os.environ.get("MARINECAST_CROSS_BROWSER")=="1":
            other = self.playwright.webkit.launch()
            self.addCleanup(other.close)
            self.assertEqual(self.browser.browser_type.name,"chromium")
            self.assertEqual(other.browser_type.name,"webkit")
        dest = other.new_context(**self.playwright.devices["iPhone 13"],service_workers="block")
        self.addCleanup(dest.close)
        restored = dest.new_page()
        restored.route("https://**/*",self.mock_provider)
        restored.goto(f"http://127.0.0.1:{second.server_port}/#backups")
        self.assertIsNone(restored.evaluate("localStorage.getItem('marinecastCustomSpots')"))
        offset = len(self.requests)
        restored.locator("#restore").set_input_files(path)
        expect(restored.locator("#restore-summary")).to_contain_text("2 fishing log entries to add")
        self.assertIsNone(restored.evaluate("localStorage.getItem('marinecastFishingLog')"))
        restored.get_by_text("Apply backup preferences to this device").click()
        restored.get_by_role("button",name="Restore backup",exact=True).click()
        expect(restored.locator("#backup-status")).to_have_text("Backup merged into this device.")
        self.assertEqual(len(self.requests),offset)
        storage = restored.evaluate("({json:Object.fromEntries(Object.keys(localStorage).map(k=>[k,localStorage.getItem(k)]))}).json")
        locations = json.loads(storage["marinecastCustomSpots"])
        self.assertEqual(locations[0][1:3],sample["marinecastCustomSpots"][0][1:3])
        self.assertEqual(locations[0][4],payload["locations"][0]["id"])
        self.assertEqual(json.loads(storage["marinecastFishingLog"]),payload["entries"])
        for key in ("marineIQfavorites","marinecastFavoriteSpecies","marinecastCatchTrip","marinecastLastSpot","marinecastRecentPlaces"):
            self.assertEqual(json.loads(storage[key]),sample[key])
        for key,value in prefs.items():
            self.assertEqual(storage[key],value)
        restored.locator("#restore").set_input_files(path)
        expect(restored.locator("#restore-summary")).to_contain_text("0 fishing log entries to add · 2 already present")
        expect(restored.locator("#restore-summary")).to_contain_text("0 saved locations to add · 1 already present")
        expect(restored.locator("#restore-summary")).to_contain_text("Trip already present")
        expect(restored.locator("#restore-trip-option")).to_be_hidden()
        restored.get_by_role("button",name="Cancel restore").click()
        restored.goto(f"http://127.0.0.1:{second.server_port}/#catch")
        expect(restored.get_by_label("Blue rockfish retained count")).to_have_text("3")
        expect(restored.get_by_text("Released · 4")).to_be_visible()

    def test_restore_legacy_validation_conflict_and_local_deletion(self):
        page = self.page
        page.goto(self.url+"#backups")
        def choose(data):
            page.locator("#restore").set_input_files({"name":"backup.json","mimeType":"application/json",
                                                     "buffer":json.dumps(data).encode()})
        old = {"date":DAY,"location":"Pier","species":"Halibut","count":1}
        page.evaluate("row=>localStorage.setItem('marinecastFishingLog',JSON.stringify([row]))",old)
        choose({"version":1,"entries":[old],"custom":[["Bad",91,0]],"fav":[]})
        expect(page.locator("#backup-status")).to_contain_text("Invalid saved locations")
        self.assertEqual(json.loads(page.evaluate("localStorage.marinecastFishingLog")),[old])
        choose({"version":1,"entries":[old,{"date":DAY,"location":"Jetty","species":"Lingcod","count":1}],
                "custom":[["Legacy reef",37.1,-122.3,""],["Duplicate label",37.1,-122.3,""]],"fav":[13,14]})
        expect(page.locator("#restore-summary")).to_contain_text("1 fishing log entries to add · 1 already present")
        expect(page.locator("#restore-summary")).to_contain_text("1 saved locations to add · 1 already present")
        page.get_by_role("button",name="Restore backup",exact=True).click()
        expect(page.locator("#backup-status")).to_contain_text("Backup merged")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastFishingLog).length"),2)
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marineIQfavorites)"),[13])
        choose([old])
        expect(page.locator("#restore-summary")).to_contain_text("0 fishing log entries to add · 1 already present")
        page.get_by_role("button",name="Cancel restore").click()
        draft={"version":1,"id":"local-trip","state":"active","date":DAY,"region":"bay","method":"boat",
               "location":{"name":"Pier","latitude":37.9,"longitude":-122.4},"catches":[]}
        page.evaluate("trip=>localStorage.setItem('marinecastCatchTrip',JSON.stringify(trip))",draft)
        choose({"version":2,"format":"marinecast-backup","entries":[],"locations":[],
                "favorites":{"locations":[],"species":[]},"activeTrip":{**draft,"id":"imported-trip"},
                "lastLocation":None,"recentPlaces":[],"preferences":{}})
        expect(page.locator("#restore-summary")).to_contain_text("Keep the current trip")
        page.get_by_text("Replace the current Catch Tracker trip with the backup trip").click()
        expect(page.locator("#restore-summary")).to_contain_text("Replace the current trip with the backup trip")
        page.get_by_role("button",name="Restore backup",exact=True).click()
        expect(page.locator("#backup-status")).to_contain_text("Backup merged")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastCatchTrip).id"),"imported-trip")
        page.get_by_text("Delete personal data",exact=True).click()
        page.once("dialog",lambda dialog:dialog.accept())
        page.get_by_role("button",name="Delete MarineCast data from this browser").click()
        expect(page.locator("#backup-status")).to_contain_text("Personal data removed")
        self.assertTrue(page.evaluate("""['marinecastFishingLog','marinecastCustomSpots','marineIQfavorites',
            'marinecastCatchTrip','marinecastFavoriteSpecies'].every(key=>localStorage.getItem(key)===null)"""))

    def test_storage_quota_keeps_unsaved_log_in_recovery_backup(self):
        context = self.context
        if self.browser.browser_type.name != "webkit":
            context = self.browser.new_context(viewport={"width":1280,"height":850}, service_workers="block")
            self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url+"#log")
        # Find the real per-origin quota from inside the browser, leaving less than one log entry free.
        with_quota = page.evaluate("""() => {
            const storage=localStorage;
            let low=0, high=16*1024*1024;
            while(high-low>1){
                const middle=Math.floor((low+high)/2);
                try {storage.setItem('test-quota-fill','x'.repeat(middle));low=middle;}
                catch(error){if(error.name!=='QuotaExceededError')throw error;high=middle;}
            }
            return {used:low,limited:high<16*1024*1024};
        }""")
        self.assertTrue(with_quota["limited"])
        page.locator("#logspecies").fill("Recovery sample")
        page.locator("#lognotes").fill("This entry is deliberately larger than the space left in storage.")
        page.get_by_role("button",name="Save fishing log entry").click()
        expect(page.locator("#storage-warning")).to_be_visible()
        expect(page.locator("#log-save-status")).to_contain_text("Entry kept in this tab")
        expect(page.locator("#logentries")).to_contain_text("Recovery sample")
        self.assertIsNone(page.evaluate("localStorage.getItem('marinecastFishingLog')"))
        with page.expect_download() as recovery:
            page.get_by_role("button",name="Export recovery backup").click()
        payload=json.loads(Path(recovery.value.path()).read_text())
        self.assertEqual(recovery.value.suggested_filename,"marinecast-recovery.json")
        self.assertEqual(payload["entries"][0]["species"],"Recovery sample")
        self.assertIn("marinecastFishingLog",payload["recovery"]["unsavedKeys"])
        page.goto(self.url+"#backups")
        with page.expect_download() as complete:
            page.get_by_role("button",name="Export full backup (JSON)").click()
        self.assertEqual(json.loads(Path(complete.value.path()).read_text())["entries"],payload["entries"])
        expect(page.locator("#backup-status")).to_contain_text("Recovery backup exported")

        second=ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Handler,directory=str(ROOT)))
        threading.Thread(target=second.serve_forever,daemon=True).start()
        self.addCleanup(second.server_close)
        self.addCleanup(second.shutdown)
        other=context.new_page()
        other.route("https://**/*",self.mock_provider)
        other.goto(f"http://127.0.0.1:{second.server_port}/#backups")
        other.locator("#restore").set_input_files(recovery.value.path())
        expect(other.locator("#restore-summary")).to_contain_text("1 fishing log entries to add")
        other.get_by_role("button",name="Restore backup",exact=True).click()
        expect(other.locator("#backup-status")).to_contain_text("Backup merged")
        self.assertEqual(other.evaluate("JSON.parse(localStorage.marinecastFishingLog)[0].species"),"Recovery sample")
        other.close()

        page.evaluate("localStorage.removeItem('test-quota-fill')")
        page.get_by_role("button",name="Retry saving").click()
        expect(page.locator("#storage-warning")).to_be_hidden()
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastFishingLog)"),payload["entries"])

    def test_silent_storage_writes_are_detected_for_trip_favorites_and_preferences(self):
        page = self.page
        page.add_init_script("""Object.defineProperty(navigator, 'geolocation', {value:{
            getCurrentPosition(success) {success({coords:{latitude:38.12,longitude:-121.70}});}
        }})""")
        page.goto(self.url+"#catch")
        page.evaluate("""() => {
            window.startStorageWrite=Storage.prototype.setItem;
            Storage.prototype.setItem=function(key,value){
                if(['marinecastCatchTrip','marinecastFavoriteSpecies','marineIQfavorites',
                    'marinecastAppearance','marinecastCustomSpots'].includes(key))return;
                return startStorageWrite.call(this,key,value);
            };
        }""")
        page.get_by_role("button",name="Start trip",exact=True).click()
        page.get_by_label("Species category").select_option("lingcod")
        page.get_by_role("button",name="Add species").click()
        page.get_by_role("button",name="Add retained Lingcod").click()
        page.get_by_text("Released · 0",exact=True).click()
        page.get_by_role("button",name="Add released Lingcod").click()
        expect(page.locator("#catch-status")).to_contain_text("Trip changes are in this tab")
        self.assertIsNone(page.evaluate("localStorage.getItem('marinecastCatchTrip')"))
        page.goto(self.url+"#overview")
        page.get_by_role("button",name="Use my location",exact=True).click()
        expect(page.locator("#gpsstatus")).to_contain_text("GPS location kept in this tab")
        page.get_by_role("button",name="Save favorite",exact=True).click()
        page.goto(self.url+"#rules")
        page.get_by_role("searchbox").fill("white sturgeon")
        page.get_by_role("button",name="Favorite White sturgeon",exact=True).click()
        page.goto(self.url+"#settings")
        page.locator("#appearance").select_option("light")
        expect(page.locator("#storage-warning")).to_be_visible()
        with page.expect_download() as rescue:
            page.get_by_role("button",name="Export recovery backup").click()
        data=json.loads(Path(rescue.value.path()).read_text())
        self.assertEqual((data["activeTrip"]["catches"][0]["retained"],data["activeTrip"]["catches"][0]["released"]),(1,1))
        self.assertEqual(data["favorites"]["species"],["white-sturgeon"])
        self.assertEqual(data["favorites"]["locations"],[data["locations"][0]["id"]])
        self.assertEqual((data["locations"][0]["latitude"],data["locations"][0]["longitude"]),(38.12,-121.70))
        self.assertEqual(data["preferences"]["marinecastAppearance"],"light")
        page.evaluate("() => { Storage.prototype.setItem=window.startStorageWrite; }")
        page.get_by_role("button",name="Retry saving").click()
        expect(page.locator("#storage-warning")).to_be_hidden()
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastCatchTrip)"),data["activeTrip"])
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastCustomSpots)[0][4]"),data["locations"][0]["id"])

    def test_retry_does_not_overwrite_a_concurrent_saved_log(self):
        page=self.page
        page.goto(self.url+"#log")
        page.evaluate("""() => {
            window.startStorageWrite=Storage.prototype.setItem;
            Storage.prototype.setItem=function(key,value) {
                if(key==='marinecastFishingLog')throw Error('Failure fixture');
                return startStorageWrite.call(this,key,value);
            };
        }""")
        page.locator("#logspecies").fill("Tab-only sample")
        page.get_by_role("button",name="Save fishing log entry").click()
        saved=[{"id":"other-tab-log","date":DAY,"location":"Pier","species":"Other tab sample","count":1}]
        other=self.context.new_page()
        other.route("https://**/*",self.mock_provider)
        other.goto(self.url+"#settings")
        other.evaluate("rows=>localStorage.setItem('marinecastFishingLog',JSON.stringify(rows))",saved)
        page.evaluate("() => { Storage.prototype.setItem=window.startStorageWrite; }")
        page.get_by_role("button",name="Retry saving").click()
        expect(page.locator("#storage-warning")).to_contain_text("Saved data changed in another tab")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastFishingLog)"),saved)
        with page.expect_download() as local:
            page.get_by_role("button",name="Export recovery backup").click()
        with page.expect_download() as disk:
            page.get_by_role("button",name="Export saved copy").click()
        self.assertEqual(json.loads(Path(local.value.path()).read_text())["entries"][0]["species"],"Tab-only sample")
        self.assertEqual(json.loads(Path(disk.value.path()).read_text())["entries"],saved)

    def test_restore_write_failure_preserves_existing_data(self):
        page = self.page
        page.goto(self.url+"#backups")
        existing={"date":DAY,"location":"Pier","species":"Halibut","count":2}
        page.evaluate("row=>localStorage.setItem('marinecastFishingLog',JSON.stringify([row]))",existing)
        incoming={"version":1,"entries":[{**existing,"location":"Reef"}],"custom":[["Reef",37,-122]],"fav":[13]}
        page.locator("#restore").set_input_files({"name":"backup.json","mimeType":"application/json",
                                                 "buffer":json.dumps(incoming).encode()})
        expect(page.locator("#restore-summary")).to_contain_text("1 saved locations to add")
        page.evaluate("""() => {
            const original=Storage.prototype.setItem;
            Storage.prototype.setItem=function(key,value){
                if(key==='marinecastCustomSpots'){
                    Storage.prototype.setItem=original;
                    throw new DOMException('Simulated quota failure','QuotaExceededError');
                }
                return original.call(this,key,value);
            };
        }""")
        page.get_by_role("button",name="Restore backup",exact=True).click()
        expect(page.locator("#backup-status")).to_contain_text("Restore could not be saved")
        self.assertEqual(json.loads(page.evaluate("localStorage.marinecastFishingLog")),[existing])
        self.assertIsNone(page.evaluate("localStorage.getItem('marinecastCustomSpots')"))
        self.assertIsNone(page.evaluate("localStorage.getItem('marinecastDataRestoreJournal')"))

    def test_restore_journal_rolls_back_an_interrupted_import(self):
        self.page.add_init_script("""(() => {
            const old=JSON.stringify([{date:'2026-07-15',location:'Pier',species:'Halibut',count:2}]);
            localStorage.setItem('marinecastFishingLog','[]');
            localStorage.setItem('marinecastCustomSpots',JSON.stringify([['Partial import',37,-122,'']]));
            localStorage.setItem('marinecastDataRestoreJournal',JSON.stringify({
                marinecastFishingLog:old,marinecastCustomSpots:null
            }));
        })()""")
        self.page.goto(self.url+"#log")
        expect(self.page.locator("#logentries")).to_contain_text("Halibut · 2 caught")
        self.assertIsNone(self.page.evaluate("localStorage.getItem('marinecastCustomSpots')"))
        self.assertIsNone(self.page.evaluate("localStorage.getItem('marinecastDataRestoreJournal')"))

    def test_catch_tracker_persists_offline_and_log_save_is_idempotent(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.add_init_script("""if (!localStorage.getItem('marinecastFishingLog')) {
            localStorage.setItem('marinecastFishingLog',JSON.stringify([
              {date:'2026-11-27',location:'Saved spot',species:'Halibut',count:2}
            ]));
        }""")
        page.goto(self.url+"#more")
        page.wait_for_function("Boolean(navigator.serviceWorker.controller)")
        page.get_by_role("link", name="Catch Tracker").click()
        page.get_by_role("button", name="Start trip").click()
        page.get_by_label("Species category").select_option("sturgeon")
        page.get_by_label("Target species").select_option("white-sturgeon")
        page.get_by_role("button", name="Add species").click()
        self.addCleanup(setattr, self.server, "offline_app", False)
        self.server.offline_app = True
        page.get_by_role("button", name="Add retained White sturgeon").click()
        self.assertTrue(page.goto(self.url + "offline-check#catch", wait_until="domcontentloaded").ok)
        page.get_by_role("button", name="Add retained White sturgeon").click()
        expect(page.get_by_label("White sturgeon retained count")).to_have_text("2")
        page.get_by_role("button", name="Complete trip").click()
        receipt = page.evaluate("localStorage.marinecastCatchTrip")
        page.get_by_role("button", name="Save trip to fishing log").click()
        expect(page.get_by_role("status").filter(has_text="Trip saved to your fishing log")).to_be_visible()
        # Reproduce the retry after the log was saved but the draft cleanup did not finish.
        page.evaluate("trip=>localStorage.setItem('marinecastCatchTrip',trip)", receipt)
        self.assertTrue(page.goto(self.url + "offline-check?retry=1#catch", wait_until="domcontentloaded").ok)
        page.get_by_role("button", name="Save trip to fishing log").click()
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("White sturgeon · 2 retained, 0 released")
        expect(page.locator("#logentries")).to_contain_text("Saved spot")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.marinecastFishingLog).length"),2)

    def test_species_photo_remains_tappable_for_all_season_statuses(self):
        # Exercise rendering with a controlled status matrix. Production rules stay unchanged.
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.add_init_script("Date.now = () => Date.parse('2026-11-28T20:00:00Z')")
        data = json.loads((ROOT / "fishing-rules.json").read_text())
        subjects = {
            "leopard-shark": "Leopard shark",
            "chinook": "Ocean Chinook (King Salmon)",
            "white-sturgeon": "White sturgeon",
        }
        for status, label in (("open", "Season open"), ("closed", "Closed"), ("retention", "No retention")):
            for species in subjects:
                data["entries"][species] = [{
                    "regions": ["sf"], "from": "2026-11-28", "through": "2026-11-28",
                    "verified": "2026-11-28", "reviewBy": "2026-11-28", "status": status, "rules": {},
                }]
            pattern = "**/fishing-rules.json?*"
            page.route(pattern, lambda route: route.fulfill(json=data))
            page.goto(self.url + f"?photo-test={status}#rules")
            page.get_by_role("button", name="Today", exact=True).click()
            page.get_by_label("Regulatory region").select_option("sf")
            search = page.get_by_role("searchbox")
            for species, title in subjects.items():
                row = next(row for row in data["species"] if row["id"] == species)
                search.fill(row["name"])
                card = page.locator(f'.rule-card[data-species="{species}"]')
                expect(card.locator(".rule-status")).to_have_text(label)
                button = card.get_by_role("button", name=f"Enlarge {title} photo")
                button.scroll_into_view_if_needed()
                expect(button.get_by_role("img")).to_have_js_property("naturalWidth", 400)
                button.click()
                dialog = page.get_by_role("dialog", name=title, exact=True)
                full = dialog.get_by_role("img")
                expect(full).to_have_attribute("src", row["image"]["full"])
                expect(full).to_have_css("object-fit", "contain")
                full_widths = {"leopard-shark": 1175, "chinook": 1110, "white-sturgeon": 1320}
                expect(full).to_have_js_property("naturalWidth", full_widths[species])
                expect(dialog.get_by_text("Photo: JLoveallFishing", exact=False)).to_be_visible()
                dialog.get_by_role("button", name="Close photo").click()
                expect(card).not_to_have_attribute("open", "")
            page.unroute(pattern)

    def test_photo_viewer_keeps_regulations_and_loads_detail_on_demand(self):
        page = self.page
        page.goto(self.url + "#rules")
        page.get_by_role("searchbox").fill("white sturgeon")
        card = page.locator('.rule-card[data-species="white-sturgeon"]')
        enlarge = card.get_by_role("button", name="Enlarge White sturgeon photo")
        dialog = page.get_by_role("dialog", name="White sturgeon")
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 780})
            expect(card).not_to_have_attribute("open", "")
            enlarge.click()
            expect(dialog).to_be_visible()
            image = dialog.get_by_role("img")
            self.assertTrue(image.evaluate("(image) => image.decode().then(() => image.naturalWidth > 0)"))
            expect(image).to_have_attribute("src", "./assets/rules/white-sturgeon.jpg")
            note = dialog.get_by_text("barbels closer to the snout tip", exact=False)
            expect(note).to_be_hidden()
            dialog.get_by_text("Identification tips", exact=True).click()
            expect(note).to_be_visible()
            expect(dialog.get_by_role("link", name="Identification guide")).to_be_visible()
            self.assertTrue(dialog.evaluate("(dialog) => dialog.getBoundingClientRect().right <= innerWidth"))
            dialog.get_by_role("button", name="Close photo").click()
            expect(dialog).to_be_hidden()
            expect(enlarge).to_be_focused()
            expect(card).not_to_have_attribute("open", "")
        page.locator("body").evaluate("(body) => body.classList.add('light')")
        enlarge.click()
        expect(dialog).to_have_css("background-color", "rgb(255, 255, 255)")
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        page.route("**/assets/rules/white-sturgeon.jpg", lambda route: route.abort())
        page.reload()
        page.get_by_role("searchbox").fill("white sturgeon")
        enlarge.click()
        expect(dialog.get_by_text("Photo unavailable.", exact=True)).to_be_visible()
        expect(dialog.get_by_text("Photo: JLoveallFishing", exact=False)).to_be_visible()

    def test_brannan_island_suggests_delta_without_rewriting_location(self):
        page = self.page
        label = "Brannan Island State Recreation Area, Sacramento County, California"
        page.add_init_script("""(() => {
            const label = """ + json.dumps(label) + """;
            localStorage.setItem('marinecastCustomSpots',JSON.stringify([[label,38.11,-121.70,'']]));
            localStorage.setItem('marinecastLastSpot',JSON.stringify([label,38.11,-121.70]));
        })()""")
        page.goto(self.url)
        option = page.locator("#spot option").filter(has_text=label)
        page.locator("#spot").select_option(value=option.get_attribute("value"))
        expect(page.locator("#pagecontext")).to_have_attribute("title", label)
        expect(page.locator("#pagecontext")).not_to_contain_text("Sacramento County")
        page.get_by_role("link", name="Rules", exact=True).click()
        expect(page.locator("#rules-context")).to_contain_text("Suggested region: Sacramento–San Joaquin Delta")
        page.get_by_label("Regulatory region").select_option("bay")
        expect(page.locator("#rules-context")).to_contain_text("Region mismatch")

    def test_published_wind_cell_support_and_close_zoom_reuse(self):
        self.published_geometry = True
        self.open_map()
        self.set_hour(0)
        result = self.page.evaluate("""() => {
            const shape = MarineMotion.publishedCell({type:'Polygon',coordinates:[[
                [-122.42,37.908],[-122.38,37.908],[-122.4,37.948],[-122.42,37.908]
            ]]}, point => map.project(point,9));
            const field = MarineMotion.cellField([{shape,speed:12,velocity:null}]);
            const center = map.project([37.92,-122.4],9);
            const outside = map.project([37.947,-122.381],9);
            return [field(center.x,center.y),field(outside.x,outside.y),field(center.x,center.y,true)];
        }""")
        self.assertEqual(result, [12,None,None])
        before = len(self.requests)
        self.page.evaluate("map.setView([37.928,-122.4],17,{animate:false})")
        self.page.wait_for_timeout(380)
        self.assertFalse(any(path.startswith(("/points/","/gridpoints/"))
                             for _,path,_ in self.requests[before:]))
        self.page.wait_for_function(self.heat_has_color)
        self.set_hour(1)
        expect(self.page.locator("#marineStatus")).to_contain_text("Readings unavailable")
        expect(self.page.locator(".marine-heat")).to_have_css("visibility", "hidden")
        self.page.wait_for_function("()=>!(" + self.heat_has_color + ")()")

    def test_expanded_desktop_wind_labels_cover_the_view(self):
        context = self.browser.new_context(viewport={"width":1440,"height":900},
                                           service_workers="block",reduced_motion="reduce")
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*",self.mock_provider)
        page.goto(self.url)
        page.locator("#day").fill(DAY)
        page.evaluate("location.hash='locations'")
        page.get_by_role("button",name="Expand",exact=True).click()
        expect(page.locator("#marineMapShell")).to_have_class("expanded")
        page.evaluate("map.setView([37.9,-122.25],9,{animate:false})")
        page.wait_for_function("""() => {
            const bounds = document.querySelector('#map').getBoundingClientRect();
            const labels = [...document.querySelectorAll('.marine-wind-pin')].filter(pin=>{
                const r=pin.getBoundingClientRect();
                return getComputedStyle(pin).visibility==='visible' &&
                    r.right>bounds.left && r.left<bounds.right && r.bottom>bounds.top && r.top<bounds.bottom;
            });
            const sectors=new Set(labels.map(pin=>{
                const r=pin.getBoundingClientRect();
                return Number(r.left>bounds.left+bounds.width/2)+2*Number(r.top>bounds.top+bounds.height/2);
            }));
            return labels.length>=3 && sectors.size>=2;
        }""")
        expect(page.locator("#marineRefresh")).to_be_enabled()

    def test_tap_wind_cell_discloses_missing_fields_and_rejects_unsupported_points(self):
        self.published_geometry = True
        self.open_map()
        self.set_hour(0)
        page = self.page
        page.evaluate("map.fire('click', {latlng: L.latLng(37.928, -122.4)})")
        popup = page.locator(".marine-inspection")
        expect(popup).to_contain_text("NWS modeled grid forecast")
        expect(popup).to_contain_text("Wind 12 MPH from 90°")
        expect(popup).to_contain_text("Gust Unavailable")
        self.set_hour(1)
        expect(popup).to_contain_text("Wind Unavailable")
        expect(popup).to_contain_text("Gust 25 MPH")
        self.set_hour(2)
        expect(popup).to_contain_text("No wind or gust was published for this forecast hour")
        self.set_hour(0)
        before=len(self.requests)
        page.evaluate("map.fire('click', {latlng: L.latLng(34.1, -119.2)})")
        expect(popup).to_contain_text("NWS forecast unavailable at this point")
        self.assertFalse(any(path.startswith("/points/") for _,path,_ in self.requests[before:]))
        page.evaluate("Date.now = () => performance.timeOrigin + performance.now() + 11 * 60000")
        self.set_hour(0)
        page.evaluate("""() => {
            const get = window.fetch;
            window.fetch = async (...args) => {
                if (String(args[0]).includes('/gridpoints/')) return new Response('{}',{status:503});
                return get(...args);
            };
        }""")
        page.evaluate("map.fire('click', {latlng: L.latLng(37.928, -122.4)})")
        expect(popup).to_contain_text("Stale NWS forecast")
        expect(popup).to_contain_text("Wind 12 MPH")

    def test_close_zoom_point_sur_uses_published_grid_without_point_requests(self):
        self.published_geometry = True
        self.open_map()
        page = self.page
        self.set_hour(0)
        expected = "/gridpoints/MTR/84,47"
        self.assertEqual(page.evaluate("MarinePublicWeather.resolve(36.5,-122.1)?.cell.path"), expected)
        before = len(self.requests)
        with page.expect_request(lambda request: urlparse(request.url).path == expected):
            page.evaluate("map.setView([36.5,-122.1],14,{animate:false})")
        expect(page.locator("#marineRefresh")).to_be_enabled()
        page.wait_for_function(self.heat_has_color)
        self.assertFalse(any(path.startswith("/points/") for _,path,_ in self.requests[before:]))

    def test_close_zoom_renders_supported_static_bearings_without_motion(self):
        page = self.page
        self.open_map()
        page.evaluate("map.setView([37.928,-122.4],13,{animate:false})")
        expect(page.locator("#marineRefresh")).to_be_enabled()
        page.wait_for_function("""() => {
            const c = document.querySelector('.marine-bearing');
            return c.getContext('2d').getImageData(0,0,c.width,c.height).data.some((v,i)=>i%4===3&&v>0);
        }""")
        expect(page.locator(".marine-flow:not(.marine-heat)")).to_have_css("visibility","hidden")
        page.locator("#marineLayer").select_option("Gusts")
        expect(page.locator(".marine-bearing")).to_have_css("visibility","hidden")

    def test_forecast_readouts_align_color_and_keep_independent_midnight_sliders(self):
        self.open_map()
        self.page.evaluate("location.hash='timeline'")
        wind = self.page.locator('#combined .chartwrap[data-dual="true"]')
        slider = wind.locator("input")
        expect(slider).to_have_attribute("max", "1440")
        slider.evaluate("""input => {
            input.value = '0';
            input.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
        expect(wind.locator(".chart-selected-time")).to_have_text("12:00 AM PT")
        expect(wind.locator(".chart-reading").nth(0)).to_have_text("Wind12 mph")
        expect(wind.locator(".chart-reading").nth(1)).to_have_text("GustUnavailable")
        expect(wind.locator("strong").first).to_have_css("text-align", "right")
        slider.evaluate("""input => {
            input.value = '1440';
            input.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
        expect(wind.locator(".chart-selected-time")).to_have_text("12:00 AM (next day) PT")
        expect(wind.locator("strong").first).to_have_text("12 mph")
        other = self.page.locator("#combined .chartslider").nth(1)
        expect(other).not_to_have_value("1440")
        for theme in ("dark", "light"):
            self.page.evaluate("theme => document.body.classList.toggle('light', theme === 'light')", theme)
            self.assertTrue(wind.evaluate("""chart => {
                const reading = chart.querySelector('.chart-reading');
                const sample = chart.querySelector('circle[fill="var(--chart-primary)"]');
                return getComputedStyle(reading).color === getComputedStyle(sample).fill;
            }"""))

    def test_private_map_detail_is_fixed_and_zone_layer_is_local(self):
        page = self.page
        detail_requests = []
        def detail_fixture(route):
            detail_requests.append(route.request.url)
            route.fulfill(path=ROOT / "marine-map-detail.json", content_type="application/json")
        page.route("**/marine-map-detail.json?*", detail_fixture)
        self.open_map()
        self.assertEqual(detail_requests, [])
        zone_toggle = page.locator("#map .marine-zone-toggle")
        zone_toggle.click()
        expect(zone_toggle).to_have_attribute("aria-pressed", "true")
        self.assertGreater(page.evaluate("basemap.zones.getLayers().length"), 5)
        expect(page.locator("#map .leaflet-overlay-pane path").first).to_be_attached()
        for lat, lon in [(37.928123,-122.400234),(38.155123,-121.690234)]:
            page.evaluate("([lat,lon])=>choosePlace(['Synthetic private reference',lat,lon])", [lat, lon])
            page.wait_for_function("""([lat,lon]) => {
              const center = map.getCenter();
              return map.getZoom()===12 && Math.abs(center.lat-lat)<0.001 && Math.abs(center.lng-lon)<0.001;
            }""", arg=[lat,lon])
            page.evaluate("([lat,lon])=>void map.setView([lat,lon],16,{animate:false})",[lat,lon])
            expect(page.locator("#map .marine-map-source-status")).to_contain_text("NOAA / USGS detail")
        page.evaluate("void map.setView([38.112,-121.65],13,{animate:false})")
        page.wait_for_function("""map.getZoom() === 13 &&
            basemap.water.getLayers().length > 0 &&
            basemap.water.getLayers()[0].getLatLngs().length < basemap.data.water.length""")
        page.evaluate("void map.setView([37.928,-122.4],14,{animate:false})")
        page.wait_for_function("""basemap.shore.getLayers().length > 0 &&
            basemap.shore.getLayers()[0].getLatLngs().length < basemap.data.shore.length""")
        self.assertTrue(page.evaluate("""() => {
          const layer = basemap.shore.getLayers()[0];
          map.panBy([10,0],{animate:false});
          return layer === basemap.shore.getLayers()[0];
        }"""))
        self.assertTrue(page.evaluate("basemap.facilities.getLayers().some(layer=>layer.feature.properties.publicLaunch)"))
        self.assertEqual(len(detail_requests), 1)
        self.assertEqual(urlparse(detail_requests[0]).query, "v=1")
        page.evaluate("location.hash='mpa'")
        expect(page.locator("#mpaMap .marine-map-source-status")).to_contain_text("Planning map")
        self.assertFalse(any(host in {"tile.openstreetmap.org", "gis.charttools.noaa.gov", "hydro.nationalmap.gov"}
                             for host, _, _ in self.requests))

    def test_map_context_stays_local_and_supports_both_themes(self):
        self.open_map()
        page = self.page
        page.wait_for_function("basemap.contextReady === true")
        self.assertGreater(page.evaluate("basemap.contextLand.getLayers()[0].getLatLngs().length"), 400)
        self.assertGreater(page.evaluate("basemap.contextBridges.getLayers()[0].getLatLngs().length"), 50)
        self.assertGreater(page.evaluate("basemap.osmBridge.getLayers()[0].getLatLngs().length"), 0)
        expect(page.locator("#map .leaflet-control-attribution")).to_contain_text("OpenStreetMap contributors")
        dark = page.evaluate("basemap.contextLand.getLayers()[0].options.fillColor")
        page.evaluate("document.body.classList.add('light')")
        page.wait_for_function("color=>basemap.contextLand.getLayers()[0].options.fillColor!==color", arg=dark)
        for lat, lon, zoom in [(37.819,-122.478,13),(37.69,-123.13,9),(36.5,-122.1,10)]:
            page.evaluate("([lat,lon,z])=>void map.setView([lat,lon],z,{animate:false})",[lat,lon,zoom])
        files = page.evaluate("""performance.getEntriesByType('resource')
            .filter(e=>e.name.includes('marine-map-context.json')).map(e=>new URL(e.name).search)""")
        self.assertEqual(files, ["?v=1"])
        self.assertFalse(any(host in {"tile.openstreetmap.org", "gis.charttools.noaa.gov", "hydro.nationalmap.gov"}
                             for host, _, _ in self.requests))

    def test_local_basemap_survives_zoom_without_third_party_tiles(self):
        self.open_map()
        land = self.page.locator("#map .leaflet-marineOverview-pane canvas").first
        expect(land).to_be_attached()
        for zoom in (10, 16, 9):
            self.page.evaluate("zoom => map.setView([37.928,-122.4],zoom,{animate:false})", zoom)
            expect(land).to_be_attached()
        self.assertFalse(any(host == "tile.openstreetmap.org" for host, _, _ in self.requests))

    def test_cached_pan_reuses_heatmap_raster(self):
        self.page.add_init_script("""(() => {
            window.heatRasters = 0;
            const original = CanvasRenderingContext2D.prototype.putImageData;
            CanvasRenderingContext2D.prototype.putImageData = function(...args) {
                window.heatRasters++;
                return original.apply(this, args);
            };
        })()""")
        self.open_map()
        self.page.wait_for_function(self.heat_has_color)
        count = self.page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(window.heatRasters))))")
        self.assertGreater(count, 0)
        self.page.evaluate("map.panBy([18, 0], {animate:false})")
        self.page.wait_for_timeout(350)
        self.assertEqual(self.page.evaluate("window.heatRasters"), count)
        self.assertTrue(self.page.evaluate(self.heat_has_color))

    def test_wind_controls_are_independent_and_do_not_fetch(self):
        self.open_map()
        self.page.emulate_media(reduced_motion="no-preference")
        self.page.locator("#map").scroll_into_view_if_needed()
        self.page.wait_for_function(self.canvas_has_color)
        offset = len(self.requests)
        self.page.locator("#marineHeatToggle").click()
        expect(self.page.locator("#marineHeatToggle")).to_have_attribute("aria-checked", "false")
        self.page.locator("#marineHeatToggle").click()
        expect(self.page.locator("#marineHeatToggle")).to_have_attribute("aria-checked", "true")
        self.page.wait_for_function(self.heat_has_color)
        expect(self.page.locator(".marine-flow:not(.marine-heat)")).to_have_css("visibility", "visible")
        self.page.locator("#marineLabelToggle").click()
        expect(self.page.locator(".marine-wind-pin b").first).to_be_hidden()
        self.page.locator("#marineMotion").click()
        expect(self.page.locator(".marine-flow:not(.marine-heat)")).to_have_css("visibility", "hidden")
        expect(self.page.locator(".marine-heat")).to_have_css("visibility", "visible")
        self.assertFalse(any(path.startswith(("/points/", "/gridpoints/"))
                             for _, path, _ in self.requests[offset:]))

    def test_private_maps_and_search_require_deliberate_public_search_consent(self):
        page = self.page
        observed = []
        page.on("request", lambda request: observed.append((request.url, request.post_data or "")))
        self.context.grant_permissions(["geolocation"], origin=self.url.rstrip("/"))
        self.context.set_geolocation({"latitude":37.928123,"longitude":-122.400234})
        page.goto(self.url)
        page.locator("#gps").click()
        page.wait_for_function("JSON.parse(localStorage.marinecastLastSpot||'null')?.[1]===37.928123")
        page.locator("#favorite").click()
        page.reload()
        for lat, lon in [(37.928123,-122.400234),(38.155123,-121.690234)]:
            page.evaluate("""([lat,lon]) => {
              choosePlace(['Synthetic Secret Spot',lat,lon]);
              location.hash='locations';
              map.setView([lat,lon],16,{animate:false});
              map.panBy([50,20],{animate:false});
            }""",[lat,lon])
            expect(page.locator("#map .leaflet-marineOverview-pane canvas").first).to_be_attached()
        page.evaluate("location.hash='mpa'")
        expect(page.locator("#mpaMap .leaflet-marineOverview-pane canvas").first).to_be_attached()
        page.locator("#mpaQuery").fill("Synthetic Secret Spot")
        page.locator("#mpaSearchButton").click()
        page.locator("#mpaOnlineSearch").click()
        expect(page.locator("#mpaResults")).to_contain_text("Coordinates and saved labels")
        page.locator("#mpaQuery").fill("37.928123, -122.400234")
        page.locator("#mpaOnlineSearch").click()
        expect(page.locator("#mpaResults")).to_contain_text("Coordinates and saved labels")
        self.assertFalse(any(host in {"tile.openstreetmap.org","photon.komoot.io"}
                             for host, _, _ in self.requests))
        for url, body in observed:
            if not url.startswith(self.url):
                self.assertNotRegex(url + body, r"37\.9281|122\.4002|38\.1551|121\.6902|Synthetic.Secret")
        page.locator("#mpaQuery").fill("Public test marina")
        with page.expect_request(re.compile(r"photon\.komoot\.io/api/")) as request:
            page.locator("#mpaOnlineSearch").click()
        self.assertEqual(parse_qs(urlparse(request.value.url).query)["q"], ["Public test marina"])

    def open_mpa(self):
        self.page.goto(self.url + "#mpa")
        expect(self.page.get_by_role("heading", name="Marine Protected Areas")).to_be_visible()
        expect(self.page.locator("#mpaStatus")).to_have_text("155 mapped areas from the CDFW snapshot.")

    def test_mpa_official_polygons_search_legend_and_weather_overlay(self):
        self.open_mpa()
        expect(self.page.locator("#mpaSourceDate")).to_contain_text("Jan 9, 2024")
        expect(self.page.locator(".mpa-legend li")).to_have_count(4)
        self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        self.assertGreaterEqual(self.page.locator("#mpaLocate").bounding_box()["height"], 44)
        self.page.wait_for_function("""() => {
            const canvas = document.querySelector('#mpaMap .leaflet-overlay-pane canvas');
            return canvas && canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height)
                .data.some((value,i)=>i%4===3&&value>0);
        }""")
        self.page.get_by_role("button", name="San Francisco Bay", exact=True).click()
        self.page.locator("#mpaQuery").fill("Crown")
        self.page.locator("#mpaSearchButton").click()
        self.page.get_by_role("button", name="Robert W. Crown State Marine Conservation Area").click()
        popup = self.page.locator("#mpaMap .leaflet-popup-content")
        expect(popup).to_contain_text("finfish by hook and line")
        expect(popup.get_by_role("link", name="Official area information")).to_have_attribute(
            "href", re.compile("San-Francisco-Bay"))
        self.assertFalse(any(host == "photon.komoot.io" for host, _, _ in self.requests))
        self.page.get_by_role("navigation", name="Main navigation").get_by_role("link", name="Map", exact=True).click()
        self.page.locator("#weatherMPA").check()
        expect(self.page.locator("#map .leaflet-overlay-pane path[stroke='#bf293b']").first).to_be_attached()
        self.page.locator("#weatherMPA").uncheck()
        expect(self.page.locator("#map .leaflet-overlay-pane path[stroke='#bf293b']")).to_have_count(0)

    def test_mpa_geometry_holes_distance_and_gps_quality(self):
        self.page.goto(self.url)
        result = self.page.evaluate("""() => {
            const closed = pts => [...pts,pts[0]];
            const exterior = closed([[-122.01,37.8],[-122,37.8],[-122,37.81],[-122.01,37.81]]);
            const hole = closed([[-122.007,37.803],[-122.003,37.803],[-122.003,37.807],[-122.007,37.807]]);
            const index = MarineMPA.buildIndex({type:'FeatureCollection',features:[
                {properties:{OBJECTID:1,Type:'SMR',NAME:'Fixture reserve'},geometry:{type:'Polygon',coordinates:[exterior,hole]}}
            ]});
            const point = (x,y,accuracy) => MarineMPA.nearestBoundaries(index,x,y,accuracy).nearby[0];
            const coords = {latitude:37.8,longitude:-122,accuracy:180};
            const now = Date.now();
            return {
                inside:point(-122.005,37.801,5).relation,
                hole:point(-122.005,37.805,5).relation,
                uncertain:point(-122.005,37.7999,20).relation,
                meters:point(-122.005,37.799,5).distance,
                poor:MarineMPA.readFix({coords,timestamp:now},now).reliable,
                stale:MarineMPA.readFix({coords,timestamp:now-31000},now)
            };
        }""")
        self.assertEqual((result["inside"], result["hole"], result["uncertain"]),
                         ("inside", "outside", "uncertain"))
        self.assertAlmostEqual(result["meters"], 111.2, places=1)
        self.assertFalse(result["poor"])
        self.assertIsNone(result["stale"])

    def test_mpa_gps_warns_after_two_inside_fixes_and_stops_in_background(self):
        self.page.add_init_script("""(() => {
            window.gpsCleared = 0;
            Object.defineProperty(navigator,'geolocation',{configurable:true,value:{
                watchPosition(success){window.mpaWatch=success;return 7;},
                clearWatch(){window.gpsCleared++;delete window.mpaWatch;},
                getCurrentPosition(success){success({
                    coords:{latitude:38.02,longitude:-122.928,accuracy:180},timestamp:Date.now()-18000
                });}
            }});
        })()""")
        self.open_mpa()
        self.page.locator("#mpaAlerts").check()
        self.page.locator("#mpaLocate").click()
        expect(self.page.locator("#mpaWarning")).to_contain_text("accuracy is too low")
        expect(self.page.locator("#mpaPosition")).to_contain_text("GPS accuracy")
        expect(self.page.locator("#mpaNearby li")).to_have_count(3)
        expect(self.page.locator("#mpaNearby").first).to_contain_text("to boundary")

        def send(latitude, longitude, accuracy, ago):
            self.page.evaluate("""args => window.mpaWatch({
                coords:{latitude:args[0],longitude:args[1],accuracy:args[2]},
                timestamp:Date.now()-args[3]
            })""", [latitude, longitude, accuracy, ago])

        # The CDFW snapshot contains this verified point in Point Reyes State Marine Reserve.
        send(38.03, -122.915, 10, 15000)
        expect(self.page.locator("#mpaWarning")).to_contain_text("Near a mapped boundary")
        send(38.03, -122.915, 80, 12000)
        expect(self.page.locator("#mpaWarning")).to_contain_text("uncertainty could overlap")
        send(38.02, -123.2, 10, 9000)
        send(38.02, -122.928, 10, 6000)
        expect(self.page.locator("#mpaPosition")).to_contain_text("Point Reyes State Marine Reserve")
        expect(self.page.locator("#mpaWarning")).not_to_contain_text("Possible boundary entry")
        send(38.02, -122.928, 10, 3000)
        expect(self.page.locator("#mpaWarning")).to_contain_text("Possible boundary entry")
        self.page.get_by_role("navigation", name="Main navigation").get_by_role("link", name="Home", exact=True).click()
        expect(self.page.locator("#mpaAppAlert")).to_contain_text("Possible boundary entry")
        self.assertTrue(self.page.evaluate("Boolean(window.mpaWatch)"))
        self.page.evaluate("""() => {
            Object.defineProperty(document,'hidden',{configurable:true,value:true});
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        self.page.wait_for_function("window.gpsCleared > 0 && !window.mpaWatch")
        expect(self.page.locator("#mpaAppAlert")).to_be_hidden()

    def test_mpa_boundaries_and_renderer_open_after_origin_failure(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        self.addCleanup(setattr, self.server, "offline_app", False)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url)
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        self.assertFalse(page.evaluate("""async () => Boolean(
            await caches.match('./mpa-boundaries.geojson?v=28', {cacheName:'marinecast-mpa-v28'}))"""))
        page.evaluate("location.hash = 'mpa'")
        expect(page.locator("#mpaStatus")).to_contain_text("155 mapped areas")
        self.assertTrue(page.evaluate("""async () => Boolean(
            await caches.match('./mpa-boundaries.geojson?v=28', {cacheName:'marinecast-mpa-v28'}))"""))
        self.server.offline_app = True
        self.assertTrue(page.goto(self.url + "offline-check#mpa").ok)
        expect(page.locator("#mpaStatus")).to_contain_text("155 mapped areas")
        expect(page.locator("#mpaMap .leaflet-overlay-pane canvas")).to_be_attached()

    def test_private_map_detail_is_lazy_and_available_after_origin_failure(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        self.addCleanup(setattr, self.server, "offline_app", False)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url)
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        cached = "async () => Boolean(await caches.match('./marine-map-detail.json?v=1'))"
        self.assertFalse(page.evaluate(cached))
        page.evaluate("location.hash='locations'")
        expect(page.locator("#map .marine-map-source-status")).to_be_visible()
        page.evaluate("void map.setView([38.047,-121.62],14,{animate:false})")
        expect(page.locator("#map .marine-map-source-status")).to_contain_text("NOAA / USGS detail")
        self.assertTrue(page.evaluate(cached))
        page.evaluate("void map.setView([37.819,-122.478],13,{animate:false})")
        page.wait_for_function("""async () => basemap.contextReady &&
            Boolean(await caches.match('./marine-map-context.json?v=1')) &&
            Boolean(await caches.match('./marine-map-osm-bridge.json?v=1'))""")
        self.server.offline_app = True
        self.assertTrue(page.goto(self.url+"offline-check#locations").ok)
        expect(page.locator("#map .marine-map-source-status")).to_be_visible()
        page.evaluate("void map.setView([38.047,-121.62],14,{animate:false})")
        expect(page.locator("#map .marine-map-source-status")).to_contain_text("NOAA / USGS detail")
        page.evaluate("void map.setView([37.819,-122.478],13,{animate:false})")
        page.wait_for_function("""() => basemap.contextReady &&
            basemap.contextLand.getLayers().length > 0 &&
            basemap.osmBridge.getLayers().length > 0""")

    def test_service_worker_caches_versioned_shell(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*", self.mock_provider)
        page.goto(self.url)
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        self.assertTrue(page.evaluate("""async () => {
            const cache = await caches.open('marine-iq-v3452');
            return Boolean(await cache.match('./marine-motion.js?v=309')) &&
                Boolean(await cache.match('./marine-tiles.js?v=3449')) &&
                Boolean(await cache.match('./marine-rules.js?v=3450')) &&
                Boolean(await cache.match('./fishing-rules.json?v=3450'));
        }"""))
        page.evaluate("localStorage.setItem('marinecastAppearance', 'light')")
        response = page.goto(self.url + "offline-check")
        self.assertTrue(response.ok)
        self.assertTrue(page.evaluate("Boolean(window.MarineMotion && window.createMarineBasemap)"))
        expect(page.locator("body")).to_have_class("light")

    def test_animation_can_pause_and_respects_reduced_motion(self):
        self.open_map()
        motion = self.page.locator("#marineMotion")
        expect(motion).to_be_disabled()
        self.assertFalse(self.page.evaluate(self.canvas_has_color))
        self.page.emulate_media(reduced_motion="no-preference")
        self.page.locator("#map").scroll_into_view_if_needed()
        expect(motion).to_be_enabled()
        self.page.wait_for_function(self.canvas_has_color)
        motion.click()
        expect(motion).to_have_attribute("aria-checked", "false")
        expect(self.page.locator(".marine-flow:not(.marine-heat)")).to_have_css("visibility", "hidden")
        motion.click()
        expect(motion).to_have_attribute("aria-checked", "true")
        self.page.wait_for_function(self.canvas_has_color)
        self.page.evaluate("location.hash = 'tripsetup'")
        expect(self.page.locator("#page-map")).to_be_hidden()
        expect(self.page.locator(".marine-flow:not(.marine-heat)")).to_have_css("visibility", "hidden")

    def test_directional_current_animation_requires_a_bearing(self):
        self.open_map()
        self.page.locator("#marineLayer").select_option("Currents")
        expect(self.page.locator(".marine-pin").first).to_contain_text("2.30 mph")
        self.page.emulate_media(reduced_motion="no-preference")
        self.page.locator("#map").scroll_into_view_if_needed()
        self.page.wait_for_function(self.canvas_has_color)
        self.current_bearing = None
        self.page.locator("#marineRefresh").click()
        expect(self.page.locator("#marineRefresh")).to_be_enabled()
        expect(self.page.locator(".marine-pin").first).to_contain_text("2.30 mph")
        expect(self.page.locator(".marine-arrow")).to_have_count(0)
        self.assertFalse(self.page.evaluate(self.canvas_has_color))

    def test_currents_in_pacific_time(self):
        self.open_map()
        self.page.locator("#marineLayer").select_option("Currents")
        expect(self.page.locator(".marine-pin").first).to_contain_text("2.30 mph")
        self.set_hour(1)
        expect(self.page.locator(".marine-pin").first).to_contain_text("1.15 mph")
        self.set_hour(2)
        expect(self.page.locator(".marine-pin")).to_have_count(0)
        self.assertTrue(any(params.get("time_zone") == ["gmt"]
                            for _, _, params in self.requests))

    def test_event_only_station_shows_timestamp(self):
        self.event_only = True
        self.open_map()
        self.page.locator("#marineLayer").select_option("Currents")
        pin = self.page.locator(".marine-pin").first
        expect(pin).to_contain_text("Event · 2.30 mph")
        self.set_hour(1)
        expect(self.page.locator("#marineStatus")).to_contain_text("0 loaded points")
        pin.click()
        expect(self.page.locator(".leaflet-popup-content")).to_contain_text("12:54 AM PT")

    def test_saved_data_and_branding(self):
        saved = {
            "marinecastFishingLog": json.dumps([
                {"date": DAY, "location": "My saved spot", "species": "Halibut", "count": 2}
            ]),
            "marinecastCustomSpots": json.dumps([["My saved spot", 34, -119, ""]]),
            "marinecastLastSpot": json.dumps(["My saved spot", 34, -119, ""]),
            "marinecastAppearance": "light",
        }
        self.page.add_init_script(
            "Object.entries(" + json.dumps(saved) + ").forEach(([key,value]) => localStorage.setItem(key,value));"
        )
        self.page.goto(self.url)
        expect(self.page.locator("body")).to_have_class("light")
        logo = self.page.locator("#brandlogo")
        expect(logo).to_be_visible()
        self.assertIn("brand-light.jpg", logo.evaluate("(img) => img.currentSrc"))
        self.assertIn("My saved spot", self.page.locator("#spot").inner_text())
        self.assertIn("Halibut", self.page.locator("#logentries").text_content())
        for key, value in saved.items():
            stored = self.page.evaluate("(key) => localStorage.getItem(key)", key)
            if key=="marinecastCustomSpots":
                updated = json.loads(stored)
                self.assertEqual([row[:4] for row in updated],json.loads(value))
                self.assertTrue(updated[0][4])
            elif key=="marinecastFishingLog":
                updated = json.loads(stored)
                self.assertTrue(updated[0].pop("id"))
                self.assertEqual(updated,json.loads(value))
            else:
                self.assertEqual(stored,value)


if __name__ == "__main__":
    unittest.main()

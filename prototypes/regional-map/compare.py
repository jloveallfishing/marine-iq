"""Same-camera regional archive and original 3.4.3 review."""
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

CAMERAS = {
    "Delta": (38.1120, -121.6501, 13),
    "Bay": (37.928, -122.4, 13),
    "Golden Gate": (37.819, -122.478, 13),
    "Coastal": (36.50, -122.10, 10),
    "Offshore": (37.69, -123.13, 9),
}

class ReviewHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

def serve(root):
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(ReviewHandler, directory=root))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"

def main():
    source, origin = serve(os.environ["MARINECAST_REGIONAL_ROOT"])
    legacy, old_origin = serve(os.environ["MARINECAST_ORIGINAL_ROOT"])
    output = Path(os.environ["MARINECAST_COMPARE_OUTPUT"])
    output.mkdir(parents=True,exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MARINECAST_BROWSER_PATH"),
                args=["--enable-unsafe-swiftshader"])
            context = browser.new_context(viewport={"width":390,"height":844},device_scale_factor=3,has_touch=True)
            page = context.new_page()
            remote = []
            pack_requests = []
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request",lambda r: remote.append(r.url) if r.url.startswith(("http://","https://")) and not r.url.startswith(origin) else
                (pack_requests.append(r.url) if urlparse(r.url).path=="/region.pmtiles" else None))
            page.goto(origin)
            page.locator("#pack-download").wait_for()
            assert not pack_requests
            page.locator("#pack-download").click()
            page.wait_for_function("window.reviewMetrics?.readyMs",timeout=20000)
            cold = page.evaluate("reviewMetrics")
            manifest = json.loads((Path(os.environ["MARINECAST_REGIONAL_ROOT"])/"region.json").read_text())
            if manifest.get("schema") == "geofabrik":
                assert page.locator("#dataset-credit").is_visible()
                assert page.locator("#dataset-download").get_attribute("href") == "./regional-osm-derived.json"
                for layer in ("osm_waterways","osm_water","osm_land","osm_local_roads","osm_names"):
                    page.wait_for_function(
                        "layer => reviewMap.querySourceFeatures('region',{sourceLayer:layer}).length > 0",
                        arg=layer,
                    )
            page.wait_for_function("navigator.serviceWorker.controller!==null")
            page.reload()
            page.wait_for_function("window.reviewMetrics?.readyMs",timeout=20000)
            warm = page.evaluate("reviewMetrics")
            assert len(pack_requests)==1, pack_requests
            page.locator("#pack-download").click()
            page.get_by_text("This device already has the latest verified map.").wait_for()
            assert len(pack_requests) == 1
            page.route("**/region.json", lambda route: route.fulfill(
                json={**manifest, "bytes": 4, "sha256": "f" * 64}))
            page.route("**/region.pmtiles", lambda route: route.fulfill(body="fake"))
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#pack-download").click()
            page.get_by_text("Regional archive checksum mismatch.", exact=False).wait_for()
            assert page.locator("#map canvas").is_visible()
            assert len(pack_requests) == 2
            page.unroute("**/region.json")
            page.unroute("**/region.pmtiles")
            page.route("**/region.json", lambda route: route.fulfill(
                json={**manifest, "sha256": "f" * 64}))
            page.evaluate("navigator.storage.estimate = async () => ({quota: 1, usage: 1})")
            page.locator("#pack-download").click()
            page.get_by_text("Insufficient estimated storage.", exact=False).wait_for()
            assert len(pack_requests) == 2
            page.evaluate("delete navigator.storage.estimate")
            page.unroute("**/region.json")
            frames = page.evaluate("""async () => {
              const map=reviewMap;
              const gaps=[];
              const center=map.getCenter(), zoom=map.getZoom();
              let last=await new Promise(requestAnimationFrame);
              for(let i=0;i<40;i++){
                map.jumpTo({center:[center.lng+i*.00008,center.lat]});
                const next=await new Promise(requestAnimationFrame);
                gaps.push(next-last);last=next;
              }
              map.jumpTo({center,zoom});
              return gaps.sort((a,b)=>a-b);
            }""")
            page.locator("#map").evaluate("element => Object.assign(element.style,{width:'334px',height:'372px'})")
            page.evaluate("reviewMap.resize()")
            for name,(lat,lon,zoom) in CAMERAS.items():
                page.evaluate("""([lat,lon,z])=>new Promise(resolve=>{
                    reviewMap.once('idle',resolve);reviewMap.jumpTo({center:[lon,lat],zoom:z});reviewMap.triggerRepaint();
                  })""", [lat,lon,zoom])
                page.locator("#map").screenshot(path=str(output/f"Regional-{name}.png"),animations="disabled")
            page.locator("#theme").click()
            assert page.locator("body").evaluate("body=>body.classList.contains('light')")
            page.locator("#pick").click()
            assert page.locator("#center").is_visible()
            selected=page.evaluate("reviewMap.getCenter().toArray()")
            page.locator("#save").click()
            assert page.evaluate("""()=> {
              const {lng,lat}=JSON.parse(localStorage.marinecastRegionalReviewPin);
              return [lng,lat];
            }""")==selected
            storage = page.evaluate("navigator.storage.estimate()")
            context.set_offline(True)
            page.reload()
            page.wait_for_function("window.reviewMetrics?.readyMs",timeout=20000)
            assert page.locator("#selection").inner_text().startswith("Local selection")
            assert not remote, remote
            basemap_remote_count=len(remote)
            assert not errors, errors
            assert not page.evaluate("reviewMetrics.errors"), page.evaluate("reviewMetrics.errors")
            context.set_offline(False)
            context.grant_permissions(["geolocation"])
            context.set_geolocation({"latitude": 38.112345, "longitude": -121.650123})
            page.locator("#gps").click()
            page.wait_for_function("""JSON.parse(localStorage.marinecastRegionalReviewPin).lat === 38.112345""")
            assert page.evaluate("reviewMap.getCenter().lng") == -121.650123
            page.locator("#zone").select_option("PZZ545")
            assert page.locator("#zone-link").get_attribute("href").endswith("/PZZ545/forecast")
            page.locator("#zone").select_option("")
            issued = "2026-07-15T14:45:00Z"
            page.clock.set_fixed_time(datetime.fromisoformat("2026-07-15T15:00:00+00:00"))
            wind_requests = []
            def grid_fixture(route):
                url=route.request.url
                wind_requests.append(url)
                path=urlparse(url).path.split("/")
                assert len(path)==4 and path[1]=="gridpoints" and all(part.isdigit() for part in path[3].split(","))
                route.fulfill(json={"properties":{"updateTime":issued,
                    "windSpeed":{"uom":"wmoUnit:km_h-1","values":[{"validTime":issued+"/PT2H","value":20}]},
                    "windGust":{"uom":"wmoUnit:km_h-1","values":[{"validTime":issued+"/PT2H","value":40}]}}})
            page.route("https://api.weather.gov/gridpoints/**",grid_fixture)
            page.locator("#weather").select_option("wind")
            page.wait_for_function("""async () => (await reviewMap.getSource('regional-wind').getData()).features.some(f=>f.properties.mph===12)""")
            request_total=len(wind_requests)
            page.evaluate("void reviewMap.jumpTo({center:[-122.4,37.91],zoom:13})")
            assert len(wind_requests)==request_total
            page.locator("#weather").select_option("gust")
            page.wait_for_function("""async () => (await reviewMap.getSource('regional-wind').getData()).features.some(f=>f.properties.mph===25)""")
            context.set_offline(True)
            page.locator("#weather-status").get_by_text("Cached readings shown.",exact=False).wait_for()
            assert all("38.112345" not in url and "-121.650123" not in url for url in wind_requests)
            assert not errors, errors
            assert not page.evaluate("reviewMetrics.errors"), page.evaluate("reviewMetrics.errors")
            context.set_offline(False)
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#pack-remove").click()
            page.locator("#pack-download").get_by_text("Download regional map").wait_for()
            assert page.evaluate("localStorage.getItem('marinecastRegionalReviewPin')") is not None
            assert len(pack_requests) == 2
            context.close()

            # The original's live tile requests, if permitted by the environment, are
            # ordinary interactive requests only. Block forecast requests for this
            # geographic comparison and keep the test free of private coordinates.
            proxy_config = {"server":os.environ["HTTPS_PROXY"],"bypass":"127.0.0.1"} if os.environ.get("MARINECAST_COMPARE_PROXY") == "1" else None
            baseline = browser.new_context(proxy=proxy_config,viewport={"width":390,"height":844},device_scale_factor=3,has_touch=True,
                service_workers="block")
            old = baseline.new_page()
            result_by_camera = {}
            for name,(lat,lon,zoom) in CAMERAS.items():
                if os.environ.get("MARINECAST_COMPARE_USE_RECORDED_ORIGINAL")=="1":
                    result_by_camera[name]={"status":"previously captured live 3.4.3 tiles; not timed in this run"}
                    continue
                if name=="Delta":
                    old.route("https://**/*",lambda r:r.continue_() if urlparse(r.request.url).hostname=="tile.openstreetmap.org" else r.abort())
                    old.goto(old_origin+"#locations")
                outcome=old.evaluate("""([lat,lon,z])=>new Promise(resolve=>{
                  const began=performance.now();
                  map.setView([lat,lon],z,{animate:false});
                  function check(){
                    const available=[...document.querySelectorAll('#map .leaflet-tile')]
                      .filter(img=>img.complete&&img.naturalWidth>0&&img.classList.contains('leaflet-tile-loaded')).length;
                    if(available||performance.now()-began>4000)resolve({firstTileMs:available?performance.now()-began:null,available});
                    else requestAnimationFrame(check);
                  } requestAnimationFrame(check);
                })""",[lat,lon,zoom])
                if outcome["available"]:
                    old.locator("#map").screenshot(path=str(output/f"Original-{name}.png"),animations="disabled")
                result_by_camera[name]=outcome
            baseline.close()
            browser.close()
            results={"regionalCold":cold,"regionalWarm":warm,
                "regionalFrameMedianMs":frames[len(frames)//2],"regionalFrameP95Ms":frames[37],
                "regionalStorageEstimate":storage,"regionalThirdPartyRequests":basemap_remote_count,
                "regionalArchiveRequests":len(pack_requests),"syntheticPublicForecastRequests":len(wind_requests),"original":result_by_camera}
            (output/"results.json").write_text(json.dumps(results,indent=2)+"\n")
            print(json.dumps(results,indent=2))
    finally:
        for server in (source,legacy):
            server.shutdown()
            server.server_close()

if __name__=="__main__":
    main()

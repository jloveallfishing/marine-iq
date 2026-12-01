"""Measure map overlays with 180 ms per NWS request at phone or expanded desktop size."""

import json
import os
from pathlib import Path

import test_marinecast as suite


def run():
    if baseline := os.environ.get("MARINECAST_BENCH_ROOT"):
        suite.ROOT = Path(baseline)
    case = suite.MarineCastTests()
    case.setUpClass()
    try:
        case.setUp()
        desktop = os.environ.get("MARINECAST_BENCH_DESKTOP") == "1"
        if desktop:
            case.page.close()
            context = case.browser.new_context(viewport={"width":1440,"height":900},
                                               service_workers="block",reduced_motion="reduce")
            case.addCleanup(context.close)
            case.page = context.new_page()
            case.page.route("https://**/*",case.mock_provider)
        case.published_geometry = os.environ.get("MARINECAST_BENCH_CELL") == "1"
        case.page.add_init_script(suite.SLOW_PROVIDER)
        case.page.add_init_script("""(() => {
            window.rasterWrites = 0;
            window.datePartsCalls = 0;
            const format = Intl.DateTimeFormat.prototype.formatToParts;
            Intl.DateTimeFormat.prototype.formatToParts = function(...args) {
                window.datePartsCalls++;
                return format.apply(this, args);
            };
            const original = CanvasRenderingContext2D.prototype.putImageData;
            CanvasRenderingContext2D.prototype.putImageData = function(...args) {
                window.rasterWrites++;
                return original.apply(this, args);
            };
        })()""")
        case.page.goto(case.url)
        case.page.wait_for_timeout(200)
        before_map = sum(host == 'tile.openstreetmap.org' for host, _, _ in case.requests)
        case.open_map()

        def move(expression):
            before = len(case.requests)
            format_calls = case.page.evaluate("window.datePartsCalls")
            case.page.evaluate("""expression => {
                const container = document.querySelector('#map');
                const refresh = document.querySelector('#marineRefresh');
                const started = performance.now();
                let first = null, firstNew = null, settled = null, pending = false, visibleCount = 0;
                const existing = new Set(container.querySelectorAll('.marine-pin'));
                function frame(now) {
                    const bounds = container.getBoundingClientRect();
                    const visible = [...container.querySelectorAll('.marine-pin')].filter(pin => {
                        if (getComputedStyle(pin).visibility === 'hidden') return false;
                        const box = pin.getBoundingClientRect();
                        return box.right > bounds.left && box.left < bounds.right &&
                               box.bottom > bounds.top && box.top < bounds.bottom;
                    });
                    visibleCount = visible.length;
                    if (firstNew === null && visible.some(pin=>!existing.has(pin))) firstNew = Math.round(now - started);
                    if (visibleCount && first === null) first = Math.round(now - started);
                    if (refresh.disabled) pending = true;
                    if (pending && !refresh.disabled && settled === null) settled = Math.round(now - started);
                }
                (0, eval)(expression);
                frame(performance.now());
                window.mapBenchmark = new Promise(resolve => {
                    function poll(now) {
                        frame(now);
                        if (first !== null && (settled !== null || (!pending && now - started > 375))) {
                            resolve({first_visible_ms: first, request_cycle_ms: settled, first_new_label_ms: firstNew, visible_labels: visibleCount});
                        } else if (now - started > 20000) {
                            resolve({first_visible_ms: first, request_cycle_ms: settled, first_new_label_ms: firstNew, visible_labels: visibleCount});
                        } else requestAnimationFrame(poll);
                    }
                    requestAnimationFrame(poll);
                });
            }""", expression)
            result = case.page.evaluate("window.mapBenchmark")
            result["provider_requests"] = sum(
                path.startswith(('/points/', '/gridpoints/')) for _, path, _ in case.requests[before:]
            )
            result["date_format_calls"] = case.page.evaluate("window.datePartsCalls") - format_calls
            return result

        if desktop:
            case.page.get_by_role("button",name="Expand",exact=True).click()
            case.page.wait_for_timeout(450)
            case.page.wait_for_function("!document.querySelector('#marineRefresh').disabled")

        if case.published_geometry:
            print(json.dumps({
                "edge_zoom": move("map.setView([37.928,-122.38],16,{animate:false})"),
            }, indent=2))
            return

        results = {
            "tile_requests_before_opening_map": before_map,
            "short_pan": move("map.panBy([65, 0], {animate: false})"),
            "return_pan": move("map.panBy([-65, 0], {animate: false})"),
            "new_area": move("map.panTo([36.5, -122.1], {animate: false})"),
            "close_zoom": move("map.setZoom(14, {animate: false})"),
        }
        case.page.evaluate("map.setView([37.928,-122.4],9,{animate:false})")
        case.page.locator("#map .leaflet-marineOverview-pane canvas").first.wait_for(state="attached")
        results["local_basemap_kept_at_close_zoom"] = case.page.evaluate("""() => {
            const land = document.querySelector('#map .leaflet-marineOverview-pane canvas');
            map.setZoom(16, {animate:false});
            return Boolean(land && land.isConnected);
        }""")
        results["third_party_tile_requests_total"] = sum(
            host == "tile.openstreetmap.org" for host, _, _ in case.requests
        )
        case.page.evaluate("map.setView([38,-122.1],9,{animate:false})")
        case.page.wait_for_timeout(300)
        case.page.locator("#marineRefresh").wait_for(state="attached")
        case.page.wait_for_function("!document.querySelector('#marineRefresh').disabled")
        case.page.locator("#marineLayer").select_option("Wind heatmap")
        case.page.wait_for_function("window.rasterWrites > 0")
        raster_writes = case.page.evaluate("window.rasterWrites")
        case.page.evaluate("map.panBy([18, 0], {animate:false})")
        case.page.wait_for_timeout(400)
        results["heatmap_raster_rebuilds_on_cached_pan"] = case.page.evaluate("window.rasterWrites") - raster_writes
        print(json.dumps(results, indent=2))
    finally:
        case.doCleanups()
        case.doClassCleanups()


if __name__ == "__main__":
    run()

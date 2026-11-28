# MarineCast 3.1.5 desktop wind map

## Causes and changes

Desktop and phone maps shared the same viewport sampling target, a 180 ms movement debounce and a three-task request queue. Expanded desktop spread a similar number of labels over more pixels. Each uncached sample needs an NWS coordinate lookup and may also need a grid download. A center-first queue could leave both edges empty until late in the request cycle. Each progressive draw also formatted readings for unchanged markers before checking whether their DOM had to change.

Desktop layouts with a fine pointer and at least 760 px of map width now use a denser regional lattice, prioritize interpolation anchors and then visible sectors, and use an 85 ms movement debounce and a bounded five-task queue. The phone lattice, 180 ms debounce and three-task queue remain in place. Existing spatial cache reuse now applies at more desktop zoom levels when a fresh published polygon proves the sample falls inside its cell. Unchanged wind markers skip formatting. Existing provider cooldown and stale overlay rules still apply.

The popup used to combine several states under “No fresh published grid forecast at this point.” It now checks a clicked coordinate when a fresh published polygon does not already resolve it. It distinguishes lookup in progress, a missing forecast hour, unavailable point coverage and a failed refresh. An eligible stale reading includes its fetch time. Coordinates without source readings stay unavailable. This still uses the NWS forecast API and exact lookup cache. Windy is a deliberate external link below the Map controls. [NWS API](https://www.weather.gov/documentation/services-web-api)

## Local benchmark

One controlled run per viewport and release in Chromium with 180 ms latency added to each mocked NWS request. The desktop browser viewport was 1440 × 900 with the map expanded, and the phone emulated iPhone 13. “First new label” measures the first newly attached, visible reading after the action. Request-cycle time includes movement debounce and queued requests. Published geographic coverage, physical devices and production network latency are outside the fixture.

| Scenario | 3.1.4 | 3.1.5 |
| --- | --- | --- |
| Desktop pan into new area | 396 ms first new label · 8 visible labels · 929 ms request cycle · 12 requests | 296 ms first new label · 16 visible labels · 1,012 ms request cycle · 21 requests |
| Desktop close zoom | 401 ms first new label · 13 visible labels · 2,234 ms request cycle · 31 requests | 300 ms first new label · 13 visible labels · 1,217 ms request cycle · 30 requests |
| Phone pan into new area | 396 ms first new label · 4 visible labels · 929 ms request cycle · 12 requests | 395 ms first new label · 4 visible labels · 929 ms request cycle · 12 requests |
| Phone close zoom | 388 ms first new label · 17 visible labels · 2,605 ms request cycle · 37 requests | 388 ms first new label · 17 visible labels · 2,588 ms request cycle · 37 requests |

Short cached pans used zero NWS requests and zero heat raster rebuilds in both versions. The denser new desktop viewport traded more NWS coordinate calls and a slightly longer full queue for faster first new readings and more visible labels. Reduced-motion mode isolates loading from physical-device animation and battery use.

To reproduce, use `MARINECAST_BENCH_DESKTOP=1 python tests/benchmark_map.py` for expanded desktop and omit that variable for iPhone emulation. Point `MARINECAST_BENCH_ROOT` at an archived 3.1.4 tree for the baseline.

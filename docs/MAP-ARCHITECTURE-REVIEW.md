# MarineCast private map architecture review

The physical iPhone review rejected the earlier protected preview. Keep 3.4.3 available and its stored data intact. The draft is a diagnostic implementation, with no release or replacement implied.

## Findings

The earlier preview drew a fixed rectangular water mask at the Golden Gate, placed regional land polygons clipped to source boxes on top of a generalized coastline, and drew Bay/Delta detail only inside a single fixed region at close zoom. That architecture can expose seams, abrupt changes in feature density, conflicting shoreline edges and large areas with few labels. Adding more selected rectangles would preserve the discontinuity. Existing NOAA ENC Direct, USGS NHD and Natural Earth assets are useful provenance and comparison sources, but the currently packaged extracts cannot match the original street-map basemap.

Forecast coverage is independent of cartographic coverage. Preserve published NWS grid references, official station IDs and forecast zones in the forecast adapter. Avoid a point forecast from a nearby grid outside verified support. A catalog cell or region with no valid reading should show unavailable or a labeled regional forecast where official output supports it. A better coastline cannot fill weather-data gaps. The map can select a published zone without changing the saved fishing point.

## Options and trade-offs

| Architecture | Size and cost | Privacy and iPhone implications |
| --- | --- | --- |
| Original 3.4.3 OSM raster tiles | Measured package ships no raster archive. Tile use remains subject to the OSMF public service policy. | Broad geographic labels and continuous geographic coverage. Live tile coordinates disclose viewed cells. Fixed styling, network pan/zoom and tile-cache dependence make it unsuitable as the private default. |
| Current Leaflet local vectors with authoritative source layers | About 259 KiB gzip for the existing three optional detail/context/bridge assets. Can fit the existing static Pages budget. | Local Canvas rendering and zero public tile traffic. Rendering at close zoom is sensitive to visible vertex count. Scoped geometry still lacks many labels, streets, topology outside the existing extent and adequate coverage parity. Keep as a fallback and a control for tests. |
| **Recommended pilot: fixed complete regional OSM vector package** | Geofabrik reports a Northern California source PBF of approximately 625 MB at build time. Device archive target is 10–20 MiB and under the 25 MiB Pages single-file limit. These are engineering budgets, pending measurement of a generated extract. Under Free static asset limits, expected incremental hosting cost is $0. A 15 MiB archive served to 1,000 fresh installs is about 14.6 GiB of transfer. | One fixed download for everyone using the pilot, then decode locally. Use MapLibre with a local archive or equivalent WebGL renderer, bundled fonts/styles, local vector tiles, and a fallback for WebGL context loss. After warm-up, no outbound basemap request should depend on zoom, viewport or pins. Upfront transfer, browser eviction and WebGL memory must be measured on iPhone. |
| Self-hosted PMTiles HTTP Range or tile service | Fetch only needed ranges or tiles. Can exceed Pages file-size limits or require many static files. Larger storage or Workers can incur cost if Free limits are exceeded. | Smoother cold transfer, but zoom/tile or byte-range requests reveal viewport information to the app host or storage provider. Use only if an explicit online mode and corresponding privacy terms are separately approved. Zero third-party requests alone would be insufficient. |

Primary sources: [Geofabrik Northern California](https://download.geofabrik.de/north-america/us/california/norcal.html), [Cloudflare Pages limits](https://developers.cloudflare.com/pages/platform/limits/), [static asset pricing](https://developers.cloudflare.com/pages/functions/pricing/), [PMTiles request model](https://docs.protomaps.com/pmtiles/), [OSMF tile policy](https://operations.osmfoundation.org/policies/tiles/).

## Pilot implementation and acceptance

1. Obtain a dated regional OSM extract from Geofabrik, record its identity and hash, then build a continuous target region with enough buffer around Bay, Delta and offshore views to keep source boundaries outside the initial test cameras. Select waterways, land/water areas, islands, local roads where useful, place/bridge names and verified access features. Resolve coastline topology before tile clipping. Marine weather, bathymetry and navigational aids remain separate sources. Direct download from this workspace returned tunnel HTTP 403. No new extract was ingested.
2. Build low-zoom and close-detail levels from the same topology. Use one fixed regional fetch, locally persisted tiles or an archive opened locally, and viewport-bounded worker decoding. Avoid on-demand glyph, sprite, tile and Range requests. Benchmark a free static Pages package first. A visible out-of-area fallback is preferable to a fake rectangular fill or unsupported detail.
3. Keep private pins, tap and crosshair selection local. Render forecast zones in a separate selectable overlay and expose official zone links. Keep wind/gust particles and scalar overlays independent of the basemap; throttle render and provider refresh, label source age, and gate interpolation to verified cells. Provide no-heading and reduced-motion fallbacks. Select accessible labels without overlap at common zooms.
4. Compare matched public cameras at Delta channels, Bay, Golden Gate, Farallones, coastal/offshore, and zone boundaries in light and dark. Compare installed 3.4.3 and a candidate on the same physical iPhone. Measure cold/warm first draw, drag/zoom long tasks, frame pacing, memory or WebGL resets, battery, downloaded bytes and cache eviction. Require zero viewport-linked basemap network traffic after fixed archive download. Retain the existing crosshair, favorites, tides/currents and official forecast flows.
5. Produce both the usable tiles and the exact database extract for this distribution. Record source date, extract boundary, tool versions, transformation steps and checksums. Bundle a copy in the preview and serve it alongside any approved distribution. Keep NOAA and USGS layers separately identified. Preserve visible OSM contributor credit and an obvious ODbL/source link. Review MapLibre, archive reader, fonts and other notices if they are added. [OSM license](https://www.openstreetmap.org/copyright) · [OSMF attribution guidelines](https://osmfoundation.org/wiki/Licence/Attribution_Guidelines)

## What this branch tests

The explicit rectangular water fill is removed. Complete published Farallon island polygons can render above the continuous fallback; regional clipped land polygons are withheld. Public landmarks are filtered and deconflicted locally, while the existing viewport-bounded Delta layers remain. Forecast zones can be tapped without moving the saved location, and the zone popup is suppressed during crosshair placement. This does not produce a comprehensive OSM archive or coastline parity. The app preserves detailed shore/water from its bounded sources and still needs verified source geometry before replacement.

The branch includes the corrected ODbL source and license link, exact seven-way derived extract and SHA-256, license text, and vendor notices. These cover the known packaging and attribution gaps; final licensing sign-off remains open. No settings, deployment or customer data were touched.

## Test evidence

Seven targeted iPhone-sized Chromium tests passed, including zone selection and crosshair isolation, both themes, local fixed assets and cache recovery, close-zoom Point Sur forecast reuse, and nonoverlapping wind labels. Public package staging passed and verified the extract checksum and empty beta configuration.

Single recorded warm overlay comparison with mocked NWS at 180 ms/request:

| Metric | Earlier private preview | Architecture draft |
| --- | ---: | ---: |
| First visible wind label after short pan | 6 ms | 5 ms |
| First visible wind label at close zoom | 8 ms | 5 ms |
| First visible wind label in a new area | 395 ms | 398 ms |
| Public provider requests in new area | 8 | 8 |
| Third-party tile requests | 0 | 0 |

Differences are within a single frame and establish no speed improvement. Historical same-harness measurements with stubbed 3.4.3 raster tiles found a 16.7 ms median cached-pan frame interval on both legacy raster and the earlier private prototype. These runs do not establish original-map visual parity, native memory or battery consumption.

# Regional vector prototype

Internal, standalone architecture review for PR #45. This serves synthetic review interactions and public geographic data only. It never reads MarineCast account data, and the normal application build excludes this directory.

## Reproduce locally

Requires Node.js, npm and (for benchmark) Python with Playwright. From this directory run `npm ci --ignore-scripts`, then `npm run build -- ./dist`. Point a static localhost server at `dist` and open the root origin. It includes a service worker and cache; choose a separate localhost port from other MarineCast builds. No production deployment.

The build turns the existing checked-in and sourced Natural Earth overview, complete NOAA ENC Direct Farallon polygons and bridge lines, USGS NHD hydro areas, NOAA shoreline, verified facilities and public labels into local vector tiles. It uses the detail available at the source resolution, with z14 derived tiles and zoom above that handled by renderer overzoom. Cutoffs are based on geographic scope and tiling rather than a hosting byte target. Land and water details do not have matching quality across the complete pack extent. The Bay/Delta detail inputs are still geographically scoped. OSM's existing bridge extract is distributed separately with attribution and exact checksum; its geometry is not mixed into the archive. The Northern California OSM PBF was blocked from this workspace by the download proxy. The prototype is an exploration of storage and renderer behavior while waiting for a broader licensed source extract.

The pack is downloaded once, checked against the manifest SHA-256, retained in Cache Storage and read locally with PMTiles FileSource. Labels use local DOM text. The standalone picker stores a private mock pin in its own origin. It does not use the production fishing workflow or account adapter; see the integrated review controls below. The existing product stays separate. The MapLibre and PMTiles notices are included, with final distribution and bundled dependency review pending.

## Comparison

Set `MARINECAST_REGIONAL_ROOT` to the built directory, `MARINECAST_ORIGINAL_ROOT` to a separate checkout of 3.4.3 at `61d26fc`, and `MARINECAST_COMPARE_OUTPUT` to a private output directory. Run `python compare.py`. Set `MARINECAST_BROWSER_PATH` for Chromium if needed. The comparison visits five public geographic cameras. The original uses its ordinary online map requests, and weather calls are excluded from the baseline comparison. Flat color, unavailable tiles or incomplete frames are not a geographic parity pass. Sizes are exact for this prototype. Desktop software rendering timing is not a physical iPhone result.

## Recorded results

The archive is 2,069,497 bytes (1.97 MiB), 11,253 tiles, SHA-256 `308ec5b0a7b11658fb2afaa6a01b59a535215d84ee33742a6b458d4c9b9c6057`. Two builds reproduced the same archive. The complete uncompressed startup transfer is 3,123,892 bytes, or an estimated 2,341,582 bytes with gzip for the shell and already compressed archive unchanged. Chromium estimated 5,154,886 bytes of origin storage after warm-up.

Across three local iPhone-sized Chromium runs using SwiftShader, time from initialization to initial map idle was 749–814 ms cold and 467–606 ms warm. The archive fetch, checksum and cache phase took 97–155 ms cold and 10–20 ms warm. Forty scripted pan steps had 67–83 ms median and 83–100 ms p95 frame gaps. These are software GPU timings and are insufficient to claim smooth physical iPhone performance. One archive request and zero third-party HTTP requests were recorded across pan, zoom, theme changes, pin selection and an offline relaunch. The exact chosen local point survived the offline restart.

A fresh 3.4.3 timing attempt could not load any of the original raster tiles in Chromium. The visual comparison pairs the previously captured live 3.4.3 map with the new matched 334×372 CSS pixel cameras and the same public centers and zooms. The original has more complete geographic features and readable land labels. The current vectors expose discontinuities in the Delta and still have limited nearshore/offshore context. Preserve 3.4.3 as the basemap until the source and device gates pass.

The measured archive fits existing Pages without quality budgeting. Its size is not a prediction for a comprehensive OSM-based pack. Use paid R2 or another approved object store if the real full-detail archive exceeds Pages' 25 MiB per-file ceiling or version retention justifies it. Keep whole-region retrieval to avoid viewport-linked range calls.

## Full-detail source handoff

The proxy returned 403 for Northern California Geofabrik PBF, BBBike San Francisco, OSM land polygons and the Protomaps archive endpoint. A 403 does not indicate the publisher has removed the file. Do not route around the workspace restriction or bulk-download public raster tiles. Use one of these independent acquisition paths:

1. **Preferred proof: dated Protomaps cutout.** On an authorized Windows workstation with the official PMTiles CLI, select a known available dated release from the [publisher build list](https://maps.protomaps.com/builds/). Run `pmtiles extract https://build.protomaps.com/YYYYMMDD.pmtiles marinecast-region.pmtiles --bbox=-124.85,36.15,-121.15,38.60`. Substitute the selected date. Preserve maximum source zoom. The CLI reads only the public bounding box at build time. No saved location or customer data is needed. Verify the release attribution and distribution instructions and retain the publisher's build provenance.
2. **Higher detail if the daily style loses needed channels or launches.** Obtain the dated [Geofabrik Northern California PBF](https://download.geofabrik.de/north-america/us/california/norcal.html) and its publisher checksum from an authorized workstation or a separately approved runner. Use the [Protomaps/Planetiler build](https://docs.protomaps.com/basemaps/build), preserve coastal topology before clipping and inspect the resulting marine feature types. Include OSM waterway geometry, islands, roads, places and permitted access labels; cross-check nautical features against official NOAA layers. Retain the exact applicable data extract, transformation inputs/versions, checksums and required ODbL notices.
3. **Paid fallback.** Obtain a quote for downloadable regional vector tiles whose commercial terms explicitly allow offline PWA distribution to customers. [MapTiler On-Prem](https://www.maptiler.com/data/pricing/) has a commercial product, but its Standard tier is for an internal app with user limits. Request written customer-facing redistribution terms and coverage samples. Paid hosting alone does not create better data. A hosted SDK whose traffic reveals precise viewed areas is unsuitable for the private mode.

The preferred cutout can be retained in a restricted transfer location. Keep it outside Git history and review sharing and licensing before transfer. Build the normal standalone shell using the instructions above, then stage the candidate:

```
node import-osm.mjs ./dist /path/to/marinecast-region.pmtiles /path/to/provenance.json
```

The provenance JSON contains `source` (full dated Protomaps HTTPS URL), `license` (`ODbL-1.0`) and `sha256` (lowercase SHA-256 of the exact cutout). On Windows, `(Get-FileHash -Algorithm SHA256 .\marinecast-region.pmtiles).Hash.ToLowerInvariant()` gives the archive checksum. The import checks the data against the manifest, expected source layers and representative tile presence. These checks establish structure and coverage samples, not readable labels or continuous waterways. The client exposes the exact imported archive for licensing review. Runtime loads the whole local pack and never repeats the build-time geographic range requests.

## Integrated controls

The standalone shell now supports explicit GPS, local crosshair selection, selectable official marine forecast zones and wind/gust cell fills from the verified public NWS catalog. Weather refresh targets only the fixed selected public camera and a bounded set of published grid references. GPS, pan and crosshair coordinates never enter forecast request URLs. Cached readings are visibly marked potentially outdated. No interpolation or representation of full-cell coverage beyond the selected catalog is attempted. The standalone review still leaves the production shell, original map, account data and service worker untouched.

The full-detail comparison gate remains open until a licensed OSM cutout is staged, verified against continuous Delta waterways and geographic labels, and captured at the same cameras as original 3.4.3. Keep the physical iPhone test queued behind that gate. The prior 3.4.3 live raster captures are the visual baseline; the latest environment could not reproduce those raster requests.

The integrated iPhone-sized Chromium test passed simulated GPS, crosshair persistence, marine-zone linking, fixture wind/gust conversion, geographic request privacy and cached weather labeling. It issued 24 requests against published NWS grid paths for two explicit weather selections and zero third-party requests during the basemap-only test. A live probe of MTR/78,106 confirmed official wind and gust unit metadata. The final integration test recorded 1,187 ms cold and 1,084 ms warm map readiness and a 100 ms scripted-pan p95 under desktop SwiftShader. These results do not establish physical iPhone speed. The OSM importer rejected the existing fallback archive as an incompatible schema; a real Protomaps cutout is still required to exercise the success path.

## Geofabrik PBF build (private workspace)

The owner supplied the dated official Northern California extract after Geofabrik MD5 verification. Cloud file was independently measured at 657,581,593 bytes, SHA-256 `a09144b27003d5b3583e643a019f7c2639ea7f9d621c12d4edd47012910e5b96` and MD5 `bc14d98d1b04fcc9d79a69c2d641c125`. Keep that PBF outside Git and public app assets. Public OSM inputs, generated data, and private product source each have distinct custody and licensing requirements.

From this directory, using a private scratch directory, a fresh Python environment and Node:

```sh
python -m pip install osmium==4.1.1 shapely==2.1.2 numpy==2.2.6
npm ci --ignore-scripts
python extract-osm.py /path/to/norcal-261130.osm.pbf /private/scratch/region-osm.json
python assemble-coast.py /private/scratch/region-osm.json /private/scratch/region-topology.json
npm run build -- /private/scratch/map-bundle /private/scratch/region-topology.json
```

OSM ways use complete referenced geometry where present. Missing nodes cause the relevant way to be skipped, rather than falsely joining banks. Coastline closure is based on OSM's land-on-left convention; known public land/water anchors fail closed. Water areas use assembled OSM multipolygon rings. The detailed prototype covers the fixed public region and emits z15 vector tiles without a size cap. The browser uses at most 2× device pixel ratio to reduce GPU work; that does not omit geographic data. The archive hash and source checksum are written to the build manifest. The exact ODbL derived geometry is kept as a separate file with the bundle and linked from visible attribution. The fallback and Protomaps import paths are independent.

Final distribution still requires review of ODbL source availability, MapLibre and PMTiles bundled dependency notices, and a hardware comparison. The render is a planning aid and does not establish safe navigation or legal access.

### Geofabrik build results

The complete regional run generated 448 coastal faces and emitted 446 land polygons. All five independent land/water anchors passed. It retains 13,043 water areas, 74,480 waterway segments, 785,035 road segments and 3,068 OSM label points. The memory-aware packer indexes layers sequentially and concatenates their repeated MVT protobuf fields before compression, preserving detail and avoiding simultaneous large indexes.

The z15 archive is 132,984,697 bytes (126.82 MiB) across 43,292 tiles with SHA-256 `7f5c8ae7526a1fb1539b1b8ef02d8e7ac0bbb7e35be6c5077d15ee24ee622ed6`. The separate exact derived database is about 299 MiB uncompressed. Neither is stored in Git. The public app packaging allowlist excludes this prototype. Use approved object storage such as R2 for fixed full-region delivery and the durable ODbL extract if approved. The file size exceeds the Pages single-asset limit. Shared static storage consumption at this size is well below the previously researched R2 10 GB-month Standard allowance, subject to actual billing and existing usage.

An iPhone-sized Chromium run with software WebGL rendered and verified the water, waterway, land, road and named features. Five visual captures used the same public camera positions as recorded live 3.4.3 imagery. The candidate shows continuous sampled Delta channels and stronger regional topology than the previous fallback. The original retains established styling and finer contextual labels in several views. The prototype is not a navigational product or a production replacement.

The full pack had one local HTTP archive request. Basemap pan, zoom, saved crosshair and offline relaunch made zero third-party HTTP requests. Wind and gust tests used 24 fixture responses across two explicit selection actions with published NWS grid URLs only. Local GPS, zone linking, light mode, archive and derivative attribution, no renderer errors and cached-weather labeling passed. Cold/warm map-ready timings were 1,688/1,033 ms, with 33/67 ms median/p95 scripted frame intervals in desktop software WebGL. Browser origin storage was about 131.66 MiB. No physical iPhone performance result is claimed. Compare production map, overlay integration, mobile storage and battery before any release. Reconcile the remaining bundled dependency notice evidence, including the npm murmurhash-js package's missing standalone notice, before device approval.

### Download and hosting review

The review build now waits for a deliberate download, verifies byte count and SHA-256 before changing the installed map, and keeps the prior download if an update fails. The storage control clears only map caches. Specify `bay-delta` or `coast` as the final build argument for narrower fixed regions at the same detail level. See [the R2 distribution and acceptance plan](../../docs/REGIONAL-MAP-R2-REVIEW.md).

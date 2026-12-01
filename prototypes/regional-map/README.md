# Regional vector prototype

Internal, standalone architecture review for PR #45. This serves synthetic review interactions and public geographic data only. It never reads MarineCast account data, and the normal application build excludes this directory.

## Reproduce locally

Requires Node.js, npm and (for benchmark) Python with Playwright. From this directory run `npm ci --ignore-scripts`, then `npm run build -- ./dist`. Point a static localhost server at `dist` and open the root origin. It includes a service worker and cache; choose a separate localhost port from other MarineCast builds. No production deployment.

The build turns the existing checked-in and sourced Natural Earth overview, complete NOAA ENC Direct Farallon polygons and bridge lines, USGS NHD hydro areas, NOAA shoreline, verified facilities and public labels into local vector tiles. It uses the detail available at the source resolution, with z14 derived tiles and zoom above that handled by renderer overzoom. Cutoffs are based on geographic scope and tiling rather than a hosting byte target. Land and water details do not have matching quality across the complete pack extent. The Bay/Delta detail inputs are still geographically scoped. OSM's existing bridge extract is distributed separately with attribution and exact checksum; its geometry is not mixed into the archive. The Northern California OSM PBF was blocked from this workspace by the download proxy. The prototype is an exploration of storage and renderer behavior while waiting for a broader licensed source extract.

The pack is downloaded once, checked against the manifest SHA-256, retained in Cache Storage and read locally with PMTiles FileSource. Labels use local DOM text. The standalone picker stores a private mock pin in its own origin. It does not implement the production wind, gust, marine zones, fishing workflows, or GPS adapter. The existing product stays separate. The MapLibre and PMTiles notices are included, with final distribution and bundled dependency review pending.

## Comparison

Set `MARINECAST_REGIONAL_ROOT` to the built directory, `MARINECAST_ORIGINAL_ROOT` to a separate checkout of 3.4.3 at `61d26fc`, and `MARINECAST_COMPARE_OUTPUT` to a private output directory. Run `python compare.py`. Set `MARINECAST_BROWSER_PATH` for Chromium if needed. The comparison visits five public geographic cameras. The original uses its ordinary online map requests, and weather calls are excluded from the baseline comparison. Flat color, unavailable tiles or incomplete frames are not a geographic parity pass. Sizes are exact for this prototype. Desktop software rendering timing is not a physical iPhone result.

## Recorded results

The archive is 2,069,497 bytes (1.97 MiB), 11,253 tiles, SHA-256 `308ec5b0a7b11658fb2afaa6a01b59a535215d84ee33742a6b458d4c9b9c6057`. Two builds reproduced the same archive. The complete uncompressed startup transfer is 3,123,892 bytes, or an estimated 2,341,582 bytes with gzip for the shell and already compressed archive unchanged. Chromium estimated 5,154,886 bytes of origin storage after warm-up.

Across three local iPhone-sized Chromium runs using SwiftShader, time from initialization to initial map idle was 749–814 ms cold and 467–606 ms warm. The archive fetch, checksum and cache phase took 97–155 ms cold and 10–20 ms warm. Forty scripted pan steps had 67–83 ms median and 83–100 ms p95 frame gaps. These are software GPU timings and are insufficient to claim smooth physical iPhone performance. One archive request and zero third-party HTTP requests were recorded across pan, zoom, theme changes, pin selection and an offline relaunch. The exact chosen local point survived the offline restart.

A fresh 3.4.3 timing attempt could not load any of the original raster tiles in Chromium. The visual comparison pairs the previously captured live 3.4.3 map with the new matched 334×372 CSS pixel cameras and the same public centers and zooms. The original has more complete geographic features and readable land labels. The current vectors expose discontinuities in the Delta and still have limited nearshore/offshore context. Preserve 3.4.3 as the basemap until the source and device gates pass.

The measured archive fits existing Pages without quality budgeting. Its size is not a prediction for a comprehensive OSM-based pack. Use paid R2 or another approved object store if the real full-detail archive exceeds Pages' 25 MiB per-file ceiling or version retention justifies it. Keep whole-region retrieval to avoid viewport-linked range calls.

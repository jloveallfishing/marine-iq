# Regional map distribution and R2 review

This is a local prototype in draft PR #45. R2 is the proposed distribution architecture. The production beta build continues to exclude the private review shell, generated map archives and OSM build input.

## Fixed downloads

| Pack | Public bounds (west, south, east, north) | Design |
|---|---|---|
| California Delta, San Francisco Bay and offshore | −124.85, 36.15, −121.15, 38.60 | Complete regional bundle |
| San Francisco Bay and Delta | −122.75, 37.35, −121.15, 38.60 | Same layers and zoom 15 in a smaller download |
| Pacific Coast and offshore | −124.85, 36.15, −121.65, 38.56 | Same layers and zoom 15, overlaps the Bay pack at the Golden Gate |

Build with `node --max-old-space-size=5500 prototypes/regional-map/build.mjs EMPTY_OUTPUT VERIFIED_DERIVED_JSON REGION_ID`. IDs are `full`, `bay-delta` and `coast`. The local shell installs the single pack supplied with that build. A hosted public-ID picker and device storage index across multiple packs are future integration work. Keep the complete bundle available for trips that span regions. Ship smaller named footprints as complete downloads, preserving source detail inside each footprint. Separate optional inland road detail only if visual testing confirms water and label quality. A comparison of geography at the same camera should include features at pack seams. Aircraft mode should make outside-coverage boundaries clear.

MapLibre reads only from a verified local PMTiles file after download. A download is a deliberate choice of a fixed, public region. The app sends neither a GPS coordinate nor tile keys or a map-window query to fetch it. Wind and gust requests use the existing public NWS grid references. This approach discloses the named region and normal network metadata to the first-party host. Exact pins remain local. Cached packs can be evicted by the OS and are disposable. A map download is separate from fishing records and settings.

Measured from the verified data. All packs use the same tile generation settings and z15 ceiling.

| Pack | Archive bytes | Size | Tiles |
|---|---:|---:|---:|
| Full region | 132,984,697 | 126.82 MiB | 43,292 |
| Bay and Delta | 93,371,671 | 89.05 MiB | 25,806 |
| Coast and offshore | 98,007,303 | 93.47 MiB | 25,129 |

The coastal pack includes Point Sur and the Monterey-area coast. Loading both smaller packs consumes more storage than installing the full region once.

## Cloudflare configuration after approval

1. Keep the existing production beta application untouched. Use the isolated owner-only `marinecast-map-review` deployment and confirm its current protection before adding application assets. Verify the canonical Pages hostname, preview aliases and exact hashed deployment hostnames unauthenticated and as the approved owner.
2. Create a private Standard storage bucket named `marinecast-regional-review`. Leave `r2.dev`, public custom domains and CORS disabled. Bind it as `REGION_PACKS` to a same-origin Pages Function in the isolated project. Use separate storage and environment bindings before any wider release.
3. Stage immutable objects under `regions/<fixed-region-id>/<archive-sha256>/`. Include the full archive, its manifest, the licensed geographic derivative and attribution. Upload via a bucket-scoped credential kept outside browser code and revoke one-time upload access after verification. Use checksums to compare staged bytes to the approved local package. Publish the release pointer only after verification. Retain the previous immutable release for rollback. Catalog rollback changes the served pointer and preserves verified device copies.
4. Require Cloudflare Access on the shell and download endpoints. The function must independently validate the Access assertion signature, expiry, exact team issuer and environment-specific Access application audience and approved owner identity. Return 401/403 for missing, expired or mismatched claims. No privileged token belongs in a URL, manifest, service worker, or app bundle. Gate reviews and hashed hostnames before serving payloads.
5. Allow only GET on fixed catalog routes for allowed region IDs and release hashes. Pin the archive address in the approved manifest so switching the catalog during a transfer cannot substitute bytes. Stream full objects and set exact Content-Length, Content-Type and private, no-store response caching. Reject range requests on the map download API. Serve the same complete object regardless of zoom or current location. Require redirect-free same-origin responses. Do not record coordinates, typed searches, browser storage, authorization headers or recovery secrets in logs.
6. Test protected downloads for valid owner, anonymous visitor, unauthorized account, expired access, invalid/wrong-audience tokens, attempted range reads and unknown IDs. Run against the full package and verify the actual deployment URL. Preserve existing production and offline access controls.

An authorized device retains the offline copy after access expires. Access controls future requests. It cannot revoke bytes already delivered to a browser. Owner-only review should use an owner-controlled device and synthetic pins. Server tokens, R2 provisioning, policies and deployment stay pending explicit approval.

## Monthly operating estimate

Assumptions are two full pack downloads per user per month, 132,984,697 bytes per pack, one un-ranged R2 object read per pack, and an additional catalog/metadata read per download. Two release generations of all three archives and two ~299 MiB derived data objects are within 2 GB. Pricing uses the account-wide monthly Standard allowances and excludes unrelated projects, Auth/Access licensing and compute overages. Region packs are immutable and rarely written.

| Users | Approximate traffic | Approximate R2 reads | Incremental R2 if allowance available |
|---:|---:|---:|---:|
| 10 | 2.66 GB | 40 | $0 |
| 100 | 26.6 GB | 400 | $0 |
| 1,000 | 266 GB | 4,000 | $0 |
| 5,000 | 1.33 TB | 20,000 | $0 |
| 10,000 | 2.66 TB | 40,000 | $0 |

Standard R2 includes 10 GB-month, one million Class A and 10 million Class B operations monthly, with free egress. Above those allowances, list prices are $0.015 per GB-month, $4.50 per million Class A and $0.36 per million Class B, subject to Cloudflare rounding. Owner-only review fits the $0 operating scenario if account allowances are available. Workers Free lists 100,000 requests per day and Workers Paid starts at $5 per month. At a $10 budget, reevaluate Workers Paid if measured launch traffic exceeds free limits. The $25 and $50 budgets are options for measured traffic, maintenance or service requirements after a broader release estimate. Confirm account provisioning and billing requirements separately before activation.

- [R2 pricing](https://developers.cloudflare.com/r2/pricing/)
- [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/)
- [Pages limits](https://developers.cloudflare.com/pages/platform/limits/)
- [Cloudflare Access JWT validation](https://developers.cloudflare.com/cloudflare-one/identity/authorization-cookie/validating-json/)
- [R2 Worker bindings](https://developers.cloudflare.com/r2/api/workers/workers-api-usage/)

## Licensing and repository handoff

The pinned MapLibre bundle includes both `murmurhash-js@1.0.0` implementations plus its wrapper. The two packaged implementations match Gary Court's primary repository apart from CommonJS export wrappers. The fork's npm metadata declares MIT. Gary Court's pinned upstream README includes the copyright and full MIT grant. The builder carries this notice and the pinned PMTiles BSD-3-Clause notice into the actual notice directory and inventory. Dot still needs the final package inventory and ODbL distribution evidence for review. [Upstream MIT notice](https://github.com/garycourt/murmurhash-js/blob/0197ce38bedac0e05f40b9d7152095d06db8292c/README.md#license-mit)

Carry forward the verified dated Geofabrik extract provenance, OpenStreetMap contributor credit, ODbL notice, exact derived geographic data and matching documentation. Keep the raw PBF, generated PMTiles, derived data and transfer credentials out of Git. Make the exact geographic derivative for each release obtainable by the relevant recipients with its hash and license, independent of access to proprietary app source. Internal review and commercial distribution must each be assessed under applicable terms. Keep build scripts, versioned evidence, checksums, capture dates and rollback records with Dot's IP inventory. A private repository transition is separate from ODbL obligations and R2 authorization. Do not alter visibility or existing GitHub Pages behavior in this review.

## Local integration results

The iPhone-sized Chromium run against the actual 126.82 MiB archive passed first explicit download, checksum verification, unchanged release check without a download, bad-checksum rollback, low-quota rejection, offline relaunch, local GPS and crosshair, zone linking, light appearance, cache removal with pin preservation, and public-reference wind/gust fixtures. It saw zero third-party requests during the basemap-only sequence, one real archive fetch and one synthetic bad update. Cold/warm times to ready were 2.27/1.25 seconds in that run and browser storage was about 131.67 MiB. Scripted median/p95 frames were 67/100 ms in desktop software WebGL. A separate run measured 33/67 ms, so the desktop numbers do not establish a mobile performance improvement. The five 3.4.3 comparison sites use the prior same-camera references. The new labels prioritize waterways, marine landmarks, marinas and launches before lower-priority landmarks and preserve collision checks. Physical readability and hosted access/transfer remain unverified.

The local beta deployment build completed with 64 files and empty hosted beta config. Review code, map packages, raw data and source extract were excluded. The Pages Function and integration into the production app remain gated work. Catch logging and encrypted synchronization code were outside this change.

## Physical iPhone acceptance

1. Once hosted access, package and licensing gates are approved, use Safari and an installed Home Screen copy, with synthetic pins only. Use a fresh signed-out session and confirm the exact URL cannot return map bytes. Sign in as owner and install each region on Wi-Fi. Record iPhone model, iOS, transfer time, first map render, storage shown, responsiveness and peak temperature impression. Repeat one full download on cellular where appropriate.
2. Exercise full-screen zoom, pan, crosshair, GPS with a test coordinate, reopen the last pin, switch light/dark, select public marine zones and switch wind/gust. Compare the Delta, Bay shoreline, Golden Gate Bridge, Farallons and offshore at the same cameras as 3.4.3. Confirm recognizable names, narrow connected channels, landmarks, marina and ramp visibility where indexed, and readable labels out on the water. Record any pin or camera producing a third-party tile request as a failure.
3. Interrupt an update, deliberately return a nonmatching test hash, and test storage pressure. Confirm the previous pack remains available and app records remain intact. Verify successful update and compare exact bytes. Close the app, start airplane mode and reopen, pan, zoom and read the last pin. Weather freshness must be clear and unissued readings unavailable. Confirm cache-removal affects only map storage.
4. Record cold and warm timing, idle and gesture frame pacing and battery use against 3.4.3 on the same device. Confirm there is no browser termination during hashing at 127 MiB. If needed, use a worker-backed incremental hash and on-disk staging, then rerun these tests. Local software-rendered Chromium is useful for regressions. iPhone memory and battery behavior remain a distinct acceptance gate.

The map is a planning aid. Use official marine charts and current advisories for navigation.

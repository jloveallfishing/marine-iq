# MarineCast P0-01 — Public forecast references

The local catalog was built on December 1, 2026 from public NWS point, gridpoint and zone responses. The seed positions are MarineCast's existing public presets and fixed representative Bay, Delta, coastal and offshore references. No customer location was used to build it. The catalog retains the official polygon coordinates for 41 grid references and 26 zones. Generate a candidate with `python scripts/refresh_public_weather_catalog.py /tmp/nws-candidate.json` and compare against the bundled entries before updating them. Refresh it through a reviewed code change if NWS changes boundaries or grid IDs. Public source products and attribution remain subject to [NWS documentation](https://www.weather.gov/documentation/services-web-api) and [NOAA usage guidance](https://www.weather.gov/disclaimer).

## Request paths and coverage

- The app keeps GPS, selected coordinates, names, saved locations and local calculations in their current storage and uses no new storage keys. The selected private point is matched in-browser to an NWS grid polygon. The network sees a public grid ID. Nearby observations still use NWS or NOAA station identifiers and retain their source labels.
- Where the selected point is outside the bundled cells, the trip forecast can select a public reference in an overlapping official forecast zone within six approximate miles. It labels the source as **Regional fallback**. If there is no verified match, the forecast is unavailable. The map uses verified cells only and does not render the trip fallback as a local map reading. Pilot coverage is limited and previous out-of-catalog point lookups no longer run. Suppress local wind/current comparisons when wind is regional.
- Advisory requests use official forecast and county zone membership evaluated locally, including the matching reference cell’s forecast zone at land/water boundaries. Show the queried zones and retain an official NWS link even when coverage or the request is unavailable. Zone-based advisory results can be broader than the old point query. A missing advisory result is not a safety clearance.
- Exact private coordinates never enter a forecast, observation, or NWS active-advisory request. Grid, zone and station IDs still disclose a general area. Recent or future server-side geometry changes may require refreshing the catalog.

## Remaining RED privacy work

High-zoom third-party map tiles still disclose the viewport and can follow the local selection. Explicit Photon searches still send typed text. Optional Supabase sync still exports backend-readable records. These are separate work items, and no RED release blocker is marked closed.

## Physical iPhone verification after an approved protected build

1. Use Safari and the installed Home Screen app, with synthetic workspaces and dummy locations only. Cover a Bay point, a Delta point, nearshore and offshore, a regional match and an unsupported area. Retain the same protected origin for existing users.
2. Exercise GPS, center crosshair, save/reopen a favorite, reload the last selection, pan/zoom, expanded mode and wind point inspection. Compare the build to the same public grid or marine source and check that local favorites and logs retain their precise positions.
3. Capture network requests with Safari Web Inspector and a trusted Mac or an approved capture setup. Check NWS forecast URLs for grid IDs, alert URLs for zone IDs, and station URLs for public IDs. Compare daylight/overnight and offline freshness. Do not report personal positions or tokens. If a packet capture is unavailable, mark native network verification pending.
4. Verify active official alerts and fallback links can be opened without paid access. Check unknown readings and unsupported waters, station predictions, short and long pans, and that any remaining tile, search and sync behavior matches the disclosed risks.

No deployment is authorized by this change. Keep beta invitations disabled. Retain the existing 3.4.3 deployment and the identified 3.4.2 rollback candidate.

### Expanded pilot

The catalog now includes 77 verified public grid IDs and 29 zone geometries. Fixed public fixtures include 32 Bay, Delta, nearshore and offshore probes. At a verified public reference the official NWS point assignment takes precedence. In overlapping forecast-office footprints, the resolver uses an unambiguous matching official zone where possible and otherwise falls back to a labeled regional reference or no point forecast.

PZZ825 and PZZ830 are selected using local official polygons. The app retrieves the shared NOAA OPC OFF/PZ6 product over api.weather.gov, validates office, product code, issuance and zone-section expiry, and displays the matched regional bulletin separately from point-hour charts. The app leaves missing hourly readings unavailable and links to the official bulletin.

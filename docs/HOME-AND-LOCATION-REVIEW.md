# MarineCast 3.4.5 Home and location review

This draft stacks on the private map branch at 66eaad1. Review the P1 difference against that branch. Promotion requires separate approval and the open P0 privacy, licensing and device checks.

- Home restores the last saved selection through the existing location store and begins the same public-reference forecast request on entry. GPS remains user initiated. Conditions are the first section, with an explicit loading or unavailable state. The forecast wind strip renders when grid readings arrive, independently of the station and observation requests.
- Home and Forecast share the selected date and master Pacific time. Existing graph-specific sliders remain independent. Location and date changes invalidate prior requests. The official wind strip preserves gaps and source units. See below for the offline cache scope.
- The location panel uses existing local search, explicit public place lookup, GPS and map crosshair. It lists recent selections and existing favorites. Forecast providers still receive published grid, zone or station identifiers through the P0 resolver. Photon is still an explicit public-place lookup.
- Bay, Delta and Ocean layouts can prioritize tide/current and remember the two sections’ fold state independently. The zone selection does not change the selected point. See below for the expanded zone chooser and portable settings.
- Review desktop keyboard horizontal scrolling and physical iPhone swiping, layout order, contrast, fold persistence, the two official offshore zones and missing-data behavior. No baseline records, map data, regulations, membership access, production infrastructure or invitation flags were changed.

## Zone, offline and portable-settings follow-up

The Home chooser now lists all 12 marine IDs in the verified local geometry catalog. PZZ545 (Point Reyes to Pigeon Point, out to 10 NM) and PZZ571 (10–60 NM) were checked against their official NWS marine forecast endpoints. Nearshore and offshore outlooks are labeled regional and show issuance time. PZZ825/PZZ830 still use the official offshore bulletin and its expiration. Unverified or unavailable readings stay unavailable.

The Home wind strip and regional forecasts keep up to 12 public snapshots for 48 hours on this device. Cache keys use public grid/date or marine-zone IDs, and payloads contain forecast values and source timestamps. Offline and provider-failure display labels cached copies as potentially outdated. Station predictions and official alerts require a live request. The cache is local, optional and independent of backup data.

The version 2 backup supports an optional validated dashboard object, including layout, fold overrides and zone favorites. Current restore applies it via the consent checkbox; older clients can still restore the fishing records and will ignore the dashboard field. The encrypted prototype seals the full snapshot with the same format. Cross-device encrypted restore needs the reviewed branches combined and an isolated gateway test.

Data-and-license links in the map point to the distributed ODbL text and byte-identical Golden Gate extract. Keep the map preview internal pending licensing review.

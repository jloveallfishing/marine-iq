"""Build fixed, public Bay/Delta planning geometry. No user input or runtime queries."""
import argparse
import json
from pathlib import Path
from time import sleep
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from shapely import make_valid, union_all
from shapely.geometry import box, mapping, shape

NOAA = "https://gis.charttools.noaa.gov/arcgis/rest/services/encdirect/enc_harbour/MapServer"
USGS = "https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer"
BAY = (-122.65, 37.43, -122.05, 38.16)
DELTA = (-122.16, 37.74, -121.27, 38.39)


def fetch(url, params):
    request = Request(url + "?" + urlencode(params), headers={"User-Agent": "MarineCast public map build"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=40) as response:
                data = json.load(response)
            break
        except (TimeoutError, URLError):
            if attempt == 2:
                raise
            sleep(2 ** attempt)
    if "error" in data:
        raise RuntimeError(f"{url}: {data['error']}")
    return data


def features(service, layer, bounds):
    query = dict(where="1=1", geometry=",".join(map(str, bounds)),
                 geometryType="esriGeometryEnvelope", inSR=4326, outSR=4326,
                 spatialRel="esriSpatialRelIntersects")
    ids = fetch(f"{service}/{layer}/query", {**query, "f": "json", "returnIdsOnly": "true"})
    values = sorted(set(ids.get("objectIds") or []))
    if len(values) > 15000:
        raise ValueError(f"Unexpected source size for {service}/{layer}")
    batch_size = 80 if service == USGS else 150
    for start in range(0, len(values), batch_size):
        group = values[start:start + batch_size]
        page = fetch(f"{service}/{layer}/query", dict(
            objectIds=",".join(map(str, group)), outSR=4326, outFields="*", f="geojson"))
        if page.get("exceededTransferLimit") or len(page.get("features", [])) != len(group):
            raise ValueError(f"Truncated export for {service}/{layer}")
        yield from page["features"]


def rounded(value):
    return [rounded(item) for item in value] if isinstance(value, (tuple, list)) else round(value, 5)


def collect(service, layer, bounds, kind):
    allowed = {"shore": {"LineString", "MultiLineString"},
               "water": {"Polygon", "MultiPolygon"}, "facility": {"Point"}}[kind]
    clip = box(*bounds)
    rows = []
    for row in features(service, layer, bounds):
        if not row.get("geometry"):
            continue
        geom = shape(row["geometry"])
        if not geom.is_valid:
            geom = geom.buffer(0)
        geom = geom.intersection(clip).simplify(0.00004, preserve_topology=True)
        if geom.is_empty or geom.geom_type not in allowed:
            continue
        entry = {"type": geom.geom_type, "coordinates": rounded(mapping(geom)["coordinates"])}
        if kind == "facility":
            props = row.get("properties") or {}
            name = next((str(value).strip() for key, value in props.items()
                         if key.upper().split(".")[-1] == "OBJNAM" and value), "")
            entry["name"] = name[:120]
        rows.append(entry)
    if not rows:
        raise ValueError(f"Empty {kind} data from {service}/{layer}")
    return rows


def parts(geom, kind):
    if geom.geom_type == kind:
        yield geom
    elif hasattr(geom, "geoms"):
        for part in geom.geoms:
            yield from parts(part, kind)


def encode_path(points):
    previous = [0, 0]
    chunks = []
    for point in points:
        for axis, coordinate in enumerate(point[:2]):
            current = round(coordinate * 100000)
            delta = current - previous[axis]
            previous[axis] = current
            encoded = (delta << 1) ^ (delta >> 31)
            while encoded >= 32:
                chunks.append(chr((32 | (encoded & 31)) + 63))
                encoded >>= 5
            chunks.append(chr(encoded + 63))
    return "".join(chunks)


def pack(candidate):
    wet = [make_valid(shape(row)) for row in candidate["water"]]
    # Retain water bodies above roughly one hectare. Long reaches narrower than
    # the simplification tolerance can remain when supplied as larger polygons.
    water = union_all([geom for geom in wet if geom.area >= 0.000001], grid_size=0.00001)
    water = water.simplify(0.00015, preserve_topology=True)
    polys = [[encode_path(poly.exterior.coords), *(encode_path(ring.coords) for ring in poly.interiors)]
             for poly in parts(water, "Polygon")]
    shore = []
    for row in candidate["shore"]:
        geom = shape(row).simplify(0.00008)
        shore.extend(encode_path(line.coords) for line in parts(geom, "LineString") if line.length >= .0004)
    # Publicly listed facility coordinate, not the surveyed ramp position.
    facility = [*candidate["facility"], {"type": "Point", "coordinates": [-121.81912, 38.01982],
                                           "name": "Antioch Municipal Marina",
                                           "publicLaunch": True}]
    return {"version": 1, "shore": shore, "water": polys, "facility": facility}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--from-candidate", type=Path, help="Pack a reviewed raw candidate")
    parser.add_argument("--raw", action="store_true", help="Keep raw upstream extract for review")
    parser.add_argument("--shore-only", action="store_true", help="Review independent NOAA line layer extract")
    parser.add_argument("--shore-candidate", type=Path, help="Reuse separately verified shoreline extract")
    args = parser.parse_args()
    if args.shore_only:
        rows = collect(NOAA, 84, BAY, "shore") + collect(NOAA, 85, BAY, "shore")
        args.output.write_text(json.dumps(rows, separators=(",", ":")) + "\n")
        print(f"{len(rows)} NOAA shoreline features")
        return
    if args.from_candidate:
        detail = json.loads(args.from_candidate.read_text())
    else:
        layers = fetch(USGS, {"f": "json"})["layers"]
        area = next(row["id"] for row in layers if row["name"].lower() == "area - large scale")
        waterbody = next(row["id"] for row in layers if row["name"].lower() == "waterbody - large scale")
        shore = (json.loads(args.shore_candidate.read_text()) if args.shore_candidate else
                 collect(NOAA, 84, BAY, "shore") + collect(NOAA, 85, BAY, "shore"))
        if not isinstance(shore, list) or not shore:
            raise ValueError("Invalid shoreline candidate")
        detail = {"version": 1, "shore": shore,
                  "water": collect(USGS, area, DELTA, "water") +
                           collect(USGS, waterbody, DELTA, "water"),
                  "facility": collect(NOAA, 62, BAY, "facility")}
    if not args.raw:
        detail = pack(detail)
    payload = json.dumps(detail, ensure_ascii=False, separators=(",", ":")) + "\n"
    args.output.write_text(payload)
    print({key: len(detail[key]) for key in ("shore", "water", "facility")})
    print(f"{len(payload.encode())} bytes")


if __name__ == "__main__":
    main()

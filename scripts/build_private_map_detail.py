"""Build fixed, public Bay/Delta planning geometry. No user input or runtime queries."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from shapely.geometry import box, mapping, shape

NOAA = "https://gis.charttools.noaa.gov/arcgis/rest/services/encdirect/enc_harbour/MapServer"
USGS = "https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer"
BAY = (-122.65, 37.43, -122.05, 38.16)
DELTA = (-122.16, 37.74, -121.27, 38.39)


def fetch(url, params):
    request = Request(url + "?" + urlencode(params), headers={"User-Agent": "MarineCast public map build"})
    with urlopen(request, timeout=55) as response:
        data = json.load(response)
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
    for start in range(0, len(values), 150):
        group = values[start:start + 150]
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
        if kind == "shore":
            geom = geom.boundary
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    layers = fetch(USGS, {"f": "json"})["layers"]
    area = next(row["id"] for row in layers if row["name"].lower() == "area - large scale")
    waterbody = next(row["id"] for row in layers if row["name"].lower() == "waterbody - large scale")
    detail = {"version": 1, "shore": collect(NOAA, 233, BAY, "shore"),
              "water": collect(USGS, area, DELTA, "water") +
                       collect(USGS, waterbody, DELTA, "water"),
              "facility": collect(NOAA, 62, BAY, "facility")}
    payload = json.dumps(detail, ensure_ascii=False, separators=(",", ":")) + "\n"
    args.output.write_text(payload)
    print({key: len(detail[key]) for key in ("shore", "water", "facility")})
    print(f"{len(payload.encode())} bytes")


if __name__ == "__main__":
    main()

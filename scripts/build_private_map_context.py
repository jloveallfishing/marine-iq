"""Extract public marine planning-map context using only fixed public regions."""
import argparse
import json
from pathlib import Path

from shapely.geometry import shape
from shapely import union_all, make_valid

from build_private_map_detail import NOAA, BAY, collect, encode_path, fetch, parts

FARALLON = (-123.25, 37.62, -122.86, 37.84)
COAST = (-122.15, 36.22, -121.72, 36.64)
GATE = (-122.49, 37.80, -122.46, 37.84)


def layers(service, suffix):
    listing = fetch(service, {"f": "json"})["layers"]
    return next(item["id"] for item in listing if item["name"].lower().endswith(suffix))


def polygons(rows):
    surface = union_all([make_valid(shape(row)) for row in rows], grid_size=0.00001)
    return [[encode_path(part.exterior.coords), *(encode_path(ring.coords) for ring in part.interiors)]
            for part in parts(surface.simplify(.00012, preserve_topology=True), "Polygon")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    destination = parser.parse_args().output
    coastal = NOAA.replace("enc_harbour", "enc_coastal")
    coastal_land = layers(coastal, ".land_area")
    approach = NOAA.replace("enc_harbour", "enc_approach")
    bridge_rows = collect(NOAA, 87, BAY, "shore") + collect(
        approach, layers(approach, ".bridge_line"), GATE, "shore")
    detail = {
        "version": 1,
        "bay": polygons(collect(NOAA, 233, BAY, "water")),
        "farallon": polygons(collect(coastal, coastal_land, FARALLON, "water")),
        "coast": polygons(collect(coastal, coastal_land, COAST, "water")),
        "bridges": [encode_path(line.coords) for row in bridge_rows
                    for line in parts(shape(row), "LineString")],
    }
    destination.write_text(json.dumps(detail, separators=(",", ":")) + "\n")
    print({key: len(value) for key, value in detail.items() if isinstance(value, list)})


if __name__ == "__main__":
    main()

"""Extract public marine planning-map context using only fixed public regions."""
import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from shapely.geometry import shape
from shapely import union_all, make_valid

from build_private_map_detail import NOAA, BAY, collect, encode_path, fetch, parts

FARALLON = (-123.25, 37.62, -122.86, 37.84)
COAST = (-122.15, 36.22, -121.72, 36.64)
OSM_GATE = "https://api.openstreetmap.org/api/0.6/map?bbox=-122.486,37.804,-122.472,37.835"


def layers(service, suffix):
    listing = fetch(service, {"f": "json"})["layers"]
    return next(item["id"] for item in listing if item["name"].lower().endswith(suffix))


def polygons(rows):
    surface = union_all([make_valid(shape(row)) for row in rows], grid_size=0.00001)
    return [[encode_path(part.exterior.coords), *(encode_path(ring.coords) for ring in part.interiors)]
            for part in parts(surface.simplify(.00012, preserve_topology=True), "Polygon")]


def osm_bridge(destination):
    request = Request(OSM_GATE, headers={
        "User-Agent": "MarineCast public map source review (github.com/jloveallfishing/marine-iq)"
    })
    with urlopen(request, timeout=35) as stream:
        root = ElementTree.parse(stream).getroot()
    nodes = {node.attrib["id"]: (float(node.attrib["lon"]), float(node.attrib["lat"]))
             for node in root.findall("node")}
    lines = []
    for way in root.findall("way"):
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in way.findall("tag")}
        if tags.get("name") != "Golden Gate Bridge" or tags.get("bridge") in (None, "no"):
            continue
        coordinates = [nodes[node.attrib["ref"]] for node in way.findall("nd")]
        if len(coordinates) >= 2:
            lines.append({"osmWay": int(way.attrib["id"]), "path": encode_path(coordinates)})
    if not lines:
        raise ValueError("No named Golden Gate Bridge geometry in public OSM extract")
    destination.write_text(json.dumps({"version": 1, "license": "ODbL-1.0",
                                       "bridges": sorted(lines, key=lambda row: row["osmWay"])},
                                      separators=(",", ":")) + "\n")
    print(f"{len(lines)} OpenStreetMap bridge segments")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--osm-bridge", action="store_true")
    args = parser.parse_args()
    destination = args.output
    if args.osm_bridge:
        osm_bridge(destination)
        return
    coastal = NOAA.replace("enc_harbour", "enc_coastal")
    coastal_land = layers(coastal, ".land_area")
    detail = {
        "version": 1,
        "bay": polygons(collect(NOAA, 233, BAY, "water")),
        "farallon": polygons(collect(coastal, coastal_land, FARALLON, "water")),
        "coast": polygons(collect(coastal, coastal_land, COAST, "water")),
        "bridges": [encode_path(line.coords) for row in collect(NOAA, 87, BAY, "shore")
                    for line in parts(shape(row), "LineString")],
    }
    destination.write_text(json.dumps(detail, separators=(",", ":")) + "\n")
    print({key: len(value) for key, value in detail.items() if isinstance(value, list)})


if __name__ == "__main__":
    main()

"""Extract regional public OSM water, transport, facilities and labels from a local PBF."""
import argparse
import hashlib
import json
from pathlib import Path

import osmium

BOUNDS = (-124.85, 36.15, -121.15, 38.60)
WATER = {"river", "stream", "canal", "drain", "ditch", "tidal_channel"}
ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link",
         "trunk_link", "primary_link", "secondary_link"}
LOCAL_ROADS = {"residential", "unclassified", "service", "living_street", "track"}
PLACES = {"city", "town", "village", "hamlet", "suburb", "neighbourhood", "island", "islet", "locality"}
MARINE = {"marina", "slipway", "fishing"}


def intersects(points):
    west, south, east, north = BOUNDS
    if not points:
        return False
    xs, ys = zip(*points)
    return min(xs) <= east and max(xs) >= west and min(ys) <= north and max(ys) >= south


def rounded(lon, lat):
    return [round(lon, 6), round(lat, 6)]


class Extract(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.layers = {name: [] for name in
                       ("osm_water", "osm_waterways", "osm_coast", "osm_roads", "osm_local_roads", "osm_names")}

    def add(self, layer, kind, coords, osm_id, **props):
        if name := props.get("name"):
            props["name"] = name[:160]
        self.layers[layer].append({"type": "Feature",
            "geometry": {"type": kind, "coordinates": coords},
            "properties": {"osm_id": osm_id, **props}})

    def node(self, node):
        t = node.tags
        place, leisure = t.get("place"), t.get("leisure")
        name = t.get("name:en") or t.get("name")
        if not node.location.valid() or not (name and (place in PLACES or leisure in MARINE) or leisure == "slipway"):
            return
        coord = rounded(node.location.lon, node.location.lat)
        if intersects([coord]):
            self.add("osm_names", "Point", coord, f"n{node.id}", name=name or "Boat ramp",
                     category=place or leisure)

    def way(self, way):
        tags = way.tags
        water, highway = tags.get("waterway"), tags.get("highway")
        coastline = tags.get("natural") == "coastline"
        marine = tags.get("leisure") in MARINE and bool(tags.get("name"))
        if not (coastline or water in WATER or highway in ROADS or highway in LOCAL_ROADS or marine):
            return
        coords = []
        for node in way.nodes:
            if not node.location.valid():
                # Dropping just the missing node could join unrelated banks.
                return
            coords.append(rounded(node.location.lon, node.location.lat))
        if len(coords) < 2 or not intersects(coords):
            return
        osm_id = f"w{way.id}"
        name = tags.get("name:en") or tags.get("name")
        if coastline:
            self.add("osm_coast", "LineString", coords, osm_id)
        elif water in WATER:
            self.add("osm_waterways", "LineString", coords, osm_id, category=water)
            if name and water in {"river", "canal", "tidal_channel"}:
                self.add("osm_names", "Point", coords[len(coords)//2], osm_id, name=name, category="waterway")
        elif highway in ROADS or highway in LOCAL_ROADS:
            self.add("osm_roads" if highway in ROADS else "osm_local_roads",
                     "LineString", coords, osm_id, category=highway)
        elif marine:
            self.add("osm_names", "Point", coords[len(coords)//2], osm_id, name=name, category=tags.get("leisure"))

    def area(self, area):
        tags = area.tags
        if tags.get("natural") != "water" and tags.get("waterway") != "riverbank":
            return
        for outer in area.outer_rings():
            ring = [rounded(n.location.lon, n.location.lat) for n in outer]
            if not intersects(ring):
                continue
            rings = [ring, *[[rounded(n.location.lon, n.location.lat) for n in inner]
                             for inner in area.inner_rings(outer)]]
            self.add("osm_water", "Polygon", rings,
                     f"{'w' if area.from_way() else 'r'}{area.orig_id()}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.input.open("rb") as handle:
        sha256 = hashlib.file_digest(handle, "sha256").hexdigest()
    handler = Extract()
    handler.apply_file(str(args.input), locations=True, idx="sparse_mem_array")
    with args.output.open("x") as handle:
        json.dump({"source": args.input.name, "sha256": sha256, "license": "ODbL-1.0",
                   "bounds": BOUNDS, "layers": handler.layers}, handle, separators=(",", ":"))
    print({name: len(features) for name, features in handler.layers.items()}, flush=True)


if __name__ == "__main__":
    main()

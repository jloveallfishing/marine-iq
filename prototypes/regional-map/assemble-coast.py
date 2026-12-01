"""Polygonize the OSM coastline at the regional boundary, then verify land/water anchors."""
import argparse
import json
from math import hypot
from pathlib import Path

from shapely import STRtree, get_parts, union_all
from shapely.geometry import LineString, Point, box, mapping
from shapely.ops import polygonize
from shapely.prepared import prep


def assemble(document):
    region = box(*document["bounds"])
    coastline = [
        LineString(f["geometry"]["coordinates"]).intersection(region)
        for f in document["layers"]["osm_coast"]
    ]
    network = union_all([region.boundary, *coastline], grid_size=0.000001)
    faces = list(polygonize(get_parts(network)))
    if not faces:
        raise ValueError("No closed coastline faces")
    tree = STRtree(faces)
    prepared = [prep(face) for face in faces]
    land_votes = [0] * len(faces)
    water_votes = [0] * len(faces)
    for geometry in coastline:
        for line in get_parts(geometry):
            if line.geom_type != "LineString":
                continue
            # OSM coastline directions put land on the left.
            points = list(line.coords)
            for (x0, y0), (x1, y1) in zip(points, points[1:]):
                dx, dy = x1-x0, y1-y0
                distance = hypot(dx, dy)
                if distance < 0.000004:
                    continue
                magnitude = min(0.000020, distance/8) / distance
                mx, my = (x0+x1)/2, (y0+y1)/2
                for sign, votes in ((1, land_votes), (-1, water_votes)):
                    p = Point(mx-sign*dy*magnitude, my+sign*dx*magnitude)
                    for index in tree.query(p):
                        if prepared[index].contains(p):
                            votes[index] += 1
    land = [face for i, face in enumerate(faces) if land_votes[i] > water_votes[i]]
    if not land:
        raise ValueError("Coastline orientation did not yield land")
    mask = union_all(land)
    for x, y, expected, name in [
        (-122.4194, 37.7749, True, "San Francisco"),
        (-122.347, 37.94, True, "Richmond"),
        (-121.75, 38.25, True, "inland Delta"),
        (-122.38, 37.87, False, "Central Bay"),
        (-123.3, 37.7, False, "Pacific Ocean"),
    ]:
        if mask.covers(Point(x, y)) != expected:
            raise ValueError(f"Coastline fails land/water check at {name}; do not build")
    document["layers"]["osm_land"] = [
        {"type": "Feature", "geometry": mapping(polygon), "properties": {}}
        for polygon in get_parts(mask) if polygon.geom_type == "Polygon"
    ]
    return len(faces), len(document["layers"]["osm_land"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    with args.source.open() as handle:
        document = json.load(handle)
    faces, land = assemble(document)
    with args.destination.open("x") as handle:
        json.dump(document, handle, separators=(",", ":"))
    print(f"{faces} coastline faces; {land} land polygons; five public land/water checks passed")


if __name__ == "__main__":
    main()

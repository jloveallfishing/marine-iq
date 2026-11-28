"""Stage only public files from the checked-out release."""
import argparse
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
FILES = """
index.html release.json manifest.webmanifest icon-192.png icon-512.png
brand.jpg brand-light.jpg sw.js marine-motion.js marine-tiles.js marine-mpa.js
marine-rules.js marine-catch.js marine-data.js fishing-rules.json mpa-boundaries.geojson
""".split()


def build(destination, target):
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise ValueError("Choose an empty output directory.")
    for name in FILES:
        shutil.copyfile(ROOT / name, destination / name)
    for name in ("vendor", "assets"):
        shutil.copytree(ROOT / name, destination / name)
    if target != "development":
        shutil.copyfile(ROOT / "infrastructure/cloudflare/_headers", destination / "_headers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("development", "staging", "beta"))
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.destination, args.target)

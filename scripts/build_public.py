"""Stage only public files from the checked-out release."""
import argparse
import json
import os
from urllib.parse import urlsplit
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
FILES = """
index.html release.json manifest.webmanifest icon-192.png icon-512.png
brand.jpg brand-light.jpg sw.js marine-motion.js marine-public-weather.js marine-tiles.js marine-map-detail.json marine-map-context.json marine-map-osm-bridge.json marine-map-osm-bridge.json.sha256 map-data.html ODbL-1.0.txt marine-mpa.js
beta-auth.html beta-owner.html beta-locked.html beta-client.js beta-ui.js beta-photos.js beta.css beta-config.json
beta-offline.js
marine-workspace.js marine-sync.js marine-rules.js marine-catch.js marine-data.js fishing-rules.json mpa-boundaries.geojson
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
        url = os.environ.get("MARINECAST_SUPABASE_URL", "")
        key = os.environ.get("MARINECAST_SUPABASE_PUBLIC_KEY", "")
        if url or key:
            host = urlsplit(url)
            if (host.scheme != "https" or not host.hostname or host.username or host.path not in ("", "/")
                    or host.query or host.fragment or not key.startswith("sb_publishable_")):
                raise ValueError("Supply an HTTPS Supabase origin and a publishable key.")
            config = {"url": url, "publicKey": key,
                      "recoveryEnabled": os.environ.get("MARINECAST_RECOVERY_ENABLED") == "1",
                      "simplifiedAccessEnabled": os.environ.get("MARINECAST_SIMPLIFIED_ACCESS_ENABLED") == "1",
                      "trustedAccessEnabled": os.environ.get("MARINECAST_TRUSTED_ACCESS_ENABLED") == "1",
                      "invitationsEnabled": os.environ.get("MARINECAST_INVITATIONS_ENABLED") == "1"}
            (destination / "beta-config.json").write_text(json.dumps(config) + "\n")
        shutil.copyfile(ROOT / "infrastructure/cloudflare/_headers", destination / "_headers")
        shutil.copyfile(ROOT / "infrastructure/cloudflare/_worker.js", destination / "_worker.js")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("development", "staging", "beta"))
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.destination, args.target)

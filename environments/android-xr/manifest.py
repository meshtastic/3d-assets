"""Writes cinema-rooms.json, the catalog the Android app reads, for the rooms in a folder.

python3 android-xr/manifest.py <rooms dir> <release download URL> [out.json]

The release download URL is where the release serves its assets, such as
https://github.com/meshtastic/3d-assets/releases/download/xr-rooms-v1. A room is a <room>.glb with
its <room>_ibl.zip; each other file beside it that a role below names joins it. Files are listed by
role, each with its URL, size and SHA-256, which the app checks before it keeps a download.
Every app version reads the same file, so its format only gains fields; a breaking format is a new
file name. A room that needs a newer app goes in ROOM_MIN_SCHEMA with the app's schema version.
"""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

SCHEMA_VERSION = 1
MIN_SCHEMA_VERSION = 1
NAME = "cinema-rooms.json"

# Room id to the oldest app schema that can show it; a room not named here works in every app.
ROOM_MIN_SCHEMA = {}

# Role and the suffix after the room id; geometry and lighting are required.
ROLES = [
    ("geometry", ".glb"),
    ("lighting", "_ibl.zip"),
    ("anchors", "_anchors.json"),
    ("props", "_props.glb"),
    ("earthGround", "_earth_ground.png"),
    ("earthLights", "_earth_lights.png"),
    ("earthClouds", "_earth_clouds.png"),
]
REQUIRED = {"geometry", "lighting"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rooms(folder):
    """Every room with any file here, so manifest() stops on an incomplete one."""
    names = sorted(os.listdir(folder))
    ids = {n[: -len("_ibl.zip")] for n in names if n.endswith("_ibl.zip")}
    ids |= {n[: -len(".glb")] for n in names if n.endswith(".glb") and not n.endswith("_props.glb")}
    return sorted(ids)


def manifest(folder, base):
    base = base.rstrip("/")
    if not base.startswith("https://"):
        sys.exit("the release download URL must be https")
    out = []
    for room in rooms(folder):
        files = {}
        for role, suffix in ROLES:
            path = os.path.join(folder, room + suffix)
            if os.path.isfile(path):
                files[role] = {"url": f"{base}/{room}{suffix}", "size": os.path.getsize(path), "sha256": sha256(path)}
        missing = REQUIRED - files.keys()
        if missing:
            sys.exit(f"{room} has no {', '.join(sorted(missing))}")
        entry = {"id": room, "nameKey": room, "files": files}
        if room in ROOM_MIN_SCHEMA:
            entry["minSchemaVersion"] = ROOM_MIN_SCHEMA[room]
        out.append(entry)
    unknown = ROOM_MIN_SCHEMA.keys() - {r["id"] for r in out}
    if unknown:
        sys.exit(f"ROOM_MIN_SCHEMA names no built room: {', '.join(sorted(unknown))}")
    if not out:
        sys.exit(f"no rooms in {folder}")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "minSchemaVersion": MIN_SCHEMA_VERSION,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rooms": out,
    }


if __name__ == "__main__":
    folder, base = sys.argv[1], sys.argv[2]
    dest = sys.argv[3] if len(sys.argv) > 3 else os.path.join(folder, NAME)
    data = manifest(folder, base)
    with open(dest, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    for room in data["rooms"]:
        print(room["id"], " ".join(sorted(room["files"])))
    print("wrote", dest)

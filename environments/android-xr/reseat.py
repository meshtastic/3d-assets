"""Moves a cinema room so a new seat becomes its origin, and its board anchors with it.

Google's environment guidance keeps geometry 1 m from the user and nothing above 0.9 m within 1.5 m.
Some of the rooms' seats sit closer than that, so the room shifts under a nearby seat that clears it.

    blender -b <room>.blend -P android-xr/reseat.py -- <x> <y> <anchors.json>

x and y are Blender meters from the room's own seat (y forward, toward the screen). The .blend is saved in
place; the anchors (meters from the seat: x right, y up, z back) are rewritten in place.
"""

import json
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
dx, dy, anchors = float(args[0]), float(args[1]), args[2]

for o in bpy.context.scene.objects:
    if o.parent is None:
        o.location -= Vector((dx, dy, 0))
bpy.ops.wm.save_mainfile()

with open(anchors) as f:
    data = json.load(f)
for board in data["boards"].values():
    board["center"][0] = round(board["center"][0] - dx, 4)
    board["center"][2] = round(board["center"][2] + dy, 4)
with open(anchors, "w") as f:
    json.dump(data, f, indent=2)
print("XR reseated", dx, dy, flush=True)

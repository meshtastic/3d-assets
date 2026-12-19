"""Opens a cinema room .blend, reports what a glb export keeps, and exports it as is, unbaked. A check
for a new room, not a build step: build.sh does not run it.

blender -b <room>.blend --python-exit-code 1 -P android-xr/export.py -- <out.glb>
"""
import os
import sys
from collections import Counter

import bpy

out = sys.argv[sys.argv.index("--") + 1]
scene = bpy.context.scene

# Node types glTF can carry from a Principled BSDF; anything else in a material
# is procedural and needs baking to survive.
GLTF_OK = {
    "BSDF_PRINCIPLED", "OUTPUT_MATERIAL", "TEX_IMAGE", "NORMAL_MAP", "MIX_RGB",
    "MIX", "SEPARATE_COLOR", "SEPARATE_RGB", "UVMAP", "TEX_COORD", "MAPPING",
    "EMISSION", "BSDF_TRANSPARENT", "VALUE", "RGB",
}

meshes = [o for o in scene.objects if o.type == "MESH"]
deps = bpy.context.evaluated_depsgraph_get()
verts = tris = 0
for o in meshes:
    m = o.evaluated_get(deps).to_mesh()
    m.calc_loop_triangles()
    verts += len(m.vertices)
    tris += len(m.loop_triangles)
    o.evaluated_get(deps).to_mesh_clear()

types = Counter(o.type for o in scene.objects)
procedural = {}
for mat in bpy.data.materials:
    if not mat.use_nodes or mat.users == 0:
        continue
    extra = sorted({n.type for n in mat.node_tree.nodes} - GLTF_OK)
    if extra:
        procedural[mat.name] = extra
no_uv = [o.name for o in meshes if not o.data.uv_layers]

print("XR objects", dict(types))
print("XR meshes", len(meshes), "verts", verts, "tris", tris)
print("XR materials", sum(1 for m in bpy.data.materials if m.users), "procedural", len(procedural))
for name, extra in sorted(procedural.items()):
    print("XR   proc", name, ",".join(extra))
print("XR meshes without UVs", len(no_uv), no_uv[:15])
print("XR lights", [(o.name, o.data.type, round(o.data.energy, 1)) for o in scene.objects if o.type == "LIGHT"][:20])

bpy.ops.export_scene.gltf(
    filepath=out,
    export_format="GLB",
    export_apply=True,
    export_cameras=False,
    export_lights=False,
    export_yup=True,
)
print("XR glb", out, os.path.getsize(out), "bytes")

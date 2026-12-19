"""Bakes a cinema room into an Android XR environment glb.

blender -b <room>.blend --python-exit-code 1 -P android-xr/bake.py -- <out.glb> [lightmap px] [samples] [dome px] [panorama]

The room's opaque surfaces are joined, given one Smart UV "Lightmap" layout with each island scaled
for an even density per degree from the seat, and baked (Cycles
COMBINED: direct, indirect, emission and textures) into one image. A dome at the seat carries the
world (the HDRI as the room's camera sees it) as the far field. Both images are saved through the
scene's view transform, so unlit materials show what the room's own render shows. The room is then cut
into patches under Google's 10,000-vertex limit and exported with KHR_materials_unlit PNGs.

build.sh then packs it with gltf-transform and the ktx tools, matching Google's codelab environment
(UASTC for the lightmap, since ETC1S blotches its smooth gradients; ETC1S is fine on the dome):
  gltf-transform uastc in.glb a.glb --pattern room --level 2 --rdo --rdo-lambda 4 --zstd 18
  gltf-transform etc1s a.glb b.glb --pattern dome
  gltf-transform draco b.glb out.glb
The IBL zip is Filament cmgen on a 1024x512 seat EXR (seat.py), by the recipe
in developer.android.com/develop/xr/jetpack-xr-sdk/optimize-environment-assets.
"""
import importlib.util
import math
import os
import sys
import time
from types import SimpleNamespace

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

args = sys.argv[sys.argv.index("--") + 1:]
out = args[0]
size = int(args[1]) if len(args) > 1 else 4096
samples = int(args[2]) if len(args) > 2 else 64
dome_px = int(args[3]) if len(args) > 3 else 8192
# A seat-camera equirect panorama (the room's <room>_sky render) for a cutout room's far field, in
# place of the world HDRI; "-" or absent bakes the world.
dome_src = args[4] if len(args) > 4 and args[4] != "-" else None
scene = bpy.context.scene
EYE = Vector((0, 0, 1.15))  # room_base.EYE_HEIGHT: the seat the panorama is rendered from
HIDDEN_SHARE = 0.05  # density, against a face square to the seat, for one the seat cannot see
DOME_RADIUS = 150.0
PATCH_VERTS = 9500


def see_through(mat):
    if mat is None or not mat.use_nodes:
        return False
    for n in mat.node_tree.nodes:
        # BSDF_TRANSPARENT is left out: the tent's canvas mixes it in to cut its
        # vinyl windows, and baking freezes the (static) view through them.
        if n.type in {"BSDF_GLASS", "BSDF_REFRACTION"}:
            return True
        if n.type == "BSDF_PRINCIPLED":
            t = n.inputs.get("Transmission Weight")
            a = n.inputs.get("Alpha")
            if (t and not t.is_linked and t.default_value > 0.01) or (a and (a.is_linked or a.default_value < 0.99)):
                return True
    return False


def select_only(objs):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def use_gpu():
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ([os.environ["CYCLES_DEVICE"]] if os.environ.get("CYCLES_DEVICE") else ["OPTIX", "CUDA"]):
        try:
            prefs.compute_device_type = kind
        except TypeError:
            continue
        prefs.get_devices()
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            scene.cycles.device = "GPU"
            return kind
    scene.cycles.device = "CPU"
    return "CPU"


def bake_target(mat, image, uv_name):
    nodes = mat.node_tree.nodes
    uv = nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_name
    target = nodes.new("ShaderNodeTexImage")
    target.image = image
    mat.node_tree.links.new(uv.outputs["UV"], target.inputs["Vector"])
    nodes.active = target


def save_viewed(image, path):
    # save_render applies the scene's view transform (AgX here) to the float bake.
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    image.save_render(path, scene=scene)
    shown = bpy.data.images.load(path)
    shown.name = os.path.basename(path)
    return shown


def unlit(name, image, uv_name):
    """A Background shader over an image: the glTF exporter writes it as KHR_materials_unlit."""
    mat = bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    outn = nt.nodes.new("ShaderNodeOutputMaterial")
    bg = nt.nodes.new("ShaderNodeBackground")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = image
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_name
    nt.links.new(uv.outputs["UV"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], outn.inputs["Surface"])
    return mat


print("XR device", use_gpu(), flush=True)
scene.render.engine = "CYCLES"
scene.render.bake.margin = 8
base = os.path.splitext(out)[0]

# Anchor planes the render hides (the screen) stay out entirely.
hidden = [o for o in scene.objects if o.type == "MESH" and (o.hide_render or not o.visible_camera)]
print("XR hidden", [o.name for o in hidden])
for o in hidden:
    bpy.data.objects.remove(o, do_unlink=True)

# join() keeps only the active object's UV layer names: give every mesh the same first name, or
# image-textured prints lose their UVs.
for o in [o for o in scene.objects if o.type == "MESH"]:
    if not o.data.uv_layers:
        o.data.uv_layers.new(name="UVMap")
    else:
        o.data.uv_layers[0].name = "UVMap"

meshes = [o for o in scene.objects if o.type == "MESH"]
glass = [o for o in meshes if any(see_through(s.material) for s in o.material_slots)]
# The parts that move (living.py) stay in the scene, so the room bakes their shadows and
# bounce, but out of the room's mesh and lightmap.
spec = importlib.util.spec_from_file_location("living", os.path.join(os.path.dirname(os.path.abspath(__file__)), "living.py"))
living = importlib.util.module_from_spec(spec)
spec.loader.exec_module(living)
alive = living.claim(scene, bpy.data.filepath)
moving = {o for part in alive for o in part.objects}
opaque = [o for o in meshes if o not in glass and o not in moving]
print("XR opaque", len(opaque), "glass", [o.name for o in glass])

select_only(opaque)
bpy.ops.object.convert(target="MESH")
bpy.ops.object.make_single_user(object=True, obdata=True)


def faces_away(obj):
    """An open sheet (a ceiling, a canopy) whose faces mostly point away from the seat.

    A bake shades each face's normal side, so such a sheet would bake its outside, lit by the sky,
    where a camera render shows its inside. Closed solids keep their outward normals.
    """
    import numpy as np

    me = obj.data
    nf, nl = len(me.polygons), len(me.loops)
    if nf == 0:
        return False
    edges = np.empty(nl, np.int32)
    me.loops.foreach_get("edge_index", edges)
    if not (np.bincount(edges, minlength=len(me.edges)) == 1).any():
        return False
    normal, center, area = np.empty(nf * 3), np.empty(nf * 3), np.empty(nf)
    me.polygons.foreach_get("normal", normal)
    me.polygons.foreach_get("center", center)
    me.polygons.foreach_get("area", area)
    mw = np.array(obj.matrix_world)
    center = center.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    normal = normal.reshape(-1, 3) @ np.linalg.inv(mw[:3, :3])
    facing = np.einsum("ij,ij->i", normal, np.array(EYE) - center)
    # Clearly away, not a tie: an open tube faces both ways and keeps its normals.
    return float((np.sign(facing) * area).sum()) < -0.5 * float(area.sum())


flipped = [o for o in opaque if faces_away(o)]
for o in flipped:
    o.data.flip_normals()
print("XR flipped toward the seat", [o.name for o in flipped], flush=True)

# A one-face print (a board, a poster) lies flush on its backing, and the bake picks either surface per
# triangle: lift it 2 mm along its normal, which now faces the seat, so it always wins.
lifted = []
for o in [o for o in opaque if len(o.data.polygons) == 1]:
    o.data.transform(Matrix.Translation(o.data.polygons[0].normal * 0.002 / max(o.scale)))
    lifted.append(o.name)
print("XR lifted prints", lifted, flush=True)

select_only(opaque)
bpy.ops.object.join()
room = bpy.context.view_layer.objects.active
room.name = "Room"
lm = room.data.uv_layers.new(name="Lightmap")
room.data.uv_layers.active = lm
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.003)
bpy.ops.object.mode_set(mode="OBJECT")


def seat_weighted_islands(obj, uv_name):
    """Rescales each UV island for an even density per degree as seen from the seat, then repacks.

    Smart UV gives every square meter the same texels, so the backs of props, undersides and
    distant geometry take as much as the wall in front of the seat. A face seen at distance d and
    angle theta covers solid angle A cos(theta) / d^2, so it needs density cos(theta) / d^2; one the
    seat cannot see keeps a small share for head movement.
    """
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    uvl = bm.loops.layers.uv[uv_name]
    world = obj.matrix_world
    eye_local = world.inverted() @ EYE
    tree = BVHTree.FromBMesh(bm)
    need, area, shown = [], [], []
    for f in bm.faces:
        c = f.calc_center_median()
        to_eye = eye_local - c
        dist = to_eye.length
        visible = False
        if dist > 1e-4 and f.normal.dot(to_eye) > 0:
            hit = tree.ray_cast(eye_local, -to_eye / dist, dist + 1e-3)
            visible = hit[2] == f.index or (hit[3] is not None and hit[3] >= dist - 2e-3)
        cw = world @ c
        dw = max((EYE - cw).length, 0.3)
        cos = max(f.normal.dot(to_eye / dist), 0.25) if dist > 1e-4 else 1.0
        need.append((cos if visible else HIDDEN_SHARE) / dw**2)
        shown.append(visible)
        area.append(max(f.calc_area(), 1e-12))
    # Islands: faces joined across an edge whose UVs match on both sides.
    parent = list(range(len(bm.faces)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for e in bm.edges:
        if len(e.link_loops) != 2:
            continue
        l1, l2 = e.link_loops
        a1, b1 = l1[uvl].uv, l1.link_loop_next[uvl].uv
        if l1.vert == l2.vert:
            a2, b2 = l2[uvl].uv, l2.link_loop_next[uvl].uv
        else:
            a2, b2 = l2.link_loop_next[uvl].uv, l2[uvl].uv
        if (a1 - a2).length < 1e-6 and (b1 - b2).length < 1e-6:
            parent[find(l1.face.index)] = find(l2.face.index)
    islands = {}
    for f in bm.faces:
        islands.setdefault(find(f.index), []).append(f)
    for faces in islands.values():
        uv_area = sum(
            abs(
                (f.loops[i][uvl].uv - f.loops[0][uvl].uv).cross(f.loops[i + 1][uvl].uv - f.loops[0][uvl].uv)
            )
            / 2
            for f in faces
            for i in range(1, len(f.loops) - 1)
        )
        a3 = sum(area[f.index] for f in faces)
        # A part-hidden island is sized by what shows, or its hidden faces thin out the visible ones.
        counted = [f for f in faces if shown[f.index]] or faces
        want = sum(need[f.index] * area[f.index] for f in counted) / sum(area[f.index] for f in counted)
        if uv_area <= 0:
            continue
        scale = math.sqrt(want / (uv_area / a3))
        loops = [l for f in faces for l in f.loops]
        centre = sum((l[uvl].uv for l in loops), Vector((0, 0))) / len(loops)
        for l in loops:
            l[uvl].uv = centre + (l[uvl].uv - centre) * scale
    bm.to_mesh(me)
    bm.free()
    print("XR seat-weighted islands", len(islands), "faces seen", sum(shown), "of", len(need), flush=True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin_method="FRACTION", margin=3 / size, shape_method="AABB")
    bpy.ops.object.mode_set(mode="OBJECT")


seat_weighted_islands(room, "Lightmap")

# --- Room lightmap -------------------------------------------------------------------------------
light = bpy.data.images.new("RoomLight", size, size, float_buffer=True)
for slot in room.material_slots:
    if slot.material:
        bake_target(slot.material, light, "Lightmap")
scene.cycles.samples = samples
start = time.time()
select_only([room])
bpy.ops.object.bake(type="COMBINED", pass_filter={"DIRECT", "INDIRECT", "DIFFUSE", "GLOSSY", "TRANSMISSION", "EMIT"})
print("XR room bake", size, "px", samples, "samples", round(time.time() - start, 1), "s", flush=True)
room_png = save_viewed(light, base + "_room.png")
living.bake(alive, SimpleNamespace(**globals()), base, samples)

# --- Far-field dome ------------------------------------------------------------------------------
# Emission of the world's own environment texture, looked up by direction from the seat, so the
# dome reads exactly as the background reads to the room's camera (rotation and strength included).
bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64, radius=DOME_RADIUS, location=EYE)
dome = bpy.context.view_layer.objects.active
dome.name = "Dome"
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.flip_normals()
bpy.ops.object.mode_set(mode="OBJECT")
# Smooth, or glTF writes a vertex per face corner: 32k on this sphere, over the 10k limit.
dome.data.shade_smooth()
dome.data.uv_layers[0].name = "Lightmap"


def bake_world_dome():
    world_nodes = scene.world.node_tree.nodes
    env = next(n for n in world_nodes if n.type == "TEX_ENVIRONMENT")
    wmap = next((n for n in world_nodes if n.type == "MAPPING"), None)
    bgw = next(n for n in world_nodes if n.type == "BACKGROUND")
    sky = bpy.data.materials.new("DomeBake")
    nt = sky.node_tree
    nt.nodes.clear()
    o_n = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = bgw.inputs["Strength"].default_value
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    if wmap:
        for i in ("Location", "Rotation", "Scale"):
            mp.inputs[i].default_value = wmap.inputs[i].default_value
    en = nt.nodes.new("ShaderNodeTexEnvironment")
    en.image = env.image
    en.interpolation = "Cubic"
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], en.inputs["Vector"])
    nt.links.new(en.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], o_n.inputs["Surface"])
    dome.data.materials.append(sky)
    dome_img = bpy.data.images.new("DomeLight", dome_px, dome_px // 2, float_buffer=True)
    bake_target(sky, dome_img, "Lightmap")
    scene.cycles.samples = 4
    start = time.time()
    select_only([dome])
    bpy.ops.object.bake(type="EMIT")
    print("XR dome bake", dome_px, "px", round(time.time() - start, 1), "s", flush=True)
    return save_viewed(dome_img, base + "_dome.png")


def panorama_dome(path):
    """The panorama, already through the scene's view transform, laid onto the dome's UV-sphere layout:
    mirrored and turned a quarter, as measured against the tent's world (calibrate on the tent)."""
    import numpy as np

    src = bpy.data.images.load(path)
    w, h = src.size
    px = np.empty(w * h * 4, dtype=np.float32)
    src.pixels.foreach_get(px)
    a = np.roll(px.reshape(h, w, 4), -w // 4, axis=1)[:, ::-1].copy()
    img = bpy.data.images.new("DomeLight", w, h)
    img.pixels.foreach_set(a.ravel())
    img.filepath_raw = base + "_dome.png"
    img.file_format = "PNG"
    img.save()
    shown = bpy.data.images.load(base + "_dome.png")
    shown.name = os.path.basename(base + "_dome.png")
    print("XR dome from panorama", path, w, "x", h, flush=True)
    return shown


dome_png = panorama_dome(dome_src) if dome_src else bake_world_dome()

# --- Unlit materials, patches, export -----------------------------------------------------------
for obj, img, name in ((room, room_png, "RoomBaked"), (dome, dome_png, "DomeBaked")):
    obj.data.materials.clear()
    obj.data.materials.append(unlit(name, img, "Lightmap"))
    for layer in list(obj.data.uv_layers):
        if layer.name != "Lightmap":
            obj.data.uv_layers.remove(layer)

def split_patches(src, prefix, uv_name=None, smooth=None):
    """Cuts src into meshes of at most PATCH_VERTS glTF vertices by a k-d split on face centers.

    A cut costs nothing: both sides keep the same UVs and material. Splitting by loose part instead
    makes one Blender object per part, which stalls on scenes with 100k+ parts. glTF writes a vertex
    per position, UV and normal, so that is what the limit counts; `smooth` overrides the faces'
    shading (the unlit room needs no flat normals), None keeps it.
    """
    import numpy as np

    me = src.data
    nv, nf, nl = len(me.vertices), len(me.polygons), len(me.loops)
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    start = np.empty(nf, np.int32)
    me.polygons.foreach_get("loop_start", start)
    total = np.empty(nf, np.int32)
    me.polygons.foreach_get("loop_total", total)
    mat_index = np.empty(nf, np.int32)
    me.polygons.foreach_get("material_index", mat_index)
    flat = np.empty(nf, bool)
    me.polygons.foreach_get("use_smooth", flat)
    flat = ~flat if smooth is None else np.full(nf, not smooth)
    lv = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    owner = np.repeat(np.arange(nf), total)
    cols = [lv, np.where(flat[owner], owner, -1)]
    uv = None
    if uv_name:
        uv = np.empty(nl * 2, np.float32)
        me.uv_layers[uv_name].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)
        cols += list(np.round(uv * 1e6).astype(np.int64).T)
    key = np.stack([np.asarray(c, np.int64) for c in cols], 1)
    centers = np.stack([np.bincount(owner, co[lv, a], nf) for a in range(3)], 1) / total[:, None]

    def loops_of(faces):
        lens = total[faces]
        return np.repeat(start[faces] - np.cumsum(lens) + lens, lens) + np.arange(lens.sum())

    chunks, stack = [], [np.arange(nf)]
    while stack:
        faces = stack.pop()
        if len(faces) == 1 or len(np.unique(key[loops_of(faces)], axis=0)) <= PATCH_VERTS:
            chunks.append(faces)
            continue
        c = centers[faces]
        order = np.argsort(c[:, int(np.argmax(c.max(0) - c.min(0)))], kind="stable")
        half = len(faces) // 2
        stack += [faces[order[:half]], faces[order[half:]]]

    out = []
    for i, faces in enumerate(chunks):
        loops = loops_of(faces)
        verts, local = np.unique(lv[loops], return_inverse=True)
        lens = total[faces]
        m = bpy.data.meshes.new(f"{prefix}.{i:02d}")
        m.vertices.add(len(verts))
        m.vertices.foreach_set("co", co[verts].ravel())
        m.loops.add(len(loops))
        m.loops.foreach_set("vertex_index", local.astype(np.int32))
        m.polygons.add(len(faces))
        m.polygons.foreach_set("loop_start", (np.cumsum(lens) - lens).astype(np.int32))
        m.update(calc_edges=True)
        m.polygons.foreach_set("use_smooth", ~flat[faces])
        m.polygons.foreach_set("material_index", mat_index[faces])
        if uv is not None:
            m.uv_layers.new(name=uv_name).data.foreach_set("uv", uv[loops].ravel())
        for mat in me.materials:
            m.materials.append(mat)
        o = bpy.data.objects.new(m.name, m)
        scene.collection.objects.link(o)
        o.matrix_world = src.matrix_world
        out.append(o)
    bpy.data.objects.remove(src)
    return out


def gltf_verts(obj):
    """What glTF will write for obj: one vertex per position, UV and normal."""
    import numpy as np

    me = obj.data
    nf, nl = len(me.polygons), len(me.loops)
    total = np.empty(nf, np.int32)
    me.polygons.foreach_get("loop_total", total)
    smooth = np.empty(nf, bool)
    me.polygons.foreach_get("use_smooth", smooth)
    owner = np.repeat(np.arange(nf), total)
    lv = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    cols = [lv, np.where(smooth[owner], -1, owner)]
    for layer in me.uv_layers[:1]:
        uv = np.empty(nl * 2, np.float32)
        layer.data.foreach_get("uv", uv)
        cols += list(np.round(uv.reshape(-1, 2) * 1e6).astype(np.int64).T)
    return len(np.unique(np.stack([np.asarray(c, np.int64) for c in cols], 1), axis=0))


patches = split_patches(room, "Room", "Lightmap", smooth=True)
biggest = max(gltf_verts(p) for p in patches)
print("XR patches", len(patches), "largest", biggest, "verts; dome", len(dome.data.vertices), flush=True)
# Glass stays live: thin PBR panes, alpha-blended, so the environment's IBL puts real reflections
# on them and the dome shows through. Baking them would freeze one view through the glass.
panes = []
if glass:
    clear = bpy.data.materials.new("Glass")
    bsdf = clear.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.92, 0.95, 0.97, 1)
    bsdf.inputs["Roughness"].default_value = 0.04
    bsdf.inputs["Alpha"].default_value = 0.08
    clear.surface_render_method = "BLENDED"
    select_only(glass)
    bpy.ops.object.convert(target="MESH")
    bpy.ops.object.make_single_user(object=True, obdata=True)
    for o in glass:
        o.data.materials.clear()
        o.data.materials.append(clear)
        for layer in list(o.data.uv_layers):
            o.data.uv_layers.remove(layer)
    panes = []
    for o in glass:
        panes += split_patches(o, o.name) if gltf_verts(o) > PATCH_VERTS else [o]
    print("XR glass panes", len(panes), "largest", max(gltf_verts(o) for o in panes), flush=True)

for o in [o for o in scene.objects if o.type != "MESH"]:
    o.hide_set(True)
select_only(patches + [dome] + panes + living.assemble(alive, SimpleNamespace(**globals()), base))
bpy.ops.export_scene.gltf(
    filepath=out,
    export_format="GLB",
    use_selection=True,
    export_apply=True,
    export_cameras=False,
    export_lights=False,
    export_yup=True,
    export_image_format="AUTO",
)
living.animate(alive, out)
print("XR glb", out, os.path.getsize(out), "bytes", flush=True)

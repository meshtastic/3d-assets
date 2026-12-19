"""Living rooms: the parts of a cinema room that move, kept out of the room's lightmap and animated
in its glb.

bake.py loads this and calls claim() before the room is joined, bake() after the room's
lightmap, assemble() before the export and animate() on the exported glb. LIVING is the table: per
room (the .blend's name up to a "-"), the nodes that move. A node either takes scene objects out of
the room ("objects", by name stem; the opaque ones get their own small lightmap, glass stays glass)
or stands a flipbook of flame cards over some ("over"). Everything is one core glTF animation,
"living", of node rotation and STEP node scale: SceneCore lists no KHR_animation_pointer.
"""
import json
import math
import os
import struct
from types import SimpleNamespace

import bpy
from mathutils import Matrix, Vector

LIVING = {
    "lighthouse": [
        # The ribs and prisms turn. The bands, crown, table and lamp are surfaces of revolution on
        # the same axis, so they stay in the room's lightmap, where their light rightly holds still.
        {"node": "Lens", "objects": ("LensRib", "BeltPrism", "CatadioptricPrism"), "turn_s": 30.0, "px": 1024},
    ],
    "castle_tower": [
        {"node": "Flames", "over": "Coal", "flipbook": {"frames": 32, "fps": 12, "cell": 256, "cards": 3, "width": 0.75, "height": 0.6}},
    ],
}
TURN_STEPS = 24
ATLAS_COLUMNS = 8


def stem(obj):
    return obj.name.split(".")[0]


def claim(scene, blend):
    """The room's living parts, each with the scene objects it takes and where it stands."""
    bpy.context.view_layer.update()
    room = os.path.basename(blend).split(".")[0].split("-")[0]
    parts = []
    for spec in LIVING.get(room, []):
        objects = [o for o in scene.objects if o.type == "MESH" and stem(o) in spec.get("objects", ())]
        ref = objects or [o for o in scene.objects if stem(o) == spec["over"]]
        if not ref:
            raise SystemExit(f"living: {room} has nothing for {spec['node']}")
        corners = [o.matrix_world @ Vector(c) for o in ref for c in o.bound_box]
        lo, hi = (Vector(f(c[i] for c in corners) for i in range(3)) for f in (min, max))
        # A turning part pivots on its foot; flames stand just inside the top of what they burn on.
        z = lo.z if objects else hi.z - 0.07
        parts.append(SimpleNamespace(spec=spec, objects=objects, pivot=Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, z))))
    print("XR living", room, [(p.spec["node"], len(p.objects), tuple(round(v, 3) for v in p.pivot)) for p in parts], flush=True)
    return parts


def bake(parts, kit, base, samples):
    """Bakes each part's opaque objects, in place among the room, into the part's own image."""
    scene = bpy.context.scene
    for p in parts:
        solid = [o for o in p.objects if o not in kit.glass]
        p.panes = [o.name for o in p.objects if o in kit.glass]
        p.mesh = None
        if not solid:
            continue
        kit.select_only(solid)
        bpy.ops.object.convert(target="MESH")
        bpy.ops.object.make_single_user(object=True, obdata=True)
        if len(solid) > 1:
            bpy.ops.object.join()
        mesh = bpy.context.view_layer.objects.active
        mesh.name = p.spec["node"] + "Baked"
        mesh.data.uv_layers.active = mesh.data.uv_layers.new(name="Lightmap")
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.01)
        bpy.ops.object.mode_set(mode="OBJECT")
        px = p.spec.get("px", 1024)
        image = bpy.data.images.new(p.spec["node"] + "Light", px, px, float_buffer=True)
        for slot in mesh.material_slots:
            kit.bake_target(slot.material, image, "Lightmap")
        scene.cycles.samples = samples
        kit.select_only([mesh])
        bpy.ops.object.bake(type="COMBINED", pass_filter={"DIRECT", "INDIRECT", "DIFFUSE", "GLOSSY", "TRANSMISSION", "EMIT"})
        p.image = kit.save_viewed(image, f"{base}_room_{p.spec['node'].lower()}.png")
        p.mesh = mesh
        print("XR living bake", mesh.name, px, "px", flush=True)


def flame_atlas(book, path):
    """A looping flame as a grid of frames, drawn in display color with alpha: noise scrolling up
    through a tapering body by whole tiles a loop, so the last frame meets the first."""
    import numpy as np

    n, cell = book["frames"], book["cell"]
    rows = -(-n // ATLAS_COLUMNS)
    rng = np.random.default_rng(5)
    coarse, fine = rng.random((8, 8)), rng.random((16, 16))

    def noise(grid, x, y):
        size = grid.shape[0]
        xi, yi = np.floor(x).astype(int), np.floor(y).astype(int)
        fx, fy = x - xi, y - yi
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        low = grid[yi % size, xi % size] * (1 - fx) + grid[yi % size, (xi + 1) % size] * fx
        high = grid[(yi + 1) % size, xi % size] * (1 - fx) + grid[(yi + 1) % size, (xi + 1) % size] * fx
        return low * (1 - fy) + high * fy

    v, u = np.mgrid[0:cell, 0:cell] / (cell - 1.0)
    u = u * 2 - 1
    ramp_at = (0.0, 0.3, 0.65, 1.0)
    ramp = ((0.8, 0.12, 0.0), (1.0, 0.4, 0.03), (1.0, 0.76, 0.22), (1.0, 0.95, 0.7))
    atlas = np.zeros((rows * cell, ATLAS_COLUMNS * cell, 4), np.float32)
    for k in range(n):
        t = k / n
        x = u + (noise(coarse, u * 1.5 + 2, v * 2 - 8 * t) - 0.5) * 0.8 * v
        licks = 0.6 * noise(coarse, x * 4 + 7, v * 2.5 - 8 * t) + 0.4 * noise(fine, x * 8, v * 5 - 16 * t)
        body = np.clip(1 - (x / (0.8 * (1 - v) ** 0.6 + 0.02)) ** 2, 0, 1)
        heat = np.clip(body * (2.6 * licks - 0.25) - 0.9 * v**1.3, 0, 1)
        heat *= np.clip((1 - np.abs(u)) * 8, 0, 1) * np.clip((1 - v) * 8, 0, 1) * np.clip(v * 5, 0, 1)
        r, c = divmod(k, ATLAS_COLUMNS)
        tile = atlas[r * cell:(r + 1) * cell, c * cell:(c + 1) * cell]
        for i in range(3):
            tile[..., i] = np.interp(heat, ramp_at, [stop[i] for stop in ramp])
        tile[..., 3] = np.clip(heat / 0.35, 0, 1) ** 1.5 * 0.92
    image = bpy.data.images.new("FlameAtlas", atlas.shape[1], atlas.shape[0], alpha=True)
    image.pixels.foreach_set(atlas.ravel())
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()
    shown = bpy.data.images.load(path)
    shown.name = os.path.basename(path)
    return shown


def flame_cards(part, base):
    """One mesh of crossed cards per flipbook frame, each card on a different frame's cell."""
    book = part.spec["flipbook"]
    n, cards = book["frames"], book["cards"]
    rows = -(-n // ATLAS_COLUMNS)
    name = part.spec["node"]
    # A color wired straight into a mix with Transparent is what the glTF exporter writes as unlit
    # with alpha; it reads a Background node as opaque.
    mat = bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    outn = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = flame_atlas(book, f"{base}_room_{name.lower()}.png")
    nt.links.new(tex.outputs["Alpha"], mix.inputs[0])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(tex.outputs["Color"], mix.inputs[2])
    nt.links.new(mix.outputs[0], outn.inputs["Surface"])
    mat.surface_render_method = "BLENDED"
    mat.use_backface_culling = False
    inset = 0.5 / book["cell"]
    out = []
    for k in range(n):
        verts, faces, uvs = [], [], []
        for j in range(cards):
            a = math.pi * j / cards
            half = Vector((math.cos(a), math.sin(a), 0)) * book["width"] / 2
            faces.append(tuple(range(len(verts), len(verts) + 4)))
            verts += [-half, half, half + Vector((0, 0, book["height"])), -half + Vector((0, 0, book["height"]))]
            r, c = divmod((k + j * n // cards) % n, ATLAS_COLUMNS)
            u0, u1 = (c + inset) / ATLAS_COLUMNS, (c + 1 - inset) / ATLAS_COLUMNS
            v0, v1 = (r + inset) / rows, (r + 1 - inset) / rows
            uvs += [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        mesh = bpy.data.meshes.new(f"{name}.{k:02d}")
        mesh.from_pydata(verts, [], faces)
        mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", [x for uv in uvs for x in uv])
        mesh.materials.append(mat)
        obj = bpy.data.objects.new(mesh.name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.location = part.pivot
        out.append(obj)
    return out


def assemble(parts, kit, base):
    """Puts each part under an empty at its pivot; returns everything to export beside the room."""
    scene = bpy.context.scene
    out = []
    for p in parts:
        node = bpy.data.objects.new(p.spec["node"], None)
        scene.collection.objects.link(node)
        node.location = p.pivot
        children = [scene.objects[name] for name in p.panes]
        if p.mesh:
            p.mesh.data.materials.clear()
            p.mesh.data.materials.append(kit.unlit(p.mesh.name, p.image, "Lightmap"))
            for layer in [layer for layer in p.mesh.data.uv_layers if layer.name != "Lightmap"]:
                p.mesh.data.uv_layers.remove(layer)
            children.append(p.mesh)
        p.frames = []
        if "flipbook" in p.spec:
            p.frames = [o.name for o in flame_cards(p, base)]
            children += [scene.objects[name] for name in p.frames]
        for child in children:
            if kit.gltf_verts(child) > kit.PATCH_VERTS:
                raise SystemExit(f"living: {child.name} is over the patch limit")
            child.parent = node
            child.matrix_parent_inverse = Matrix.Translation(-p.pivot)
        out += [node] + children
        print("XR living node", node.name, "children", len(children), "largest", max(kit.gltf_verts(c) for c in children), "verts", flush=True)
    return out


def period(spec):
    return spec["turn_s"] if "turn_s" in spec else spec["flipbook"]["frames"] / spec["flipbook"]["fps"]


def animate(parts, path):
    """Appends the "living" animation to the glb: every part's channels, each repeated to fill the
    longest period, so one looping animation plays them all."""
    if not parts:
        return
    with open(path, "rb") as f:
        data = f.read()
    json_len = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20:20 + json_len])
    bin_len = struct.unpack_from("<I", data, 20 + json_len)[0]
    blob = bytearray(data[28 + json_len:28 + json_len + bin_len])
    node_index = {n.get("name"): i for i, n in enumerate(gltf["nodes"])}
    samplers, channels = [], []

    def accessor(values, kind, width):
        blob.extend(b"\0" * (-len(blob) % 4))
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": 4 * len(values)})
        blob.extend(struct.pack(f"<{len(values)}f", *values))
        acc = {"bufferView": len(gltf["bufferViews"]) - 1, "componentType": 5126, "count": len(values) // width, "type": kind}
        if kind == "SCALAR":
            acc["min"], acc["max"] = [min(values)], [max(values)]
        gltf["accessors"].append(acc)
        return len(gltf["accessors"]) - 1

    def channel(node, target, times, values, kind, width, interpolation):
        samplers.append({"input": times, "output": accessor(values, kind, width), "interpolation": interpolation})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node_index[node], "path": target}})

    duration = max(period(p.spec) for p in parts)
    for p in parts:
        repeats = max(1, round(duration / period(p.spec)))
        if "turn_s" in p.spec:
            keys = repeats * TURN_STEPS
            times = accessor([duration * i / keys for i in range(keys + 1)], "SCALAR", 1)
            turn = []
            for i in range(keys + 1):
                half = math.pi * i / TURN_STEPS
                turn += [0.0, math.sin(half), 0.0, math.cos(half)]
            channel(p.spec["node"], "rotation", times, turn, "VEC4", 4, "LINEAR")
        else:
            n = len(p.frames)
            times = accessor([duration * i / (repeats * n) for i in range(repeats * n + 1)], "SCALAR", 1)
            for k, name in enumerate(p.frames):
                shown = [float(i % n == k) for i in range(repeats * n + 1) for _ in range(3)]
                channel(name, "scale", times, shown, "VEC3", 3, "STEP")
    gltf.setdefault("animations", []).append({"name": "living", "samplers": samplers, "channels": channels})
    gltf["buffers"][0]["byteLength"] = len(blob)
    text = json.dumps(gltf, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)))
        f.write(struct.pack("<I4s", len(text), b"JSON") + text)
        f.write(struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    print("XR living animation", round(duration, 3), "s", len(channels), "channels", flush=True)

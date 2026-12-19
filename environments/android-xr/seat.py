"""An equirect render from the cinema seat, of a .blend as is or of a glb.

blender -b [<room>.blend] -P android-xr/seat.py -- <out.png> <width> <samples> [<glb> [<seconds>]]

With a glb, the scene is emptied and the glb imported, lit by nothing (its
materials are emissive), so the image shows exactly what the baked asset holds; <seconds> is the
time in its animation to show.
"""
import math
import os
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
out, width, samples = args[0], int(args[1]), int(args[2])
glb = args[3] if len(args) > 3 else None
scene = bpy.context.scene

if glb:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=glb)
    world = bpy.data.worlds.new("Black")
    world.color = (0, 0, 0)
    scene.world = world
    cam_data = bpy.data.cameras.new("Seat")
    cam_data.type = "PANO"
    cam_data.panorama_type = "EQUIRECTANGULAR"
    cam_data.clip_end = 1000.0  # past the far-field dome
    cam = bpy.data.objects.new("Seat", cam_data)
    cam.location = (0, 0, 1.15)
    cam.rotation_euler = (math.pi / 2, 0, 0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.view_settings.view_transform = "Standard"
    if len(args) > 4:
        at = float(args[4]) * scene.render.fps
        scene.frame_set(int(at), subframe=at % 1)

scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
kind = os.environ.get("CYCLES_DEVICE", "OPTIX")
try:
    prefs.compute_device_type = kind
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == kind
    scene.cycles.device = "GPU"
except TypeError:
    scene.cycles.device = "CPU"
scene.cycles.samples = samples
scene.render.resolution_x = width
scene.render.resolution_y = width // 2
scene.render.resolution_percentage = 100
if out.endswith(".exr"):
    # Linear half-float HDR for cmgen's IBL; no view transform baked in. A cutout room's sky
    # still lights its objects, so it shows here.
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "16"
    scene.view_settings.view_transform = "Standard"
else:
    scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print("XR seat render", out, os.path.getsize(out))

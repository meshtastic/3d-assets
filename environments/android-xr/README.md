# Android XR environments

The cinema rooms as environments for Android XR: real 3D rooms the viewer sits in, built from the same scene scripts as the 360° images. The rooms are published as release assets of this repo, and the apps download them when a room is picked.

Run `build.sh` to build every room into `../out/android-xr/rooms`, or name the rooms to build:

```sh
environments/android-xr/build.sh sar_tent
```

The rooms are `sar_tent`, `ham_shack`, `fire_lookout`, `castle_tower-gray`, `castle_tower-pink`, `lighthouse`, `city_rooftop`, `sky_deck` and `space_cupola`.

## What it makes

For each room, in `out/android-xr/rooms`:

- `<room>.glb`: the room as the seat sees it. Everything opaque is one mesh with one baked image, 8192 pixels square, holding the room's light, shadows and textures, so the headset draws it unlit. A dome 150 m out carries the far view: the HDRI, or for a room with glass round it, the panorama its view script renders. Glass stays glass, thin clear panes the environment's light reflects in, except in the fire lookout and the lighthouse: the app hangs node markers outside their windows, and Android XR hides a panel behind glass. The textures are KTX2 (UASTC for the room, ETC1S for the dome) and the meshes are Draco.
- `<room>_ibl.zip`: the light the room casts on what the app draws in it, made by Filament's `cmgen` from a render at the seat.
- `<room>_anchors.json`: where the screen and each board the app draws on sit, in meters from the seat, as the scene script writes it, and `clearance`, whether anything stands within Google's seat limits.
- `<room>_props.glb`: the room's small moving props (flames, string lights, the lens), each a looping glTF animation in the room's frame, which the app plays beside the room.
- `space_cupola_earth_ground.png`, `_lights.png` and `_clouds.png`: the globe the app turns outside the cupola, from `../earth_textures.py`. The cupola's dome carries only stars (`stars.py`).
- `<room>_seat.png`: a 360° render of the finished glb from the seat, lit by nothing, to check the bake by eye. It is not shipped.

`out/android-xr/work/<room>` keeps each step's files and logs, and `out/android-xr/views` the panoramas, which render once and are reused.

## How it works

1. `../build.sh --cache` downloads the HDRIs, NASA images, artwork and device models and draws the textures, into `../cache`.
2. The room's scene script builds the room and saves it as a `.blend`.
3. `reseat.py` moves the seat forward, 0.45 m in the lighthouse and 0.8 m in the fire lookout, and the anchors with it, so the lens and the fire finder clear the seat. The screen stays on its wall and shrinks about the eye, so it fills the same angle it did from the old seat.
4. `export.py --check-only` writes the clearance into the anchors, and `props.py` builds the props glb.
5. `bake.py` joins the room, lays out its lightmap with more texels where the seat sees more, bakes it in Cycles, adds the dome and the glass, cuts the room into patches and exports the glb. `living.py` holds the parts that move.
6. `gltf-transform` packs the textures and meshes.
7. `seat.py` renders the light at the seat for `cmgen`, and then the check render.

Without `--check-only`, `export.py` reports what a room's `.blend` holds (meshes, vertices, materials glTF can't carry, lights) and exports it unbaked, as a first look at a new room.

`placement-check.sh` renders where the app puts its panel in each built room, from the seat and from behind, as contact sheets to check by eye. `glb_png.py` turns a packed room's KTX2 textures back into PNG so Blender can open it.

## Publishing

The rooms are release assets of this repo, under tags `xr-rooms-v<n>`, and the app reads `cinema-rooms.json` from the `xr-rooms` release, which always lists the newest one. The bake needs a GPU for hours, so the rooms are built locally and staged:

```sh
environments/android-xr/build.sh
environments/android-xr/stage.sh xr-rooms-v1
git tag xr-rooms-v1 && git push origin xr-rooms-v1
```

`stage.sh` uploads every room to a draft release. Pushing the tag runs `.github/workflows/xr-rooms.yml`, which downloads the staged files, writes `cinema-rooms.json` with `manifest.py`, publishes the release and copies `cinema-rooms.json` to the `xr-rooms` release. Apps already installed then offer the changed rooms as updates. Run the workflow by hand with a published tag to finish a publish that stopped partway, or to take the app back to an older build.

- A numbered release is never changed or deleted once published, since an app offline or behind may still hold its list. A new build gets a new tag.
- Each release carries every room. Rebuild only the rooms that changed and keep the other files as they are, because the app offers any file whose SHA-256 differs as an update.
- Every app version reads the same `cinema-rooms.json`, so its format only gains fields. A breaking format is a new file name.
- A new room that needs newer app code goes in `ROOM_MIN_SCHEMA` in `manifest.py`. A rebuilt room that older apps can't show gets a new id, so they keep the one they have.

`cinema-rooms.json` lists each room with its files by role (`geometry`, `lighting`, `anchors`, `props`, `earthGround`, `earthLights`, `earthClouds`), each with its URL, size and SHA-256, which the app checks before it keeps a download. `schemaVersion` is the format it is written in, and `minSchemaVersion` the oldest app format that can read it.

## Google's limits

The build keeps to what Google asks of an environment:

- No mesh has more than 10,000 vertices. `bake.py` cuts the room into patches of at most 9,500.
- A room is well under 80 MB: 12 to 23 MB.
- Nothing stands within 1 m of the seat. Two rooms' seats are moved for it, as above.

## Moving parts

The lighthouse's lens turns and the castle's brazier burns. Each is a glTF animation named `living` in the room's glb: the lens a node that turns once in 30 seconds, the flames a flipbook of 32 frames at 12 a second. They are kept out of the room's baked image, so they don't smear it.

SceneCore's public API can't play an animation in an environment's glb, so the app plays `<room>_props.glb` instead, a model of its own at the room's origin. At rest the environment shows one frame of the flames.

## What it needs

- Blender 5.2 or later, the official build from blender.org, since the bake wants the GPU (nixpkgs' Blender, for one, is built without CUDA). `BLENDER` names it; otherwise `blender` on `PATH`, or the one in /Applications.
- `cmgen` from a [Filament](https://github.com/google/filament/releases) release, on `PATH` or in the folder `FILAMENT_BIN` names.
- `ktx` from [KTX-Software](https://github.com/KhronosGroup/KTX-Software) on `PATH`. Without it, and with nix installed, the build runs it from nixpkgs.
- node, for `npx`, which fetches `@gltf-transform/cli` at the version pinned in `build.sh`.
- ImageMagick (`magick`) and `zip`.
- What `../build.sh --cache` needs: `curl`, uv and, off macOS, `FONT_DIR`. See [Building on Linux](../README.md#building-on-linux).

`CYCLES_DEVICE` picks the GPU: `METAL` on macOS and `OPTIX` elsewhere unless set, and `CUDA` for an NVIDIA card without OptiX. `XR_LIGHTMAP` and `XR_SAMPLES` change the room image's width and the bake's samples, for a quick look.

On an M4 MacBook a room takes 9 to 21 minutes, its view panorama included. On a GTX 1080 it takes about half an hour to an hour, most of it the bake. Two machines can share the rooms: each room's files stand alone, so copy them into one `rooms` folder before `stage.sh`.

## License

The rooms are baked from the same scenes as the 360° images and show the same artwork, device models, HDRIs and NASA images. See [LICENSE-environments.md](../LICENSE-environments.md).

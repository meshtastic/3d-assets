# Android XR environments

The cinema rooms as environments for Android XR: real 3D rooms the viewer sits in, built from the same scene scripts as the 360° images. The rooms are published as release assets of this repo, and the apps download them when a room is picked.

Run `build.sh` to build every room into `../out/android-xr/rooms`, or name the rooms to build:

```sh
environments/android-xr/build.sh sar_tent
```

The rooms are `sar_tent`, `ham_shack`, `fire_lookout`, `castle_tower-gray`, `castle_tower-pink`, `lighthouse`, `city_rooftop`, `sky_deck` and `space_cupola`.

## What it makes

For each room, in `out/android-xr/rooms`:

- `<room>.glb`: the room as the seat sees it. Everything opaque is one mesh with one baked image, 8192 pixels square, holding the room's light, shadows and textures, so the headset draws it unlit. A dome 150 m out carries the far view: the HDRI, or for a room with glass round it, the panorama its view script renders. Glass stays glass, thin clear panes the environment's light reflects in. The textures are KTX2 (UASTC for the room, ETC1S for the dome) and the meshes are Draco.
- `<room>_ibl.zip`: the light the room casts on what the app draws in it, made by Filament's `cmgen` from a render at the seat.
- `<room>_anchors.json`: where the screen and each board the app draws on sit, in meters from the seat, as the scene script writes it.
- `<room>_seat.png`: a 360° render of the finished glb from the seat, lit by nothing, to check the bake by eye. It is not shipped.

`out/android-xr/work/<room>` keeps each step's files and logs, and `out/android-xr/views` the panoramas, which render once and are reused.

## How it works

1. `../build.sh --cache` downloads the HDRIs, NASA images, artwork and device models and draws the textures, into `../cache`.
2. The room's scene script builds the room and saves it as a `.blend`.
3. `reseat.py` moves the seat forward, 0.45 m in the lighthouse and 0.8 m in the fire lookout, and the anchors with it, so the lens and the fire finder clear the seat.
4. `bake.py` joins the room, lays out its lightmap with more texels where the seat sees more, bakes it in Cycles, adds the dome and the glass, cuts the room into patches and exports the glb. `living.py` holds the parts that move.
5. `gltf-transform` packs the textures and meshes.
6. `seat.py` renders the light at the seat for `cmgen`, and then the check render.

`export.py` is not a build step. It reports what a room's `.blend` holds (meshes, vertices, materials glTF can't carry, lights) and exports it unbaked, as a first look at a new room.

## Google's limits

The build keeps to what Google asks of an environment:

- No mesh has more than 10,000 vertices. `bake.py` cuts the room into patches of at most 9,500.
- A room is well under 80 MB: 12 to 23 MB.
- Nothing stands within 1 m of the seat. Two rooms' seats are moved for it, as above.

## Moving parts

The lighthouse's lens turns and the castle's brazier burns. Each is a glTF animation named `living` in the room's glb: the lens a node that turns once in 30 seconds, the flames a flipbook of 32 frames at 12 a second. They are kept out of the room's baked image, so they don't smear it.

The app can't start them yet: SceneCore's public API has no way to play an animation in an environment's glb.

## What it needs

- Blender 5.2 or later, the official build from blender.org, since the bake wants the GPU (nixpkgs' Blender, for one, is built without CUDA). `BLENDER` names it; otherwise `blender` on `PATH`, or the one in /Applications.
- `cmgen` from a [Filament](https://github.com/google/filament/releases) release, on `PATH` or in the folder `FILAMENT_BIN` names.
- `ktx` from [KTX-Software](https://github.com/KhronosGroup/KTX-Software) on `PATH`. Without it, and with nix installed, the build runs it from nixpkgs.
- node, for `npx`, which fetches `@gltf-transform/cli` at the version pinned in `build.sh`.
- ImageMagick (`magick`) and `zip`.
- What `../build.sh --cache` needs: `curl`, uv and, off macOS, `FONT_DIR`. See [Building on Linux](../README.md#building-on-linux).

`CYCLES_DEVICE` picks the GPU: `METAL` on macOS and `OPTIX` elsewhere unless set, and `CUDA` for an NVIDIA card without OptiX. `XR_LIGHTMAP` and `XR_SAMPLES` change the room image's width and the bake's samples, for a quick look.

On a GTX 1080 the tent takes about an hour: 37 minutes for the bake, 18 for the texture pack, and the rest for the renders at the seat. The other rooms bake in 18 to 31 minutes.

## License

The rooms are baked from the same scenes as the 360° images and show the same artwork, device models, HDRIs and NASA images. See [LICENSE-environments.md](../LICENSE-environments.md).

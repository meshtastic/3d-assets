# Device models

Builds real-size models of devices from the front-view SVGs on the flasher,
as `.usdz` for Apple platforms and `.glb` for Android, desktop and the web. They
are published to `public/models/devices/` in web-flasher, where both apps get them.

```bash
models/build.sh                  # build every spec, check, convert, render
models/build.sh thinknode_m1     # just one
models/publish-flasher.sh        # open a web-flasher PR with out/*.usdz and out/*.glb
```

Runs on macOS and Linux. Needs `uv` and `curl`; Python 3.13 and the packages
are fetched on first run. Each script's packages are pinned in the `.lock` file
next to it, so every machine builds the same models; update one with
`uv lock --script --upgrade models/<script>.py`. Each model is checked against the ARKit rules by `usdcheck.py`, converted to GLB
by `usdz2glb.py`, checked again by `glbcheck.py`, and rendered from the GLB by `render.py`. Review
`out/contact-sheet.html` before publishing. The build lists any vendor SVGs in
the API that don't have a spec yet.

Only supported devices get a model: `activelySupported` in the API's
`deviceHardware`, with `supportLevel` 1 or 2. Level 3 is legacy hardware.

CI builds every model on each pull request and uploads the models and contact
sheet as an artifact. To publish, run the "Publish models to the web flasher"
workflow from the Actions tab. It builds from `master` and opens the web-flasher
pull request, like `publish-flasher.sh` does locally.

Each model takes its name from its SVG (`thinknode_m1.svg` → `thinknode_m1.usdz`),
so a device's `images` entry maps to its model by swapping the extension. The
copyright notice is written into every file's layer metadata, and the GLB
carries it in `asset.extras`. The license is in [LICENSE-models.md](LICENSE-models.md).

Every mesh is a draw call, so parts that share a material are joined into one mesh named
`Part_<material>`. `Screen`, `Display`, the status LEDs and any part with `Button` in its name stay separate, because
apps look them up by name, and so does every part of a model with a `[face]`. Faces hidden between
raised regions or under them are left out, and straight edges carry no extra points.

`usdz2glb.py --static` bakes a posed model such as Chirpy into one mesh for each material, without
the hidden face parts, for an app that shows it without posing it:

```bash
uv run --locked models/usdz2glb.py models/out/chirpy.usdz --out <dir> --static
```

## Specs

`specs/<svg name>.toml` gives the real size and, optionally, how to build parts.

```toml
[size]
width_mm = 51.6          # published dimensions of the device
height_mm = 82.0
depth_mm = 26.3
covers = "case, excludes antenna"
source = "https://…"     # where the numbers came from
confidence = "vendor"    # vendor, cad, retailer or estimated (say from what)
```

By default the drawing is scaled so its width matches `width_mm`. The outline
is extruded to `depth_mm`, and each color region sits on the front as a thin raised
layer. Optional `[size]` keys:

- `fit_bbox = [x0, y0, x1, y1]`: the SVG region the dimensions refer to, when the
  drawing includes more than the device (an antenna drawn out to the side, for example).
- `stretch`: how many times taller to draw a drawing whose proportions are off, when CAD
  shows the real ones. Coordinates in the spec stay those of the original drawing.
- `appendage`: when the drawing is taller than the published height, the extra is
  built thin. `"top"` (default) or `"bottom"` say where it is, `"outside"` makes
  everything outside `fit_bbox` thin, and `"none"` turns this off.
- `body_height_mm`: the full-depth height, when the published height includes an antenna.
- `appendage_depth_mm`: thickness of those thin parts.
- `board_mm`: for a bare board, the PCB thickness. The outline is built this
  thin, and `depth_mm` stays the overall height of the stack.
- `edge_radius_mm`, `front_edge_radius_mm`: round the case's back and front
  edges. Keep the front small when the drawing has a bezel at the edge.
- `body_color`: the case color, when the drawing's main color is a panel or
  label rather than the case.
- `clean_body_mm`, `body_radius_mm`: for a plain rectangular case with legs or an
  antenna drawn across its edge. The body becomes a rounded rectangle fitted to it,
  with corners of `body_radius_mm`, so those strokes leave no stubs or dents in the
  rim. `clean_body_mm` must be wider than the strokes (half-width is enough).

Other optional entries, with coordinates in SVG units:

- `[[block]]`: a component that stands above a board: a `bbox` and a height
  `h` in mm. The face details inside the bbox sit on its top. See `specs/rak4631.toml`.
  `base_mm` raises it on standoffs, `hollow_under = true` leaves no board under
  it (for a board that overhangs), `back = true` puts it under the board, and
  `side_color` colors its sides.
- `[[antenna]]`: a round antenna from `start` (its base) to `end` (its tip),
  at any angle. The radius is measured from the drawing, or set with `radius_mm`
  for an antenna drawn end-on, and `min_radius_mm` bridges small gaps in the
  drawing. Each color band becomes its own part. Unless `dome = false`, the tip
  ends in an even dome as wide as the shaft just below it. Don't add a wider
  cap at the tip; end the whip (or a `[[lathe]]`) with `dome = true` instead.
- `[[thin]]`: a region (`bbox` or `polygon`) built at its own `depth_mm`
  instead of full depth, for lanyards, clips, side buttons, stands and flat
  antennas. `edge_radius_mm` rounds its edges, `z_mm` moves it forward or back,
  and `color` builds it in its own color instead of the body's. `puff_mm`
  inflates it like a cushion instead, with edges rounded to that radius, so a
  part narrower than it comes out round; `dome` adds a rise in the wider parts.
  The drawing's details follow the curved front; `bare_edge_mm` leaves off
  any within that distance of the edge, such as a drawn outline.
- `[[tube]]`: a round wire swept through `points` at `radius_mm`, for a bent
  wire the drawing shows as a line. `cut_width` is how much of the drawn line
  it replaces.
- `[[ball]]`: a sphere at `center` with `radius_mm`, for a knob the drawing
  shows flat. It replaces the drawing inside `cut_bbox`.

`[screen]` marks the display: `bbox` is its visible area in SVG units. It
becomes a part named `Screen`, laid on whatever is frontmost there in the color
drawn there (or `color`). The app finds it by that name to show the connected
radio's live screen on the model, and the name carries into the GLBs
for Android. Give one to every device with a display. A hand-tuned model can
name its own `[[part]]` `Screen` instead.

`panel` says what the display is: `"oled"`, `"tft"` or `"eink"`, taken from the
device's firmware variant. `light` is the color of its light: an OLED's pixels
or a TFT's backlight (white unless given), or an e-paper frontlight (none unless
given). With a `panel`, `Screen` gets a material of its own, also named
`Screen`, that shows the display switched on and blank: a TFT glows faintly
with its backlight and frontlit e-paper with its frontlight, while an OLED
stays dark and plain e-paper only reflects. The file's metadata gains
`screen`, one string such as `panel=oled light=#4da6ff on=#4da6ff off=#000000`:
layer custom data in the USDZ, `asset.extras.screen` in the GLB. `on` and `off`
are the colors of a set and a clear pixel, for an app coloring a one-bit
picture of an OLED or e-paper screen. A TFT has neither; the radio sends its
colors. A `[screen]` with no `bbox` describes a `[[part]]`
named `Screen`.

`[face]` gives a character a poseable face. `bbox` is the face area in SVG
units; an empty node named `Face` sits at its center on the front, facing out.
Every shape in the drawing with class `face` (or `class = "..."`) becomes its own
flat part under `Face`, named by its `id` and pivoted at its own center, so an
app can scale, move or turn each one with node transforms alone. Parts sit
`layer_mm` (0.3) off the face, times the shape's `data-layer` (default 1), and
are `thickness_mm` (0.1) thick. Parts listed in `shown` start at scale 1, the
rest at scale 0. The GLB keeps these nodes' translation and scale.

Chirpy's face parts, from the expressions in chirpy-vtuber: `BrowL`/`BrowR`,
`EyePillL`/`EyePillR` and `MouthLine` show by default (neutral). Hidden:
`EyeArcL`/`R` (happy), `EyeHeartL`/`R` (hearts), `EyeRingL`/`R` with
`EyePupilL`/`R` above them (surprised), `EyeLineL`/`R` (sleepy), `MouthOpen` and
`Zzz`. Blink scales an `EyePill` down in y, angry squints the pills (y 0.7) and
turns the brows, a frown flips `MouthLine` with a negative y scale. The LED
stays `Face_454656`.

A fill color becomes plastic unless it is a gold (`#d8b258`, say), which becomes metal. Cream, white
and bright yellow stay plastic; give a real metal in one of those colors its own `c_<hex>` entry.

`[materials]` entries take `color`, `roughness`, `metallic`, `opacity` and
`emissive` (a fraction of the color, so dim viewer lighting can't wash it out).
An entry named `c_<hex>` overrides the material picked for that fill color.

When the flasher's illustration isn't a front view (a perspective drawing, or
several views in one), draw the front ourselves from the device's measurements
and point the spec at it with a top-level `drawing = "drawings/<name>.svg"`.
build.sh then uses that file instead of downloading the flasher's. Draw it in
mm so it can be checked against the measurements.

A top-level `copyright` replaces the notice written into the file, for a model
that isn't of a manufacturer's device (`specs/chirpy.toml`).

`[[solid]]` places a block by measurement instead of by the drawing, for ports,
buttons and screws on the sides, top and back, and for stands:

```toml
[[solid]]
name = "USBC"
material = "port"
center_mm = [0, -0.1, 1.25]  # x from the center line, y up from the bottom, z out of the front (0 = middle of the body)
size_mm = [8.9, 0.4, 3.2]
radius_mm = 1.6              # rounds the corners of its two largest sides
rotate_deg = [0, 0, 0]       # about x, y, then z, around its own center
source = "Seeed STEP, measured"
```

For a round part such as an SMA connector or a hinge, set `shape = "cylinder"`
and `axis` (`"x"`, `"y"` or `"z"`): `size_mm` is then its length along the axis
and its diameter across. `sides = 6` makes a hex nut.

For a hand-tuned model, set `auto = false` and describe the parts with
`[[part]]` rules (match an SVG class and place it as body or a raised layer),
`[[lathe]]` (round parts such as antennas) and `[[box]]` (simple blocks such as
buttons). Coordinates are SVG units. See `specs/rak_wismesh_pocket.toml`.

A `center_mm` of only `[x, y]` seats the block on whatever is frontmost there, and
`[[erase]]` with a `bbox` drops the drawn shapes wholly inside it, such as LEDs the
drawing puts in the wrong place.

### Status LEDs

Apps find LEDs by name: `LedPower`, `LedPairing`, `LedLora`, `LedNotification` (the
firmware's roles), `LedCharge` (a hardware charge LED) and `LedBattery1` to
`LedBattery4`. One light shared by several roles takes one name. The material gives the
unlit color (`ledred`, `ledorange`, `ledyellow`, `ledgreen`, `ledblue`, `ledwhite`; built
into `svg2usdz.py`) and has no emission. A board with no sourced LED position has none.

## Checks

`build.sh` fails a model that breaks an ARKit rule (`usdcheck.py`) or that `glbcheck.py` finds
fault with: a surface seen from its inside, a part floating free of the rest, over 1.3 MB, or over
45 draw calls. When one of those is right for the device, its spec allows exactly that much:

```toml
[check]
floating = ["Puff_c_ffffff"]  # the parts that float
draws = 60                    # a higher limit; also size (KB) and see_through (rays in a million)
```

An allowance the model doesn't need fails too.

## Banana for scale

`banana_for_scale.py` builds the banana the apps stand beside a model, on
the cinema's stand and in the AR view, at real size. It isn't built from a spec
and isn't published to the flasher, so it is written to its own folder,
`out/extras/`, away from the device models in `out/`.

```bash
uv run --locked models/banana_for_scale.py                               # writes out/extras/banana_for_scale.usdz and .glb
uv run --locked models/banana_for_scale.py --apple ../Meshtastic-Apple   # and copies it into the app
```

It renders `drawings/banana_icon.svg` ("Banana icon" by Keistutis on
[Openclipart](https://openclipart.org/detail/189457/banana), CC0) without its
shadow, stands it on end with the stem up, inflates the outline into a round
banana 18.5 cm tall, and lays the drawing on its front and back. The front gets
an oval white label with the Meshtastic logo, downloaded from the design repo
at a fixed commit and checked against its hash.

#!/usr/bin/env bash
#
#  Builds the cinema rooms as Android XR environments into ../out/android-xr/rooms: for each
#  room a baked glb, an IBL zip, its anchors file and a check render from the seat.
#
#    environments/android-xr/build.sh               # every room
#    environments/android-xr/build.sh sar_tent      # one room, or several
#
#  Needs Blender (5.2 or later; the official build, for the GPU), Filament's cmgen, the ktx
#  tools, node (npx), ImageMagick, zip, and what ../build.sh --cache needs. See README.md.
#
#    BLENDER         the blender to run            (blender on PATH, or the one in /Applications)
#    FILAMENT_BIN    the folder cmgen is in        (cmgen on PATH)
#    CYCLES_DEVICE   OPTIX, CUDA or METAL          (METAL on macOS, OPTIX elsewhere)
#    FONT_DIR        stand-in fonts, off macOS     (see README.md)
#    XR_OUT          where the build goes          (../out/android-xr)
#    XR_LIGHTMAP     the room lightmap's width     (8192)
#    XR_SAMPLES      the bake's samples            (64)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SCENES="$(cd "$HERE/.." && pwd)"
OUT="${XR_OUT:-$SCENES/out/android-xr}"
BLENDER="${BLENDER:-$(command -v blender || echo /Applications/Blender.app/Contents/MacOS/Blender)}"
CMGEN="${FILAMENT_BIN:+$FILAMENT_BIN/}cmgen"
# Pinned so a new release can't quietly change the pack.
GT="npx -y @gltf-transform/cli@4.5.1"
LIGHTMAP="${XR_LIGHTMAP:-8192}"
SAMPLES="${XR_SAMPLES:-64}"
if [ -z "${CYCLES_DEVICE:-}" ]; then
	if [ "$(uname)" = Darwin ]; then CYCLES_DEVICE=METAL; else CYCLES_DEVICE=OPTIX; fi
fi
export CYCLES_DEVICE

for tool in "$BLENDER" "$CMGEN" npx magick zip; do
	command -v "$tool" >/dev/null 2>&1 || { echo "error: $tool is not there" >&2; exit 1; }
done
# gltf-transform runs ktx for the texture packs: the one on PATH, or nixpkgs' through nix.
if command -v ktx >/dev/null 2>&1; then
	with_ktx() { "$@"; }
elif command -v nix >/dev/null 2>&1; then
	with_ktx() { nix shell nixpkgs#ktx-tools -c "$@"; }
else
	echo "error: ktx (KTX-Software) is not on PATH" >&2
	exit 1
fi

# The downloads and the textures every scene reads from cache/. The textures' fonts are macOS's.
if [ "$(uname)" != Darwin ] && [ -z "${FONT_DIR:-}" ]; then
	echo "error: set FONT_DIR to a folder of stand-in fonts; see README.md" >&2
	exit 1
fi
"$SCENES/build.sh" --cache
mkdir -p "$OUT/rooms" "$OUT/views" "$OUT/work"

blend() { "$BLENDER" -b --factory-startup --python-exit-code 1 "$@"; }

# The view panoramas: the far field a cutout room shows behind its glass.
view() {
	local name="$1" script="$2" hdri="$3" rotation="$4" strength="$5"
	[ -s "$OUT/views/$name.png" ] && return
	blend -P "$SCENES/$script.py" -- --hdri "$hdri" --rotation "$rotation" --strength "$strength" \
		--out "$OUT/views/$name.png" --width 8192 --samples 128 >"$OUT/work/$name.log" 2>&1
}

# Seats moved off the room's own so geometry keeps Google's clearances (meters right and forward
# of that seat): the lighthouse lens stood 1.09 m behind it, the lookout's fire finder 0.86 m
# from it.
seat_move() {
	case "$1" in
	lighthouse) echo "0 0.45" ;;
	fire_lookout) echo "0 0.8" ;;
	esac
}

room() {
	local name="$1" dome="$2"
	shift 2
	local w="$OUT/work/$name" move
	mkdir -p "$w"
	echo "== $name"
	# The scene script builds the room and saves it; its small render is only a by-product.
	blend -P "$SCENES/${name%%-*}.py" -- --out "$w/thumb.png" --width 256 --samples 1 --blend "$w/$name.blend" "$@" >"$w/build.log" 2>&1
	move="$(seat_move "$name")"
	if [ -n "$move" ]; then
		# shellcheck disable=SC2086 # the move is two numbers
		blend "$w/$name.blend" -P "$HERE/reseat.py" -- $move "$w/thumb_anchors.json" >"$w/reseat.log" 2>&1
	fi
	cp "$w/thumb_anchors.json" "$OUT/rooms/${name}_anchors.json"
	blend "$w/$name.blend" -P "$HERE/bake.py" -- "$w/raw.glb" "$LIGHTMAP" "$SAMPLES" 8192 "$dome" >"$w/bake.log" 2>&1
	grep '^XR' "$w/bake.log" || true
	{
		# shellcheck disable=SC2086 # GT is a command and its arguments
		with_ktx $GT uastc "$w/raw.glb" "$w/a.glb" --pattern room --level 2 --rdo --rdo-lambda 4 --zstd 18
		# shellcheck disable=SC2086
		with_ktx $GT etc1s "$w/a.glb" "$w/b.glb" --pattern dome
		# shellcheck disable=SC2086
		$GT draco "$w/b.glb" "$OUT/rooms/$name.glb"
	} >"$w/pack.log" 2>&1
	blend "$w/$name.blend" -P "$HERE/seat.py" -- "$w/seat.exr" 1024 128 >"$w/exr.log" 2>&1
	rm -rf "$w/ibl" && mkdir -p "$w/ibl"
	magick -size 100x50 xc:black "$w/ibl/black_skybox.png"
	(
		cd "$w/ibl"
		"$CMGEN" --quiet --format=rgb32f --size=128 --extract=./skybox_ibl ./black_skybox.png
		cp ../seat.exr ./seat.exr
		"$CMGEN" --quiet --format=rgb32f --size=128 --deploy=./skybox_ibl --ibl-ld=. --ibl-samples=1024 --extract-blur=0.0 --sh-irradiance --sh-shader --sh-output=./skybox_ibl/sh.txt ./seat.exr
		cd skybox_ibl
		cp -f black_skybox/* seat/
		mv black_skybox black_skybox_old
		mv seat black_skybox
		rm -f "$OUT/rooms/${name}_ibl.zip"
		zip -q "$OUT/rooms/${name}_ibl.zip" black_skybox/*
	)
	blend -P "$HERE/seat.py" -- "$OUT/rooms/${name}_seat.png" 2048 4 "$w/raw.glb" >"$w/seat.log" 2>&1
	ls -la "$OUT/rooms/$name.glb" "$OUT/rooms/${name}_ibl.zip"
}

ROOMS=("$@")

# Each view renders once, when the first room that shows it is built.
forest() { view fire_lookout_sky forest_view kloppenheim_06_puresky_4k.hdr 5.5 1; }
sea() { view lighthouse_sky sea_view kloppenheim_06_puresky_4k.hdr 131.5 1; }
city() { view city_rooftop_sky city_view kloppenheim_06_puresky_4k.hdr 5.5 1; }
earth() {
	[ -s "$OUT/views/space_earth.png" ] && return
	blend -P "$SCENES/space_earth.py" -- --out "$OUT/views/space_earth.png" --width 8192 --samples 128 >"$OUT/work/space_earth.log" 2>&1
}

V="$OUT/views"
if [ ${#ROOMS[@]} -eq 0 ]; then
	ROOMS=(sar_tent ham_shack fire_lookout castle_tower-gray castle_tower-pink lighthouse city_rooftop sky_deck space_cupola)
fi
for r in "${ROOMS[@]}"; do
	case "$r" in
	sar_tent | ham_shack) room "$r" - ;;
	fire_lookout) forest && room "$r" "$V/fire_lookout_sky.png" ;;
	castle_tower-gray) forest && room "$r" "$V/fire_lookout_sky.png" --stone gray ;;
	castle_tower-pink) forest && room "$r" "$V/fire_lookout_sky.png" --stone pink ;;
	lighthouse) sea && room "$r" "$V/lighthouse_sky.png" ;;
	city_rooftop | sky_deck) city && room "$r" "$V/city_rooftop_sky.png" ;;
	space_cupola) earth && room "$r" "$V/space_earth.png" ;;
	*) echo "unknown room $r" >&2 && exit 2 ;;
	esac
done

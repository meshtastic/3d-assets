#!/bin/bash
#
#  build.sh
#  Meshtastic
#
#  Copyright(c) Garth Vander Houwen 10/23/26.
#
#  Renders the cinema environments as HEIC into out/Environments, with each one's anchors file.
#  Runs on macOS only: it needs Blender (5.2 or later) in /Applications, sips, the system fonts,
#  and uv, which fetches Pillow, numpy and resvg-py for make_textures.py. --cache alone also runs
#  on Linux, with FONT_DIR set and Pillow in place of sips; see README.md.
#
#    environments/build.sh                    # full size, into out/Environments
#    environments/build.sh --apple <checkout> # and copy them into a Meshtastic-Apple checkout
#    environments/build.sh --preview          # 2048 wide, quick look in out/
#    environments/build.sh --cache            # only fill cache/: the downloads and the textures
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BLENDER="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
DEST="$HERE/out/Environments"
# Where the images go in a Meshtastic-Apple checkout.
APPLE_PATH="Packages/CinemaContent/Sources/CinemaContent/Environments"
# Full-size width. At 4096 the lettering on the tent's plaque was soft; at 8192 it is sharp.
# See README.md.
WIDTH=8192
# HEIC quality, picked by comparing against the rendered PNG; see README.md.
HEIC_QUALITY=88
# The design repo commit the branding is taken from, so a change there can't quietly change
# the artwork.
DESIGN_REF=1d905eefcbcfc0c79d2e9f03700f081e23b2dc5d

PREVIEW=0
CACHE_ONLY=0
APPLE=""
while [ $# -gt 0 ]; do
	case "$1" in
		--preview) PREVIEW=1 ;;
		--cache) CACHE_ONLY=1 ;;
		--apple)
			APPLE="${2:?--apple needs the path of a Meshtastic-Apple checkout}"
			[ -d "$APPLE/$APPLE_PATH" ] || { echo "error: $APPLE/$APPLE_PATH is not there" >&2; exit 1; }
			shift ;;
		*) echo "usage: build.sh [--preview] [--cache] [--apple <Meshtastic-Apple checkout>]" >&2; exit 1 ;;
	esac
	shift
done

mkdir -p "$HERE/cache/brand" "$HERE/cache/models" "$HERE/out" "$DEST"

# Downloads one of Meshtastic's drawings from the design repo into cache/brand/, under its own
# file name.
brand() {
	local path="$1"
	local file="$HERE/cache/brand/$(basename "$path")"
	if [ ! -f "$file" ]; then
		curl -sfL -o "$file.part" "https://raw.githubusercontent.com/meshtastic/design/$DESIGN_REF/$path"
		mv "$file.part" "$file"
	fi
}
brand logo/svg/Mesh_Logo_Black.svg
brand typelogo/typelogo.svg
brand chirpy/chirpy.svg
brand solutions/meshtastic-solutions-mark.svg

# The device models the scenes stand on desks and masts: every .usdz a script names. One built
# here by models/build.sh is used if it is there; otherwise the published one from the flasher.
for model in $(grep -oh '[A-Za-z0-9_.-]*\.usdz' "$HERE"/*.py | sort -u); do
	file="$HERE/cache/models/$model"
	if [ -f "$HERE/../models/out/$model" ]; then
		cp "$HERE/../models/out/$model" "$file"
	elif [ ! -f "$file" ]; then
		curl -sfL -o "$file.part" "https://flasher.meshtastic.org/models/devices/$model"
		mv "$file.part" "$file"
	fi
done

# Downloads a Poly Haven HDRI (CC0) into cache/ as <name>_<res>.hdr, the file an environment
# names in render_room().
hdri() {
	local name="$1" res="$2"
	local file="$HERE/cache/${name}_${res}.hdr"
	if [ ! -f "$file" ]; then
		# To a temporary name first, so a broken download is never taken for a finished one.
		curl -sfL -o "$file.part" "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/$res/${name}_${res}.hdr"
		mv "$file.part" "$file"
	fi
}

# Downloads one of NASA's Earth images (public domain) into cache/ as <file>, from its path
# under NASA's Earth Observatory image assets.
nasa() {
	local file="$1" path="$2"
	if [ ! -f "$HERE/cache/$file" ]; then
		curl -sfL -o "$HERE/cache/$file.part" "https://assets.science.nasa.gov/content/dam/science/esd/eo/images/$path"
		mv "$HERE/cache/$file.part" "$HERE/cache/$file"
	fi
}

# "Sunset Forest", the view out of the tent's door and windows.
hdri sunset_forest 8k
# "Kiara 8" at sunset, the light on the fire lookout's cab.
hdri kiara_8_sunset 8k
# A clear sunset sky with no horizon in it, over the lookout's forest view and real terrain.
hdri kloppenheim_06_puresky 4k
# The ground and the city lights in the view out of the space station's cupola: NASA's Blue Marble
# Next Generation for July, with topography and bathymetry, cut down to 16384 wide, the largest
# texture Blender's GPU render takes; and NASA's Black Marble 2016.
nasa world.topo.bathy.200407.3x21600x10800.jpg bmng/bmng-topography-bathymetry/july/world.topo.bathy.200407.3x21600x10800.jpg
nasa BlackMarble_2016_3km_gray.jpg imagerecords/144000/144897/BlackMarble_2016_3km_gray.jpg
# The clouds over the globe the app turns behind the cupola: the Blue Marble 2002 cloud layer.
nasa_feature() {
	local file="$1"
	if [ ! -f "$HERE/cache/$file" ]; then
		curl -sfL -o "$HERE/cache/$file.part" "https://assets.science.nasa.gov/content/dam/science/esd/eo/content-feature/bluemarble/images/$file"
		mv "$HERE/cache/$file.part" "$HERE/cache/$file"
	fi
}
nasa_feature cloud_combined_2048.jpg
if [ ! -f "$HERE/cache/blue_marble_july_16384.jpg" ]; then
	if command -v sips >/dev/null 2>&1; then
		sips -Z 16384 -s formatOptions 95 "$HERE/cache/world.topo.bathy.200407.3x21600x10800.jpg" --out "$HERE/cache/blue_marble_july_16384.jpg" >/dev/null
	else
		# Off macOS, Pillow makes the same cut.
		uv run --quiet --with pillow==13.0.0 python -c 'import sys; from PIL import Image; Image.MAX_IMAGE_PIXELS = None; Image.open(sys.argv[1]).resize((16384, 8192), Image.LANCZOS).save(sys.argv[2], quality=95)' \
			"$HERE/cache/world.topo.bathy.200407.3x21600x10800.jpg" "$HERE/cache/blue_marble_july_16384.jpg"
	fi
fi

# Pinned so a new release can't quietly change the artwork.
uv run --quiet --with pillow==13.0.0 --with numpy==2.5.4 --with resvg-py==0.5.0 python "$HERE/make_textures.py"

# With --cache, stop here: cache/ has everything a scene reads.
if [ "$CACHE_ONLY" = 1 ]; then
	exit 0
fi

# Renders one environment script, <name>.py, and ships <name>.heic and <name>_anchors.json.
environment() {
	local name="$1"
	# Blender exits 0 when a script raises unless told otherwise, and a failed render would
	# otherwise leave the last run's image and anchors here to be shipped. --factory-startup keeps
	# the user's own Blender startup file, preferences and add-ons out of the render.
	rm -f "$HERE/out/$name.png" "$HERE/out/${name}_preview.png" "$HERE/out/${name}_anchors.json"
	if [ "$PREVIEW" = 1 ]; then
		"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$name.py" -- --out "$HERE/out/${name}_preview.png" --width 2048 --samples 48
		return
	fi
	"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$name.py" -- --out "$HERE/out/$name.png" --width "$WIDTH" --samples 160
	sips -s format heic -s formatOptions "$HEIC_QUALITY" "$HERE/out/$name.png" --out "$DEST/$name.heic" >/dev/null
	# Where the app puts its live panels; must ship with the image it was rendered with.
	cp "$HERE/out/${name}_anchors.json" "$DEST/${name}_anchors.json"
	echo "Wrote $DEST/$name.heic and ${name}_anchors.json"
}

# Renders <script>.py in one of its stones as <script>_<stone>.heic, and ships <script>_anchors.json,
# which is the same for every stone: stone_environment <script> <stone>.
stone_environment() {
	local script="$1" stone="$2"
	local name="${script}_${stone}"
	rm -f "$HERE/out/$name.png" "$HERE/out/${name}_preview.png" "$HERE/out/${name}_anchors.json"
	if [ "$PREVIEW" = 1 ]; then
		"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$script.py" -- --out "$HERE/out/${name}_preview.png" --width 2048 --samples 48 --stone "$stone"
		return
	fi
	"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$script.py" -- --out "$HERE/out/$name.png" --width "$WIDTH" --samples 160 --stone "$stone"
	sips -s format heic -s formatOptions "$HEIC_QUALITY" "$HERE/out/$name.png" --out "$DEST/$name.heic" >/dev/null
	# Every stone shares one anchors file, so a stone whose anchors differ from one rendered
	# earlier in this run is an error.
	if [ "${STONE_ANCHORS:-}" = "$script" ] && ! cmp -s "$HERE/out/${name}_anchors.json" "$DEST/${script}_anchors.json"; then
		echo "error: ${name}_anchors.json differs from the other stones' anchors" >&2
		exit 1
	fi
	cp "$HERE/out/${name}_anchors.json" "$DEST/${script}_anchors.json"
	STONE_ANCHORS="$script"
	echo "Wrote $DEST/$name.heic and ${script}_anchors.json"
}

# Renders an HDRI alone as <name>.heic, the sky an environment with a cutout image shows behind
# its glass: sky <name> <hdri file> <rotation> <strength>.
sky() {
	local name="$1" file="$2" rotation="$3" strength="$4"
	rm -f "$HERE/out/$name.png"
	if [ "$PREVIEW" = 1 ]; then
		"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/sky.py" -- --hdri "$file" --rotation "$rotation" --strength "$strength" --out "$HERE/out/${name}_preview.png" --width 2048 --samples 16
		return
	fi
	"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/sky.py" -- --hdri "$file" --rotation "$rotation" --strength "$strength" --out "$HERE/out/$name.png" --width "$WIDTH" --samples 16
	sips -s format heic -s formatOptions "$HEIC_QUALITY" "$HERE/out/$name.png" --out "$DEST/$name.heic" >/dev/null
	echo "Wrote $DEST/$name.heic"
}

# Renders <script>.py as <name>.heic, a view that needs no HDRI, which an environment with a cutout
# image shows behind its glass: painted <name> <script>.
painted() {
	local name="$1" script="$2"
	rm -f "$HERE/out/$name.png"
	if [ "$PREVIEW" = 1 ]; then
		"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$script.py" -- --out "$HERE/out/${name}_preview.png" --width 2048 --samples 32
		return
	fi
	"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$script.py" -- --out "$HERE/out/$name.png" --width "$WIDTH" --samples 128
	sips -s format heic -s formatOptions "$HEIC_QUALITY" "$HERE/out/$name.png" --out "$DEST/$name.heic" >/dev/null
	echo "Wrote $DEST/$name.heic"
}

# Renders <script>.py as <name>.heic, a landscape an environment with a cutout image shows behind
# its glass: view <name> <script> <hdri file> <rotation> <strength>.
view() {
	local name="$1" script="$2" file="$3" rotation="$4" strength="$5"
	rm -f "$HERE/out/$name.png"
	if [ "$PREVIEW" = 1 ]; then
		"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$script.py" -- --hdri "$file" --rotation "$rotation" --strength "$strength" --out "$HERE/out/${name}_preview.png" --width 2048 --samples 32
		return
	fi
	"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/$script.py" -- --hdri "$file" --rotation "$rotation" --strength "$strength" --out "$HERE/out/$name.png" --width "$WIDTH" --samples 128
	sips -s format heic -s formatOptions "$HEIC_QUALITY" "$HERE/out/$name.png" --out "$DEST/$name.heic" >/dev/null
	echo "Wrote $DEST/$name.heic"
}

environment sar_tent
environment ham_shack
environment fire_lookout
# The lookout's skies, both with the sun where the Kiara sunset that lights the cab has it (each
# sun was found by rendering the sky alone and looking for its brightest pixel): forested ridges
# seen from the tower under a clear sunset, and that clear sky alone, for behind real terrain.
view fire_lookout_sky forest_view kloppenheim_06_puresky_4k.hdr 5.5 1
sky fire_lookout_puresky kloppenheim_06_puresky_4k.hdr 5.5 1
# The castle tower, lit as the lookout is so it shares the lookout's skies, in each of its stones.
stone_environment castle_tower gray
stone_environment castle_tower pink
# The lighthouse, lit by the same sunset as the lookout turned so the sun is low over the sea on the
# viewer's left, and its skies with the sun in the same place: the sea seen from the lantern, and
# the clear sky alone, for behind real terrain.
environment lighthouse
view lighthouse_sky sea_view kloppenheim_06_puresky_4k.hdr 131.5 1
sky lighthouse_puresky kloppenheim_06_puresky_4k.hdr 131.5 1
# The city rooftop, lit by the clear sunset the lookout's skies are painted from, at their turn:
# behind real buildings it shows fire_lookout_puresky, and with none, a made-up city under that sky.
environment city_rooftop
view city_rooftop_sky city_view kloppenheim_06_puresky_4k.hdr 5.5 1

# The sky deck, lit as the rooftop is, so it shares the rooftop's skies: its streets show under the
# glass floor.
environment sky_deck

# The space station's module under its cupola, lit by its own lights, and Earth from orbit, the
# view behind its windows.
environment space_cupola
painted space_earth space_earth
# The globe the app turns behind the cupola's windows: its ground, its night side's city lights and
# its clouds, as textures. space_earth above stays as the view shown if they can't be loaded.
# A preview leaves the shipped textures alone, like the rooms.
if [ "$PREVIEW" = 0 ]; then
	uv run --quiet --with pillow==13.0.0 --with numpy==2.5.4 python "$HERE/earth_textures.py"
	for name in space_earth_ground space_earth_lights space_earth_clouds; do
		sips -s format heic -s formatOptions "$HEIC_QUALITY" "$HERE/out/$name.png" --out "$DEST/$name.heic" >/dev/null
		echo "Wrote $DEST/$name.heic"
	done
fi

# Copy the finished set into the app's package.
if [ "$PREVIEW" = 0 ] && [ -n "$APPLE" ]; then
	cp "$DEST"/* "$APPLE/$APPLE_PATH/"
	echo "Copied $DEST into $APPLE/$APPLE_PATH"
fi

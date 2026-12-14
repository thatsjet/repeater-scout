#!/usr/bin/env bash
# Vendor the phone view's third-party files, so the page works with no internet:
# MapLibre GL JS, the pmtiles reader and the Atkinson Hyperlegible font, each
# from its official npm package, with its license beside it. The pmtiles npm
# package carries no license file, so that one comes from the PMTiles repo at a
# pinned commit, and the fflate license covers the copy of fflate bundled in
# pmtiles.js.
#
# Run it from anywhere on a machine with npm. Rerunning it with the same
# versions reproduces the committed files byte for byte, so a clean
# `git status` afterwards shows they are the upstream releases.
#
#     tools/vendor_phoneview.sh

set -euo pipefail

MAPLIBRE=6.22.0
PMTILES=4.5.0
FFLATE=0.8.2                 # the oldest version pmtiles 4.5.0 accepts; MIT in every 0.8 release
FONT=5.3.1                   # @fontsource/atkinson-hyperlegible
PMTILES_LICENSE_COMMIT=5897a82a16b233abac7b8f339c019b931c2bbf54

VENDOR="$(cd "$(dirname "$0")/.." && pwd)/scout/phoneview/static/vendor"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

cd "$work"
npm pack --silent "maplibre-gl@$MAPLIBRE" "pmtiles@$PMTILES" "fflate@$FFLATE" \
  "@fontsource/atkinson-hyperlegible@$FONT" >/dev/null
for pkg in maplibre-gl pmtiles fflate; do
  mkdir "$pkg" && tar xzf "$pkg"-*.tgz -C "$pkg"
done
mkdir font && tar xzf fontsource-atkinson-hyperlegible-*.tgz -C font

rm -rf "$VENDOR"
ml="$VENDOR/maplibre-gl-$MAPLIBRE"
pm="$VENDOR/pmtiles-$PMTILES"
fo="$VENDOR/atkinson-hyperlegible-$FONT"
mkdir -p "$ml" "$pm" "$fo"

# maplibre-gl.mjs loads its worker from maplibre-gl-worker.mjs beside it.
cp maplibre-gl/package/dist/{maplibre-gl.mjs,maplibre-gl-worker.mjs,maplibre-gl.css} "$ml/"
cp maplibre-gl/package/LICENSE.txt "$ml/"

cp pmtiles/package/dist/pmtiles.js "$pm/"
curl -sSfL -o "$pm/LICENSE" \
  "https://raw.githubusercontent.com/protomaps/PMTiles/$PMTILES_LICENSE_COMMIT/LICENSE"
cp fflate/package/LICENSE "$pm/fflate-LICENSE"

for weight in 400 700; do
  cp "font/package/files/atkinson-hyperlegible-latin-$weight-normal.woff2" "$fo/"
done
cp font/package/LICENSE "$fo/"

echo "Vendored into $VENDOR:"
(cd "$VENDOR" && find . -type f | sort | xargs ls -l | awk '{printf "  %9d  %s\n", $5, $9}')

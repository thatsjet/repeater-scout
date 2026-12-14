#!/usr/bin/env bash
# Fetch the phone view's offline map (ISC-60, ISC-74): an OpenStreetMap vector
# extract along your routes, cut from a Protomaps daily build with the pmtiles
# tool, into data/map.pmtiles. Run it at home with internet, on the Pi or on
# another computer (then copy the file into the Pi's data/ folder).
#
#   tools/fetch_map.sh [--corridor-km KM] [--bbox MIN_LON,MIN_LAT,MAX_LON,MAX_LAT]
#                      [--maxzoom N] [--build YYYYMMDD] [--out PATH] [--yes]
#
# The map covers a corridor either side of every route saved in data/routes/
# (python3 -m scout.routes add; 25 km each side unless --corridor-km says
# otherwise). --bbox takes a box instead, and needs no saved route. Max zoom 12
# (the default) shows streets in towns. The script prints the expected size
# first and, from a terminal, asks before downloading. --yes skips the question.
#
# The pmtiles tool comes from its GitHub release, checked against a pinned
# SHA-256, into data/bin/. The map never comes from OpenStreetMap's tile
# servers, whose policy forbids bulk downloads.
#
# Map data © OpenStreetMap contributors, under the Open Database License:
# https://www.openstreetmap.org/copyright. Basemap built by Protomaps:
# https://protomaps.com.

set -euo pipefail

PMTILES_VERSION=1.31.2
BUILDS=https://build.protomaps.com
BUILD_LIST=https://build-metadata.protomaps.dev/builds.json
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

usage() { sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; }
fail() { echo "$*" >&2; exit 1; }

bbox="" corridor=25 corridor_set=0 maxzoom=12 build="" out="$ROOT/data/map.pmtiles" yes=0
while [ $# -gt 0 ]; do
  case "$1" in --*=*) set -- "${1%%=*}" "${1#*=}" "${@:2}" ;; esac
  case "$1" in
    --bbox) bbox="${2:?--bbox needs a value}"; shift 2 ;;
    --corridor-km) corridor="${2:?--corridor-km needs a value}" corridor_set=1; shift 2 ;;
    --maxzoom) maxzoom="${2:?--maxzoom needs a value}"; shift 2 ;;
    --build) build="${2:?--build needs a value}"; shift 2 ;;
    --out) out="${2:?--out needs a value}"; shift 2 ;;
    --yes) yes=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; fail "Unknown option: $1" ;;
  esac
done
num='-?[0-9]+(\.[0-9]+)?'
[ -z "$bbox" ] || [[ "$bbox" =~ ^$num,$num,$num,$num$ ]] || fail "--bbox takes MIN_LON,MIN_LAT,MAX_LON,MAX_LAT, such as -124.0,32.8,-110.6,46.7"
[ -z "$bbox" ] || [ "$corridor_set" = 0 ] || fail "--bbox and --corridor-km don't go together: a box has no corridor."
[[ "$corridor" =~ ^[0-9]+(\.[0-9]+)?$ ]] && [[ "$corridor" =~ [1-9] ]] || fail "--corridor-km takes a distance in km, such as 25"
[[ "$maxzoom" =~ ^[0-9]+$ ]] && [ "$maxzoom" -le 15 ] || fail "--maxzoom takes a zoom from 0 to 15"
[ -z "$build" ] || [[ "$build" =~ ^[0-9]{8}$ ]] || fail "--build takes a date, YYYYMMDD"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

if [ -n "$bbox" ]; then
  area="--bbox=$bbox" what="the box $bbox"
else
  what="$(cd "$ROOT" && python3 -m scout.routes --dir "$ROOT/data/routes" region \
    --out "$work/region.geojson" --corridor-km "$corridor")" || exit 1
  area="--region=$work/region.geojson"
fi

if [ -z "$build" ]; then
  build="$(curl -fsSL "$BUILD_LIST" | grep -o '"key":"[0-9]\{8\}\.pmtiles"' | grep -o '[0-9]\{8\}' | sort | tail -1)" \
    || fail "Couldn't read the list of Protomaps builds at $BUILD_LIST."
fi
src="$BUILDS/$build.pmtiles"
part="${out%.pmtiles}.part.pmtiles"

sha256() {
  if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

pmtiles="$ROOT/data/bin/pmtiles-$PMTILES_VERSION"
if [ ! -x "$pmtiles" ]; then
  case "$(uname -s)/$(uname -m)" in
    Linux/aarch64|Linux/arm64)
      asset="go-pmtiles_${PMTILES_VERSION}_Linux_arm64.tar.gz"
      sum=f8bd47e7ea866863489cad588fbaf2f31f42e5821f7a03f009b3769f05801cb1 ;;
    Linux/x86_64)
      asset="go-pmtiles_${PMTILES_VERSION}_Linux_x86_64.tar.gz"
      sum=3ed7dbf4ec2e6dfe5e25b6f70d1ffc932729f93c86db353bf514dd71010a312f ;;
    Darwin/arm64)
      asset="go-pmtiles-${PMTILES_VERSION}_Darwin_arm64.zip"
      sum=40528f7f616fcbf91207cd48c8fc023d213f6d86c0cbf1f748732803d1880f3d ;;
    Darwin/x86_64)
      asset="go-pmtiles-${PMTILES_VERSION}_Darwin_x86_64.zip"
      sum=1f0dc02eee6c58312dd6c509faee1b5c32f0596568af1bf51f1b034e7a88a65b ;;
    *) fail "No pmtiles $PMTILES_VERSION build for $(uname -s) $(uname -m). Run this on the Pi or a Mac." ;;
  esac
  echo "Getting the pmtiles tool $PMTILES_VERSION ($asset)..."
  curl -fsSL -o "$work/$asset" "https://github.com/protomaps/go-pmtiles/releases/download/v$PMTILES_VERSION/$asset"
  [ "$(sha256 "$work/$asset")" = "$sum" ] || fail "$asset doesn't match its pinned SHA-256. Nothing installed."
  case "$asset" in
    *.zip) unzip -q -o "$work/$asset" pmtiles -d "$work" ;;
    *) tar xzf "$work/$asset" -C "$work" pmtiles ;;
  esac
  mkdir -p "$(dirname "$pmtiles")"
  mv "$work/pmtiles" "$pmtiles"
  chmod +x "$pmtiles"
fi

echo "Map: Protomaps build $build, $what, zoom 0 to $maxzoom."
plan="$("$pmtiles" extract "$src" "$part" "$area" --maxzoom="$maxzoom" --dry-run 2>&1)" \
  || fail "pmtiles couldn't plan the extract: $plan"
size="$(printf '%s\n' "$plan" | sed -n 's/.*transferred \(.*\) (overfetch.*archive size of \(.*\)$/\2 (a \1 download)/p')"
echo "Expected size: ${size:-unknown}."

if [ "$yes" = 0 ] && [ -t 0 ]; then
  read -r -p "Download it to $out? [y/N] " answer
  case "$answer" in [yY]*) ;; *) echo "Nothing downloaded."; exit 0 ;; esac
fi

# Download beside the old map and swap it in whole, so the phone view never
# serves half a file and a failed run leaves the old map in place.
mkdir -p "$(dirname "$out")"
rm -f "$part"
"$pmtiles" extract "$src" "$part" "$area" --maxzoom="$maxzoom" --quiet
mv "$part" "$out"

echo "Wrote $out ($(du -h "$out" | cut -f1))."
echo "Map data © OpenStreetMap contributors, Open Database License: https://www.openstreetmap.org/copyright"
echo "Basemap built by Protomaps: https://protomaps.com"

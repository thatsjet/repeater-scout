#!/usr/bin/env bash
# Builds Hamlib 4.7.2 for radios that have no driver of their own in Repeater
# Scout (docs/radios.md). Debian 13 ships 4.6.2, which doesn't know the ID-52.
# It goes into ~/hamlib/4.7.2, where Scout looks first, and touches nothing
# else on the system. Safe to run again: it does nothing once that's in place.
#
# Run on the scout, without sudo: ./hamlib-setup.sh
# It takes several minutes on a Pi 5.
set -euo pipefail

version=4.7.2
sha256=ae1fcf2dbc80ea0786ea8f047b09399c3f7737d1930442f61a031708ed33e88f
url=https://github.com/Hamlib/Hamlib/releases/download/$version/hamlib-$version.tar.gz
dest=$HOME/hamlib/$version
src=$HOME/hamlib/src

if [[ $EUID -eq 0 ]]; then
  echo "Run it without sudo, from the account Repeater Scout runs as." >&2
  exit 1
fi

installed() {
  local program
  for program in rigctl rigctld; do
    [[ "$("$dest/bin/$program" --version 2>/dev/null)" == *"Hamlib $version"* ]] || return 1
  done
}

if installed; then
  echo "Hamlib $version is already in $dest."
  exit 0
fi

for tool in curl gcc make sha256sum; do
  if ! command -v "$tool" > /dev/null; then
    echo "$tool is missing. Install the build tools first: sudo apt install build-essential curl" >&2
    exit 1
  fi
done

mkdir -p "$src"
cd "$src"
tarball=hamlib-$version.tar.gz
if ! echo "$sha256  $tarball" | sha256sum --check --status 2>/dev/null; then
  curl -fsSL -o "$tarball.part" "$url"
  if ! echo "$sha256  $tarball.part" | sha256sum --check --status; then
    rm -f "$tarball.part"
    echo "The download isn't the Hamlib $version this script was written for, so it was deleted." >&2
    exit 1
  fi
  mv "$tarball.part" "$tarball"
fi

rm -rf "hamlib-$version"
tar xzf "$tarball"
cd "hamlib-$version"

step() { # what it is, then the command. Its output goes to a log, shown only if it fails.
  local name=$1
  shift
  echo "$name..."
  if ! "$@" > "../$name.log" 2>&1; then
    tail -n 15 "../$name.log" >&2
    echo "$name failed. The whole log is $src/$name.log" >&2
    exit 1
  fi
}

step configure ./configure --prefix="$dest" --disable-static --without-cxx-binding --disable-winradio
step build nice -n 15 make -j2
step install make install

if ! installed; then
  echo "Hamlib was built, but $dest/bin/rigctld doesn't run." >&2
  exit 1
fi
rm -rf "$src/hamlib-$version"
echo "Hamlib $version is in $dest. Find your radio's name with:"
echo "  $dest/bin/rigctl -l | less"

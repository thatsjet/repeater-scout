#!/usr/bin/env bash
# Bench test for ISC-79: the Pi comes back as scout.local after every start.
# Reboots it N times from a computer on the same network and prints, for each
# boot, the name avahi ended up with and how many host name conflicts that
# boot logged. It reaches the Pi by IP address, checked against scout.local's
# known SSH host key, because a Pi that renamed itself has no scout.local.
#   tools/name-reboot-test.sh <you>@<the Pi's IP address> [N, default 10]
# Pass: every boot says scout.local with 0 conflicts. Exits 1 otherwise.
set -u
TARGET=${1:?usage: tools/name-reboot-test.sh <you>@<the Pi\'s IP address> [N]}
N=${2:-10}
SSH=(ssh -o ConnectTimeout=5 -o BatchMode=yes -o HostKeyAlias=scout.local "$TARGET")
bad=0
for i in $(seq 1 "$N"); do
  "${SSH[@]}" 'sudo systemctl reboot' >/dev/null 2>&1
  sleep 12
  t0=$SECONDS
  until "${SSH[@]}" true 2>/dev/null; do
    (( SECONDS - t0 > 180 )) && { echo "boot $i: not back after 3 minutes"; exit 1; }
    sleep 3
  done
  # Wait until the boot is 40 s old, past avahi's start and Wi-Fi's addresses settling.
  "${SSH[@]}" 'up=$(cut -d. -f1 /proc/uptime); (( up < 40 )) && sleep $(( 40 - up )); true'
  read -r name conflicts < <("${SSH[@]}" '
    busctl call org.freedesktop.Avahi / org.freedesktop.Avahi.Server GetHostNameFqdn | sed -E "s/^s \"(.*)\"$/\1/"
    journalctl -b -u avahi-daemon --no-pager | grep -c "Host name conflict"' | paste -sd' ' -)
  echo "boot $i: $name, $conflicts conflict(s)"
  [[ "$name" == "scout.local" && "$conflicts" == "0" ]] || bad=$((bad + 1))
done
echo "$bad of $N boots failed"
(( bad == 0 ))

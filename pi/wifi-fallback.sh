#!/usr/bin/env bash
# Repeater Scout Wi-Fi fallback (ISC-58, ISC-59). wifi-fallback.service runs it.
# On a saved Wi-Fi network it does nothing. Off one for two checks in a row, it
# starts the scout's own hotspot. While the hotspot runs, it scans every 2 min
# and moves back to a saved network as soon as one is in range. A saved network
# is a Wi-Fi connection on the Pi with autoconnect on.
set -uo pipefail
HOTSPOT=scout-hotspot   # NetworkManager profile that wifi-fallback-setup.sh writes
DEV=wlan0
IW=/usr/sbin/iw
TICK=15          # seconds between checks
SCAN_EVERY=120   # seconds between scans while the hotspot runs

saved_networks() {   # prints "uuid<TAB>ssid" per saved network
  local uuid type auto
  while IFS=: read -r uuid type auto; do
    [[ $type == 802-11-wireless && $auto == yes ]] || continue
    printf '%s\t%s\n' "$uuid" "$(nmcli -g 802-11-wireless.ssid con show uuid "$uuid")"
  done < <(nmcli -t -f UUID,TYPE,AUTOCONNECT con show)
}

leave_hotspot_if_home() {
  local visible uuid ssid
  # The radio can scan while it runs the hotspot, but only when forced to.
  visible=$("$IW" dev "$DEV" scan ap-force 2>/dev/null | sed -n 's/^[[:space:]]*SSID: //p')
  while IFS=$'\t' read -r uuid ssid; do
    grep -qxF -- "$ssid" <<<"$visible" || continue
    echo "A saved network is in range; leaving the hotspot to join it."
    nmcli --wait 45 con up uuid "$uuid" >/dev/null && return
    echo "Could not join it; restarting the hotspot."
    nmcli con up id "$HOTSPOT" >/dev/null
    return
  done < <(saved_networks)
}

down_checks=0
last_scan=$SECONDS
sleep 20   # after boot, give NetworkManager its first try at a saved network
while :; do
  read -r state _ < <(nmcli -g GENERAL.STATE dev show "$DEV")
  case $state in
    100)   # connected, to a saved network or to the hotspot
      down_checks=0
      if [[ $(nmcli -g GENERAL.CONNECTION dev show "$DEV") == "$HOTSPOT" ]] &&
         (( SECONDS - last_scan >= SCAN_EVERY )); then
        last_scan=$SECONDS
        leave_hotspot_if_home
      fi ;;
    30|120)   # disconnected or failed
      if (( ++down_checks >= 2 )); then
        echo "No saved network; starting the hotspot."
        nmcli con up id "$HOTSPOT" >/dev/null || echo "The hotspot did not start."
        down_checks=0
        last_scan=$SECONDS
      fi ;;
    *) down_checks=0 ;;   # NetworkManager is partway through connecting: let it finish
  esac
  sleep "$TICK"
done

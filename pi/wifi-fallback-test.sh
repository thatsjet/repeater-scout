#!/usr/bin/env bash
# Bench test for the Wi-Fi fallback: the hotspot comes up once every saved
# network is lost, and the Pi rejoins a saved network once one is back. It
# makes the saved networks look out of range by turning their autoconnect
# off, times the hotspot coming up, holds it HOLD seconds (default 180) so a
# phone can join, then turns autoconnect back on and times the return. SSH
# drops for the whole test, so run it detached:
#   sudo systemd-run --unit=wifi-test --collect --setenv=HOLD=180 /home/<you>/wifi-fallback-test.sh
# Result: wifi-fallback-test.log, next to this script.
# Add "boot" after the script's path to test the hotspot after a reboot instead.
set -uo pipefail
HOTSPOT=scout-hotspot
LOG=$(cd "$(dirname "$0")" && pwd)/wifi-fallback-test.log
HOLD=${HOLD:-180}
exec >"$LOG" 2>&1
chmod 644 "$LOG"
log() { echo "$(date +%T) $*"; }
active() { nmcli -g GENERAL.STATE,GENERAL.CONNECTION dev show wlan0 | paste -sd' '; }
# Without the service nothing brings the hotspot up, and the Pi would sit offline.
systemctl is-active -q wifi-fallback || { log "FAIL: wifi-fallback isn't running; run wifi-fallback-setup.sh first"; exit 1; }

mapfile -t saved < <(nmcli -t -f UUID,TYPE,AUTOCONNECT con show | awk -F: '$2=="802-11-wireless" && $3=="yes"{print $1}')
(( ${#saved[@]} )) || { log "FAIL: no saved Wi-Fi network to test with"; exit 1; }
restore() { for u in "${saved[@]}"; do nmcli con mod uuid "$u" connection.autoconnect yes; done; }
trap restore EXIT
log "saved networks: ${#saved[@]}"

if [[ ${1:-} == boot ]]; then
  # Boot test: reboot with no saved network. A one-shot unit turns them back on
  # 4 min after boot, then removes itself. Read the result in
  # journalctl -b -o short-monotonic -u wifi-fallback (seconds since boot).
  unit=/etc/systemd/system/wifi-fallback-boot-test.service
  cmds=$(printf 'nmcli con mod uuid %s connection.autoconnect yes; ' "${saved[@]}")
  cat >"$unit" <<EOF
[Unit]
Description=Wi-Fi fallback boot test: saved networks back 4 min after boot
After=NetworkManager.service

[Service]
ExecStart=/bin/sh -c '/bin/sleep 240; ${cmds}systemctl disable wifi-fallback-boot-test; rm -f $unit'

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable -q wifi-fallback-boot-test
  trap - EXIT
  sleep 5   # let the SSH session that started this close cleanly
  for u in "${saved[@]}"; do nmcli con mod uuid "$u" connection.autoconnect no; done
  log "saved networks off; rebooting. They come back 4 min after boot."
  systemctl reboot || restore
  exit
fi

sleep 5   # let the SSH session that started this close cleanly
for u in "${saved[@]}"; do nmcli con mod uuid "$u" connection.autoconnect no; done
nmcli con down uuid "$(nmcli -g GENERAL.CON-UUID dev show wlan0)" >/dev/null
t0=$SECONDS
until [[ $(active) == "100 (connected) $HOTSPOT" ]] || (( SECONDS - t0 > 120 )); do sleep 1; done
up=$((SECONDS - t0))
if (( up <= 60 )); then log "PASS: hotspot up ${up} s after losing the saved networks"
else log "FAIL: hotspot not up within 60 s (waited ${up} s; wlan0: $(active))"; fi

log "holding the hotspot ${HOLD} s; join it with a phone now"
t1=$SECONDS
while (( SECONDS - t1 < HOLD )); do
  sleep 15
  phones=$(/usr/sbin/iw dev wlan0 station dump | grep -c '^Station')
  joined=$(/usr/sbin/iw dev wlan0 station dump | sed -n 's/^[[:space:]]*connected time:[[:space:]]*//p' | paste -sd, -)
  log "  phones joined: $phones${joined:+ (connected for: $joined)}"
done

restore
log "saved networks back in range"
t2=$SECONDS
until [[ $(active) == "100 (connected)"* && $(active) != *" $HOTSPOT" ]] || (( SECONDS - t2 > 330 )); do sleep 2; done
back=$((SECONDS - t2))
if (( back <= 300 )); then log "PASS: rejoined a saved network ${back} s after it came back"
else
  log "FAIL: still not on a saved network after ${back} s (wlan0: $(active)); forcing it"
  nmcli con up uuid "${saved[0]}"
fi
log "done; wlan0: $(active | cut -d' ' -f1-2)"

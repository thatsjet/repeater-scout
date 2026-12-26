#!/usr/bin/env bash
# Installs Repeater Scout as a service on the Pi. Safe to run again.
# Run it on the Pi from the repo's pi/ folder:  sudo ./scout-install.sh
# It installs rtl_tcp and Repeater Scout as systemd services, lets the
# service's user power the Pi off at the end of a drive and set its time zone
# (a polkit rule), and writes a starter config file if there isn't one. Run
# sdr-gps-setup.sh first (rtl-sdr, gpsd, chrony).
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID -eq 0 ]] || { echo "Run it with sudo." >&2; exit 1; }
user=${SUDO_USER:?run it with sudo from your own account}
repo=$(cd .. && pwd)
home=$(getent passwd "$user" | cut -d: -f6)

DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-numpy rtl-sdr

for unit in rtl-tcp.service repeater-scout.service; do
  sed -e "s|@USER@|$user|g" -e "s|@REPO@|$repo|g" "$unit" > "/etc/systemd/system/$unit"
  chmod 644 "/etc/systemd/system/$unit"
done

# The drive-end shutdown and the time zone that follows the GPS both work as this user, without sudo.
cat > /etc/polkit-1/rules.d/50-repeater-scout.rules <<EOF
// Written by Repeater Scout's pi/scout-install.sh.
polkit.addRule(function(action, subject) {
  if (subject.user == "$user" &&
      (action.id == "org.freedesktop.timedate1.set-timezone" ||
       action.id == "org.freedesktop.login1.power-off" ||
       action.id == "org.freedesktop.login1.power-off-multiple-sessions" ||
       action.id == "org.freedesktop.login1.power-off-ignore-inhibit")) {
    return polkit.Result.YES;
  }
});
EOF
chmod 644 /etc/polkit-1/rules.d/50-repeater-scout.rules

config="$home/.config/repeater-scout/config.toml"
if [[ ! -e $config ]]; then
  install -d -o "$user" -g "$user" "$(dirname "$config")"
  install -o "$user" -g "$user" -m 644 config.example.toml "$config"
fi

systemctl daemon-reload
systemctl enable --now rtl-tcp.service repeater-scout.service
systemctl restart repeater-scout.service
echo "Repeater Scout is running: systemctl status repeater-scout; journalctl -u repeater-scout -f"
echo "Settings: $config"

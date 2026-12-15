#!/usr/bin/env bash
# Build guide step 3: SDR and GPS software, the TV-tuner driver blacklist,
# gpsd on the GPS dongle's stable path (and handed the dongle whenever it's
# plugged in), and chrony taking time from gpsd.
# Safe to run again.
#
# Run on the scout: sudo ./sdr-gps-setup.sh [/dev/serial/by-id/<your GPS>]
# With no argument it uses the one device under /dev/serial/by-id whose
# name contains "GPS", and stops if there isn't exactly one.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

gps=${1:-}
if [[ -z $gps ]]; then
  shopt -s nullglob nocaseglob
  matches=(/dev/serial/by-id/*gps*)
  shopt -u nullglob nocaseglob
  if (( ${#matches[@]} != 1 )); then
    echo "Found ${#matches[@]} GPS devices; pass the right one as an argument:" >&2
    ls -l /dev/serial/by-id/ >&2 || true
    exit 1
  fi
  gps=${matches[0]}
fi
if [[ ! -e $gps ]]; then
  echo "No such device: $gps" >&2
  exit 1
fi
echo "GPS: $gps"

# gpsd-tools (gpsmon) instead of gpsd-clients (cgps): the clients package
# pulls in GTK and matplotlib, over a hundred packages on a headless box.
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  rtl-sdr gpsd gpsd-tools chrony sox

# Keep the kernel's DVB-T driver off the dongle so librtlsdr owns it.
echo 'blacklist dvb_usb_rtl28xxu' > /etc/modprobe.d/blacklist-rtlsdr.conf
if lsmod | grep -q '^dvb_usb_rtl28xxu '; then
  if ! modprobe -r dvb_usb_rtl28xxu; then
    echo "Couldn't unload dvb_usb_rtl28xxu now; it stays off after the next reboot." >&2
  fi
fi
udevadm control --reload
udevadm trigger --subsystem-match=usb

cat > /etc/default/gpsd <<EOF
# Written by sdr-gps-setup.sh (repeater-scout build guide step 3).
DEVICES="$gps"
GPSD_OPTIONS="-n"
USBAUTO="false"
EOF

# gpsd drops a GPS that isn't plugged in when it starts, and USBAUTO=false
# keeps Debian's hotplug off every USB serial device, the radio's cable
# among them. So hand gpsd this one GPS each time it's plugged in. When
# gpsd already has it, the add changes nothing.
props=$(udevadm info -q property -n "$gps")
serial=$(sed -n 's/^ID_SERIAL=//p' <<<"$props")
iface=$(sed -n 's/^ID_USB_INTERFACE_NUM=//p' <<<"$props")
if [[ -z $serial ]]; then
  echo "udev gives no USB serial name for $gps, so it can't be picked up when plugged in." >&2
  exit 1
fi
cat > /etc/systemd/system/scout-gps-plugged.service <<EOF
# Written by sdr-gps-setup.sh (repeater-scout build guide step 3).
[Unit]
Description=Hand the GPS to gpsd when it's plugged in
Requires=gpsd.socket
After=gpsd.socket

[Service]
Type=oneshot
Environment=GPSD_SOCKET=/run/gpsd.sock
ExecStart=/usr/sbin/gpsdctl add $gps
EOF
cat > /etc/udev/rules.d/61-scout-gps.rules <<EOF
# Written by sdr-gps-setup.sh (repeater-scout build guide step 3).
ACTION=="add", SUBSYSTEM=="tty", ENV{ID_SERIAL}=="$serial", ENV{ID_USB_INTERFACE_NUM}=="$iface", TAG+="systemd", ENV{SYSTEMD_WANTS}+="scout-gps-plugged.service"
EOF
systemctl daemon-reload
udevadm control --reload

systemctl enable gpsd.socket gpsd.service
systemctl restart gpsd

refclock='refclock SHM 0 refid GPS precision 1e-1 delay 0.2'
if grep -qx 'confdir /etc/chrony/conf.d' /etc/chrony/chrony.conf; then
  mkdir -p /etc/chrony/conf.d
  echo "$refclock" > /etc/chrony/conf.d/gps.conf
elif ! grep -qxF "$refclock" /etc/chrony/chrony.conf; then
  echo "$refclock" >> /etc/chrony/chrony.conf
fi
systemctl restart chrony

echo
echo "Done. gpsd: $(systemctl is-active gpsd), chrony: $(systemctl is-active chrony)"

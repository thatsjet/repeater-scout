#!/usr/bin/env bash
# Wi-Fi fallback: installs the scout's own open hotspot, named
# scout, and the service that runs it whenever no saved Wi-Fi network
# is in range. Safe to run again. Run it on the Pi from the folder that holds
# scout-hotspot.nmconnection, wifi-fallback.sh and wifi-fallback.service:
#   sudo ./wifi-fallback-setup.sh
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID -eq 0 ]] || { echo "Run it with sudo." >&2; exit 1; }

# NetworkManager ignores a profile that other users can read.
install -m 0600 scout-hotspot.nmconnection /etc/NetworkManager/system-connections/
nmcli con load /etc/NetworkManager/system-connections/scout-hotspot.nmconnection

# At home the phone view is http://scout.local/, so the name must survive
# every start. On the road the phone uses http://10.42.0.1/ instead. As Wi-Fi
# comes up, the Pi's IPv6 address changes within a second of avahi claiming the
# name, and avahi can hear its own announcement of the old address echoed back,
# take it for another host's, and rename itself scout-2 (2 of 7 boots on the
# bench). So avahi runs on IPv4 alone and publishes no IPv6 addresses: the name
# carries one IPv4 address that doesn't change, and the phone reaches the scout
# over IPv4 anyway.
sed -i -E -e 's/^#?use-ipv6=.*/use-ipv6=no/' -e 's/^#?publish-aaaa-on-ipv4=.*/publish-aaaa-on-ipv4=no/' \
  /etc/avahi/avahi-daemon.conf
systemctl restart avahi-daemon

install -m 0755 wifi-fallback.sh /usr/local/sbin/
install -m 0644 wifi-fallback.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable wifi-fallback
systemctl restart wifi-fallback
echo "Wi-Fi fallback is running. Away from every saved network, join the open hotspot scout."

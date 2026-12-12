#!/usr/bin/env bash
# Build guide step 1, "Keep the NVMe from freezing": applies all four changes to a
# Pi 5 and reboots. Safe to run again. Run it on the Pi from the folder that holds
# nvme-io-watchdog.sh and nvme-io-watchdog.service:  sudo ./nvme-hardening.sh
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID -eq 0 ]] || { echo "Run it with sudo." >&2; exit 1; }

# 1. PCIe and NVMe power saving off. cmdline.txt is one line: add, never replace.
cmdline=/boot/firmware/cmdline.txt
for param in pcie_aspm=off nvme_core.default_ps_max_latency_us=0; do
  tr ' ' '\n' < "$cmdline" | grep -qx -- "$param" || sed -i "1 s/\$/ $param/" "$cmdline"
done

# 2. Persistent journal. Sorts after Pi OS's 40-rpi-volatile-storage.conf.
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=persistent\n' > /etc/systemd/journald.conf.d/90-persistent.conf

# 3. Hardware watchdog pinned. Sorts after Pi OS's 40-rpi-enable-watchdog.conf.
install -d /etc/systemd/system.conf.d
printf '[Manager]\nRuntimeWatchdogSec=1min\nRebootWatchdogSec=2min\n' > /etc/systemd/system.conf.d/90-watchdog.conf

# 4. NVMe I/O watchdog, enabled only if the drive passes one probe first.
install -m 0755 nvme-io-watchdog.sh /usr/local/sbin/
install -m 0644 nvme-io-watchdog.service /etc/systemd/system/
if ! /usr/local/sbin/nvme-io-watchdog.sh --selftest; then
  echo "The drive failed the self-test, so the I/O watchdog is not enabled. Changes 1 to 3 apply at the next reboot." >&2
  exit 1
fi
systemctl daemon-reload
systemctl enable --now nvme-io-watchdog

echo "All four changes are in. Rebooting to apply the kernel parameters."
reboot

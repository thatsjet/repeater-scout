#!/usr/bin/env bash
# nvme-io-watchdog: force-reboots the Pi when its NVMe drive stops answering.
#
# The Pi's hardware watchdog can't catch this failure. When an NVMe drive stalls
# on a Pi 5, the kernel stays alive and keeps feeding /dev/watchdog0 while
# everything that touches the disk freezes. This probe writes to the drive, so it
# sees the stall, and reboots. On the road that turns a scout that's dead until
# you pull over into a 2-minute gap in the log.
#
# The reboot path doesn't touch the disk: the probe runs under `timeout`, the
# reboot goes through sysrq, and logging goes to the journal socket.
set -uo pipefail

CANARY_DIR="${NVME_WD_DIR:-/var/lib/nvme-watchdog}"
CANARY="${CANARY_DIR}/canary"
REBOOTLOG="${CANARY_DIR}/reboots.log"
INTERVAL="${NVME_WD_INTERVAL:-30}"         # seconds between probes
TIMEOUT="${NVME_WD_TIMEOUT:-15}"           # a probe slower than this counts as stalled
THRESHOLD="${NVME_WD_THRESHOLD:-4}"        # consecutive stalls before a reboot
FLAP_WINDOW="${NVME_WD_FLAP_WINDOW:-3600}" # seconds
FLAP_MAX="${NVME_WD_FLAP_MAX:-3}"          # this many self-reboots in the window stops the rebooting

log() { echo "[nvme-io-watchdog] $*"; }

probe() {
  # One 4 KB write past the page cache, with a hard timeout. 0 means the drive answered.
  timeout -k 5 "$TIMEOUT" dd if=/dev/zero of="$CANARY" bs=4096 count=1 \
      oflag=direct conv=fsync status=none 2>/dev/null
}

# Boot-loop guard: if this has already rebooted the Pi FLAP_MAX times within
# FLAP_WINDOW, the drive recovers enough to boot and then stalls again. Rebooting
# every 2 minutes would be worse than one long stall, so keep probing and logging
# but stop rebooting.
armed_after_flap_check() {
  [[ -r "$REBOOTLOG" ]] || { echo 1; return; }
  local now="$EPOCHSECONDS" cnt=0 t
  while read -r t; do
    [[ "$t" =~ ^[0-9]+$ ]] || continue
    (( now - t <= FLAP_WINDOW )) && (( cnt++ ))
  done < "$REBOOTLOG"
  if (( cnt >= FLAP_MAX )); then echo 0; else echo 1; fi
}

emergency_reboot() {
  # The append lands in the page cache even when the drive is stalled; only the
  # flush can block, so the timeout wraps just the sync.
  echo "$EPOCHSECONDS" >> "$REBOOTLOG" 2>/dev/null || true
  timeout 5 sync -f "$REBOOTLOG" 2>/dev/null || true
  echo "nvme-io-watchdog: stall confirmed (${THRESHOLD} failed probes) at ${EPOCHSECONDS}, forcing reboot" > /dev/kmsg 2>/dev/null || true
  echo 1 > /proc/sys/kernel/sysrq      2>/dev/null || true
  echo w > /proc/sysrq-trigger         2>/dev/null || true   # dump blocked tasks to the kernel log
  sleep 1
  echo b > /proc/sysrq-trigger         2>/dev/null || true   # reboot now, without syncing
  sleep 3
  reboot -nf 2>/dev/null || true                             # in case sysrq is unavailable
}

mkdir -p "$CANARY_DIR" 2>/dev/null || true

# --selftest runs one probe and reports. It never reboots.
if [[ "${1:-}" == "--selftest" ]]; then
  if probe; then log "selftest: probe OK, the NVMe answered within ${TIMEOUT}s"; exit 0
  else          log "selftest: probe FAILED, a real run would count this toward the threshold"; exit 1; fi
fi

ARMED="$(armed_after_flap_check)"
if [[ "$ARMED" == "0" ]]; then
  log "BOOT-LOOP GUARD TRIPPED: ${FLAP_MAX} or more self-reboots in ${FLAP_WINDOW}s. Probing without rebooting. Check the drive."
fi
log "starting: interval=${INTERVAL}s timeout=${TIMEOUT}s threshold=${THRESHOLD} armed=${ARMED} canary=${CANARY}"

fails=0
while true; do
  if probe; then
    (( fails > 0 )) && log "recovered after ${fails} failed probe(s)"
    fails=0
  else
    fails=$(( fails + 1 ))
    log "probe FAILED (${fails}/${THRESHOLD}): a 4 KB NVMe write didn't finish within ${TIMEOUT}s"
    if (( fails >= THRESHOLD )); then
      if [[ "$ARMED" == "1" ]]; then
        emergency_reboot
      else
        log "boot-loop guard active: stall threshold reached, not rebooting"
        fails=0
      fi
    fi
  fi
  sleep "$INTERVAL"
done

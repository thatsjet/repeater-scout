# Power readings

Build guide [step 2](build-guide.md#step-2-power-from-the-jackery) readings, taken from the Jackery's output display. The Jackery is an Explorer 550: 550 Wh, about 470 Wh usable at the guide's 0.85 factor. Runtime is 470 Wh ÷ watts.

| Date | Setup | State | Jackery watts | Runtime |
|------|-------|-------|---------------|---------|
| 2026-12-12 | Pi 5 in the GeeekPi case, NVMe, Active Cooler; no USB devices | Idle | 3 W | about 155 h |
| 2026-12-12 | Same | Full CPU load (`stress-ng --cpu 4`) | 7 W | about 67 h |
| 2026-12-12 | Same | Halted (`sudo halt`) | 0 W, with the plug's LED and the Pi's red standby LED lit: below what the display shows | Limited by the Jackery's own self-discharge, not the Pi |

**On the road:** the SDR (about 1.5 W), GPS and head unit add an estimated 2 to 3 W, so expect about 5 to 10 W and 45 to 90 hours on a full charge. Replace this estimate with a reading once step 3's devices are attached.

# Repeater Scout build guide

This is the order to build Repeater Scout in, from parts on the bench to the first drive. It aims at the January drive in **collect mode** (SDR and GPS, no radio connected) and adds the radio afterward. Each step lists the parts it needs, how to wire them, and how you know it worked. ISC numbers point at the matching criteria in [`ISA.md`](../ISA.md). Part links and buying notes are in [`shopping-list.md`](shopping-list.md).

Two rules hold the whole way through. Nothing in this build transmits. And nothing taps the truck's wiring: power comes from the Jackery.

Written 2026-12-04, before most parts arrived. Steps marked **check** depend on something only the real part can confirm.

## The order at a glance

| Step | What | Parts it needs | Needed for January? |
|------|------|----------------|---------------------|
| [0](#step-0-measure-antenna-isolation-start-here) | Measure antenna isolation | NanoVNA, ID-5100, ID-52A, mag mount (all on hand) | Yes, if the ID-5100 or ID-52A rides in the truck |
| [1](#step-1-the-pi-on-the-bench) | The Pi on the bench | Pi 5, Active Cooler, SSD kit, any USB-C supply, red and black hookup wire | Yes |
| [2](#step-2-power-from-the-jackery) | Power from the Jackery | Fused plug, 5 V/5 A converter, Jackery | Yes |
| [3](#step-3-sdr-and-gps) | SDR and GPS | NESDR SMArt v5, limiter, USB extension, GPS dongle | Yes |
| [4](#step-4-voice-output-dropped) | Voice output (dropped) | | No |
| [5](#step-5-the-head-unit-on-the-bench) | The head unit on the bench | Pico 2 W, Pico Omnibus, Display Pack 2.0, arcade buttons, piezo buzzer, 10 ft cable | Yes |
| [6](#step-6-the-dash-power-button) | Dash power button | J2 leads from step 1, two-conductor wire, a button | Yes |
| [7](#step-7-install-in-the-truck) | Install in the truck | Everything above, the GeeekPi case, ferrites, flat pass-through | Yes |
| [8](#step-8-shakedown-drive) | Shakedown drive | | Yes |
| [9](#step-9-after-january-the-radio) | The radio over CI-V | CI-V cable, 3.5 mm stereo plug | No |

The CI-V cable is the only part on the shopping list the January drive doesn't need.

**While parts are on the way:**

- Do step 0. Everything it needs is already on hand, and its result decides whether the limiter is enough.
- Hold the G1 design review for the head unit (screen layout and button set). The head unit's firmware and enclosure both wait on it (ISC-40), and it needs no parts.

## Tools and small parts

These aren't on the shopping list:

- Soldering iron, solder and flux, plus a multimeter.
- A crimper with insulated butt splices, or solder and heat-shrink, for the 12 V leads.
- Hookup wire: 22 AWG stranded for the buttons, plus a two-conductor run (twisted pair is ideal) about as long as the head unit cable, for the dash power button.
- Red and black 22 AWG stranded wire for the J2 leads, and a 2-pin inline connector where they meet the dash run.
- One 2N3904 transistor and one 1 kΩ resistor for the buzzer, plus one more of each per button only if the button LEDs turn out too dim by day (step 5).
- A USB-A inline power meter, to prove the head unit stays under 1 W (ISC-46).
- Velcro, zip ties, and a strap for the Jackery.
- For step 1, a microSD card of 8 GB or more for the headless setup.
- For step 9 only, a solderable 3.5 mm stereo (TRS) plug.

## How it all connects

```mermaid
flowchart TB
    subgraph roof["Cab roof"]
        icomAnt["Icom antenna"]
        magMount["Dual-band mag mount"]
    end

    subgraph cab["Cab, out of sight"]
        jackery["Jackery<br/>12 V car port"]
        plug["Fused plug<br/>5 A fuse"]
        conv["12 V to 5 V/5 A<br/>converter"]
        pi["Raspberry Pi 5<br/>Active Cooler + SSD kit"]
        limiter["RF limiter"]
        sdr["NESDR SMArt v5"]
        gps["GPS dongle"]
    end

    subgraph dash["Dash"]
        head["Head unit<br/>Pico 2 W, screen, buttons, buzzer"]
        pwrBtn["Dash power button"]
    end

    radio["Icom ID-5100A<br/>SP2 jack"]

    icomAnt -.-|"as far apart as the roof allows (~8 ft)<br/>isolation of at least 20 dB, step 0"| magMount
    radio ---|"coax"| icomAnt
    magMount -->|"coax (SMA), flat door<br/>pass-through if needed"| limiter
    limiter --> sdr
    sdr -->|"6 in USB extension<br/>USB 2 port"| pi
    gps -->|"USB 2 port"| pi
    jackery --> plug --> conv
    conv -->|"USB-C power"| pi
    pi -->|"10 ft USB, USB 3 port"| head
    pwrBtn -->|"two wires to the J2 pads"| pi
    radio -.->|"step 9 only: CI-V cable,<br/>USB 3 port"| pi
```

Dashed lines are a measurement (the two antennas) or a connection that waits until step 9 (the CI-V cable). GitHub draws this diagram; a plain text viewer shows its source.

**USB ports on the Pi 5** (two black USB 2 ports, two blue USB 3 ports):

| Port | Device | Why |
|------|--------|-----|
| USB 2 (black) | NESDR, on the 6 in extension | Keeps the dongle away from the Pi's own noise |
| USB 2 (black) | GPS dongle | |
| USB 3 (blue) | Head unit | |
| USB 3 (blue) | CI-V cable, from step 9 | |

None of these devices is USB 3, so nothing runs at USB 3 speed. That matters because USB 3 traffic is a known noise source for GPS and SDR reception.

The Pi's 40-pin GPIO header carries nothing. The SSD kit's stacking header passes it through for later.

---

## Step 0: Measure antenna isolation (start here)

This step comes first because everything it needs is on hand, and its result can change what you buy. It's ISC-33. Each transmitter needs a passing measurement before any drive with it in the truck: the ID-5100 (connected or not) and the ID-52A handheld. If the ID-52A comes on the January drive, this gates January too.

**Why:** the roof antenna picks up whatever a transmitter's antenna fails to isolate from it. The limiter protects the SDR, but it has a maximum input of its own: the Mini-Circuits VLM-33-S+ is rated for 2 W (+33 dBm). The pass mark keeps 6 dB of margin under that, so the power at the SDR end must be +27 dBm or less, **at both 146 and 446 MHz**:

| Transmitter | Max output | Isolation needed |
|-------------|------------|------------------|
| ID-5100 | 50 W (+47 dBm) | at least 20 dB |
| ID-52A | 5 W (+37 dBm) | at least 10 dB |

These numbers assume the +33 dBm rating, which came from search results: check it on the datasheet when the limiter arrives. A cheap +20 dBm limiter would need 13 dB more isolation, 33 dB and 23 dB.

Don't plan on shutting the scout down to transmit. The limiter needs no power, and the RF reaches it and the SDR whether the Pi is on or off. Leave it running: ISC-56 marks the seconds your transmission clips the SDR as blinded.

1. Put the mag mount where it will ride: on the cab roof, as far from the ID-5100's antenna as the roof allows. Mark the spot with painter's tape. Moving it later changes the isolation, so measure again if you move it.
2. Turn both radios off. Disconnect the ID-5100's antenna coax from the radio, and unscrew the ID-52A's antenna. Never transmit while the NanoVNA is attached to any antenna.
3. Calibrate the NanoVNA with the two test leads you'll use: full SOLT calibration, with the through standard joining the two lead ends. Do one sweep of 144–148 MHz and one of 440–450 MHz. Two narrow sweeps read more cleanly than one wide one.
4. Connect port 2 (CH1) to the roof antenna's coax, at the end that will plug into the limiter. It stays there for both radios.
5. **ID-5100:** connect port 1 (CH0) to its antenna coax, at the end that plugs into the radio, using whatever adapter gets it to SMA. Measuring at those ends counts both coax runs, which is the real path.
6. **ID-52A:** screw its antenna onto port 1's test lead (if both ends are male, an SMA female-to-female barrel joins them). Hold it upright where the radio sits when you transmit, for example in hand at the driver's seat. Measure every spot you'll transmit from; the worst one counts. The bare antenna lacks the radio's body and your hand, so the reading is approximate, which is part of what the 6 dB margin is for.
7. Read S21 (LOGMAG) at 146 MHz and at 446 MHz. Isolation is the S21 reading with its minus sign dropped: S21 of −31 dB means 31 dB of isolation.
8. Record the readings in `docs/rf-isolation.md` with this table:

   | Date | Transmitter and spot | Roof antenna position | S21 at 146 MHz | S21 at 446 MHz | Power at the SDR end (max output − isolation) | Pass (≤ +27 dBm)? |
   |------|----------------------|-----------------------|----------------|----------------|-----------------------------------------------|-------------------|

**If it fails:** first try the far front corner of the roof and measure again. If the ID-5100 still fails, the ISA's options are a higher-power limiter or a coax relay that disconnects the SDR whenever it transmits. A relay can't help with the ID-52A, because nothing tells the Pi when it keys, so its options are a higher-power limiter or leaving it home. Whichever you choose, the SDR doesn't ride on the roof antenna with a transmitter aboard until that transmitter's measurement passes.

**Done when:** both readings pass and are recorded for each transmitter that will ride along (ISC-33).

## Step 1: The Pi on the bench

**Parts:** Pi 5, Active Cooler, M.2 HAT+ (with its 16 mm stacking header, spacers and ribbon), a 2230 or 2242 NVMe drive, a red and a black lead, and any USB-C supply for now.

**No case on the bench.** The bench build doesn't need one. The Pi goes in its GeeekPi metal case before the truck install ([step 7](#the-pi-case)). The Active Cooler sits under the HAT+ and does all the cooling, which is also why the official case wouldn't have helped: Raspberry Pi's documentation says the full-size M.2 HAT+ fits it only with the lid and the case fan removed.

**Assembly order:**

1. **Solder the J2 leads now, while the board is bare.** J2 is the pair of pads between the RTC battery connector and the board edge. Shorting them briefly does exactly what the onboard power button does. Solder a red lead to one pad and a black lead to the other, directly, with no header: a header's connector doesn't fit under the M.2 HAT+. Either way round works, because J2 is only a switch. Run the leads flat along the board and out from under the HAT+, clear of the Active Cooler, and leave them long enough to reach outside the case.
2. **Fit the Active Cooler.** Peel the film off the thermal pads, push its two pins into the mounting holes, and plug its cable into the FAN connector.
3. **Fit the stacking header.** Press the 16 mm stacking header onto the GPIO pins until every pin is seated. It can face either way.
4. **Connect the ribbon at the Pi end.** Lift the latch on the Pi's PCIe connector from both sides, insert the ribbon with its metal contacts facing the USB ports, and press the latch down evenly.
5. **Fit the spacers and the SSD.** Screw the spacers on, put the SSD into the HAT+'s M.2 slot, and secure it with its screw.
6. **Fit the HAT+.** Seat it on the stacking header, insert the ribbon into its connector with the copper contacts facing up, and close that latch.
7. Stand the stack on wood, cardboard or a silicone mat. Not a metal bench, and not an anti-static bag: the silver kind conducts.

**Bench power:** any USB-C supply that gives 5 V at 3 A or more is fine for now. On a 3 A supply the Pi limits USB devices to 600 mA in total, which doesn't matter until step 3.

**Install the OS, headless.** No monitor or keyboard: the OS goes onto a microSD card first, and then gets copied to the NVMe over SSH. (With Ethernet, a keyboard and a monitor, a network install writes straight to the NVMe instead: boot with no card and hold Shift. Then pick up at step 8 below.)

On the Mac:

1. Install Raspberry Pi Imager (`brew install --cask raspberry-pi-imager`). Choose **Raspberry Pi 5**, **Raspberry Pi OS Lite (64-bit)** and the microSD card.
2. In the customization screen, set the hostname (`scout`), your username and password, the home Wi-Fi (country US) and the time zone. Turn on SSH with public-key authentication only, paste your public key (`cat ~/.ssh/id_ed25519.pub`), and write the card.

On the Pi, over SSH:

3. Put the card in and power up. Give it about 2 minutes, because the first boot reboots once. Then `ssh <you>@scout.local`.
4. Update the system and the bootloader:

   ```bash
   sudo apt update && sudo apt full-upgrade -y
   sudo rpi-eeprom-update -a
   sudo reboot
   ```

5. Check that `lsblk` lists `nvme0n1`. If it doesn't, reseat the ribbon at both ends.
6. Copy the running system to the NVMe with Jeff Geerling's fork of rpi-clone (the original is unmaintained and doesn't handle NVMe):

   ```bash
   sudo apt install -y git
   git clone https://github.com/geerlingguy/rpi-clone.git
   sudo cp rpi-clone/rpi-clone rpi-clone/rpi-clone-setup /usr/local/sbin/
   sudo rpi-clone nvme0n1
   ```

   Answer `yes`, press Enter to skip the label, and press Enter again when it asks to unmount. The copy keeps everything from step 2, Wi-Fi and SSH key included.
7. **Check the copy before you pull the card.** `lsblk -o NAME,PARTUUID` must show `nvme0n1p1` and `nvme0n1p2`. A drive with no partitions means the clone didn't run, and a Pi booted without the card would find nothing to start. Then confirm that the copy's boot files point at the drive:

   ```bash
   sudo mkdir -p /mnt/nb /mnt/nr && sudo mount -o ro /dev/nvme0n1p1 /mnt/nb && sudo mount -o ro /dev/nvme0n1p2 /mnt/nr && grep -o 'root=[^ ]*' /mnt/nb/cmdline.txt && grep -v '^#' /mnt/nr/etc/fstab; sudo umount /mnt/nb /mnt/nr
   ```

   Every `PARTUUID` it prints should match the `nvme0n1` IDs from `lsblk`, not the card's.
8. Run `sudo rpi-eeprom-config --edit`, keep the existing lines, and set these two (change `BOOT_ORDER` in place rather than adding a second one):

   ```ini
   BOOT_ORDER=0xf416
   POWER_OFF_ON_HALT=1
   ```

   `0xf416` is read right to left: NVMe first, then the SD card, then USB. `POWER_OFF_ON_HALT=1` lets a halted Pi drop to about 0.01 W, and the power button (or J2) still boots it. `PSU_MAX_CURRENT` waits for step 2. The Pi writes the new settings to its boot chip during the next boot, so that boot is a little slower. If the editor fails with "Error opening terminal", the Pi doesn't know your Mac terminal's type: run `sudo TERM=xterm-256color rpi-eeprom-config --edit` instead.
9. Run `sudo halt`, unplug the power, take the card out, and power up. SSH in again; the host key doesn't change.

**The status LED is your only view without a screen.** Green flickers only with SD card activity, so it stays solid green on the NVMe, which is normal. If the Pi doesn't come back on the network, put the card back in and power-cycle. It boots from the card when the NVMe has nothing bootable, and step 7's checks show what went wrong.

**Stop a bump on the power button from shutting the Pi down.** On Raspberry Pi OS Lite a single press shuts it down, and J2 behaves the same way. Shutdown belongs to the head unit's 3-second long-press instead (ISC-37, ISC-38). A drop-in file survives system updates that replace `logind.conf`:

```bash
sudo mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandlePowerKey=ignore\n' | sudo tee /etc/systemd/logind.conf.d/power-key.conf
sudo reboot
```

Booting a halted Pi happens in the power chip, not in Linux, so the button still boots it.

**Keep the NVMe from freezing.** A Pi 5 can lock up when an NVMe drive with no onboard memory drops into deep power saving, and most 2230 drives (this build's Micron 2550 included) have none. These four changes come from a Pi 5 server that froze this way; the fourth was added after it froze once more with the first three in place:

1. **PCIe and NVMe power saving off** (`pcie_aspm=off nvme_core.default_ps_max_latency_us=0` added to `cmdline.txt`). It costs about 0.3 to 0.5 W.
2. **A journal that survives reboots,** so a crash leaves a record. Pi OS keeps the journal in RAM (`40-rpi-volatile-storage.conf`), and creating `/var/log/journal` doesn't change that. A drop-in that sorts after that file does.
3. **The hardware watchdog pinned on,** which reboots a hung kernel. Pi OS already turns it on with a 1-minute timeout (`40-rpi-enable-watchdog.conf`); the pin keeps it on if an update drops that file.
4. **The NVMe I/O watchdog** ([`pi/nvme-io-watchdog.sh`](../pi/nvme-io-watchdog.sh)). The hardware watchdog misses a stalled drive, because the kernel keeps running while everything on the disk freezes. This writes 4 KB to the drive every 30 s and reboots after 4 failures in a row, about 2 minutes. After 3 of its own reboots in an hour it stops rebooting and only logs.

[`pi/nvme-hardening.sh`](../pi/nvme-hardening.sh) makes all four changes and reboots, and it's safe to run again. It enables the I/O watchdog only if the drive passes one probe first. From the repo on the Mac:

```bash
scp pi/nvme-hardening.sh pi/nvme-io-watchdog.sh pi/nvme-io-watchdog.service <you>@scout.local:
ssh -t <you>@scout.local sudo ./nvme-hardening.sh
```

Leave the PCIe link at its default Gen 2 speed: don't add `dtparam=pciex1_gen=3`.

**Give it its own hotspot away from home.** Away from every Wi-Fi network saved on the Pi, the Pi runs an open hotspot named `scout`, with no password, so your phone can reach it on the road. [`pi/wifi-fallback.sh`](../pi/wifi-fallback.sh) checks every 15 s. If the Pi has been off a saved network for two checks in a row, it starts the hotspot. While the hotspot runs, it scans every 2 minutes and rejoins a saved network as soon as one is in range. Phones joined to the hotspot stay connected through the scan. From the repo on the Mac:

```bash
scp pi/wifi-fallback-setup.sh pi/wifi-fallback.sh pi/wifi-fallback.service pi/scout-hotspot.nmconnection <you>@scout.local:
ssh -t <you>@scout.local sudo ./wifi-fallback-setup.sh
```

[`pi/wifi-fallback-test.sh`](../pi/wifi-fallback-test.sh) tests it. It makes your saved networks look out of range and times the hotspot. Then it brings them back and times the rejoin. SSH drops for the whole test, so run it detached, join `scout` with your phone when it appears, and afterward read `wifi-fallback-test.log` in your home folder:

```bash
scp pi/wifi-fallback-test.sh <you>@scout.local:
ssh -t <you>@scout.local sudo systemd-run --unit=wifi-test --collect /home/<you>/wifi-fallback-test.sh
```

Run it again with `boot` added after the script's path to test a reboot with no saved network in range. Your saved networks come back 4 minutes after the Pi boots.

The setup script also keeps the Pi's name, scout.local, from changing. With IPv6 on, avahi, which answers for the name, sometimes renamed the Pi scout-2.local as Wi-Fi came up, and the phone's http://scout.local bookmark stopped working, so it runs on IPv4 alone. [`tools/name-reboot-test.sh`](../tools/name-reboot-test.sh) checks it. It reboots the Pi 10 times from the Mac and reads the name after each boot. Give it the Pi's IP address, since a renamed Pi has no scout.local:

```bash
tools/name-reboot-test.sh <you>@<the Pi's IP address>
```

**Done when:**

- `findmnt -no SOURCE /` shows `/dev/nvme0n1p2` (ISC-34).
- `sudo rpi-eeprom-config` shows `BOOT_ORDER=0xf416` and `POWER_OFF_ON_HALT=1` (ISC-44).
- A brief press of the onboard power button on a running Pi does nothing (ISC-38).
- After `sudo halt`, a press boots it again, and so does briefly touching the two J2 leads together.
- `cat /sys/module/nvme_core/parameters/default_ps_max_latency_us` prints `0`, and `cat /proc/cmdline` includes `pcie_aspm=off`.
- After one more reboot, `journalctl --list-boots` lists the boot before it.
- `systemctl show -p RuntimeWatchdogUSec` shows `1min`.
- `systemctl is-active nvme-io-watchdog` prints `active`, and `journalctl -u nvme-io-watchdog -b` shows `armed=1`.
- `wifi-fallback-test.log` shows `ISC-58 PASS` and `ISC-59 PASS`. After the `boot` run, `journalctl -b -o short-monotonic -u wifi-fallback` shows "starting the hotspot" under 50 s, and the Pi is back on your home network within 3 minutes of the 4-minute mark.

## Step 2: Power from the Jackery

**Parts:** the fused 12 V plug, the PlusRoc 12 V to 5 V/5 A converter, and the Jackery.

![A fused 12 V plug in the Jackery's car port, spliced under heat-shrink to the PlusRoc converter, which feeds the Pi over USB-C](photos/power-from-jackery.jpg)

*The finished power chain: the fused plug, the splices under heat-shrink, the converter, and USB-C into the Pi.*

```
Jackery 12 V car port
   |
fused plug (swap in a 5 A fuse) ---- + lead ---- splice ---- converter IN +
                                 \-- - lead ---- splice ---- converter IN -
                                                             converter USB-C ---> Pi 5 power input
```

1. **Swap the plug's 15 A fuse for a 5 A fuse of the same type.** The converter only draws about 2.5 to 3 A at 12 V.
2. **Find the + lead with the multimeter.** Plug it into the Jackery, turn the car port on, and measure. Don't trust the wire colors. The plug's center pin is +.
3. **Join the plug's leads to the converter's input,** + to + and − to −. Use crimped butt splices or solder, cover each joint with heat-shrink, and add strain relief: a truck vibrates for hours.
4. **Plug the converter into the Pi and boot.** Check the supply:

   ```bash
   vcgencmd pmic_read_adc EXT5V_V   # expect about 5.0-5.2 V
   vcgencmd get_throttled           # 0x0 means no undervoltage so far
   ```

5. **Tell the Pi the supply can deliver 5 A.** The converter doesn't negotiate USB-C PD, so without this the Pi holds USB devices to 600 mA. Run `sudo rpi-eeprom-config --edit`, add `PSU_MAX_CURRENT=5000`, and reboot. Only do this on the real 5 A converter, never on a 3 A bench supply.
6. **Load test.** Install a stress tool with `sudo apt install stress-ng`. Run `stress-ng --cpu 4 --timeout 20m` while watching `vcgencmd measure_temp` and `vcgencmd get_throttled`. Afterward `get_throttled` should still read `0x0`.
7. **Read the Jackery's output display.** Note the watts while idle, under load, and after `sudo halt`, when it should read close to zero. Also check that the car port doesn't switch itself off under the light load. Runtime is roughly the Jackery's watt-hours × 0.85 ÷ the running watts.

**Done when:**

- `get_throttled` is `0x0` after the load test.
- The halted draw reads close to zero.
- The watts are written down in [`docs/power.md`](power.md) (ISC-44).

## Step 3: SDR and GPS

**Parts:** NESDR SMArt v5, the Mini-Circuits VLM-33-S+ limiter, 6 in USB extension, GPS dongle, and the mag mount, set on a metal sheet near a window for now.

**The RF chain:** antenna coax → limiter → the SDR's SMA input. The VLM-33-S+'s female end faces the antenna and its male end screws straight onto the SDR, so it needs no jumper. Finger-tight is enough for SMA.

![A clear RF limiter lying between the two male SMA plugs it connects, with the NESDR receiver behind it](photos/rf-limiter.jpg)

*The first limiter, which had two female ends and failed its bench test: it passed signal one way round only. Compare the signal with and without yours before you trust it.*

**Software.** [`pi/sdr-gps-setup.sh`](../pi/sdr-gps-setup.sh) does the setup, and it's safe to run again:

- It installs rtl-sdr, gpsd, gpsd-tools (which has `cgps`), chrony and sox. It skips gpsd-clients, which would pull in about 130 desktop packages.
- It blocks the TV-tuner driver that would otherwise claim the SDR.
- It points gpsd at the GPS dongle's stable name under `/dev/serial/by-id/`, not `/dev/ttyACM0`. The head unit and the CI-V cable are serial devices too, and their numbers can swap between boots.
- It hands that GPS to gpsd each time it's plugged in. On its own, gpsd drops a GPS that isn't plugged in when it starts, and Debian's automatic pickup stays off so gpsd never takes the head unit or the CI-V cable.
- It has chrony take the time from gpsd, since there's no internet on the road. The setting goes in `/etc/chrony/conf.d/gps.conf`.

With the SDR and GPS plugged in, run this from the repo on the Mac:

```bash
scp pi/sdr-gps-setup.sh <you>@scout.local:
ssh -t <you>@scout.local sudo ./sdr-gps-setup.sh
ssh <you>@scout.local rtl_test -t
```

The script uses the one device under `/dev/serial/by-id/` whose name contains "GPS". If it finds none, or more than one, it stops; run it again with the path, `sudo ./sdr-gps-setup.sh /dev/serial/by-id/<your GPS>`.

`rtl_test -t` should find the dongle and name its R820T tuner. Its "PLL not locked" and "No E4000 tuner found" lines are normal for this tuner. The TV-tuner driver can stay loaded until the next reboot, which is fine: the SDR software detaches it when it opens the dongle.

**Checks:**

1. **Frequency accuracy.** Run `rtl_test -p` for about 10 minutes. With the 0.5 ppm TCXO the reading should settle near 0; the reference build settled at 0 to −1 ppm. Record it.
2. **Hear something that's always on.** NOAA Weather Radio broadcasts continuously on one of 162.400 to 162.550 MHz. Save 30 seconds to a file and play it on the Mac with `afplay`:

   ```bash
   rtl_fm -f 162.55M -M fm -s 24k -g 20 | sox -t raw -r 24000 -e signed -b 16 -c 1 - wx.wav trim 0 30
   ```

   Indoors, gain 40 and up overloads the SDR with FM broadcast stations, so start at 20 and go no higher than 30. If the recording is still garbled, take the limiter out and try again. The reference build's first limiter was faulty: one way round it cut signals by 29 to 44 dB, by a different amount each time it was reconnected.
3. **See the 2 m band.** This sweep logs carriers across the 2 m band:

   ```bash
   rtl_power -f 144M:148M:10k -g 20 -i 10 -e 2m survey.csv
   ```

   Local repeaters show up as peaks. Evenly spaced peaks about 0.5 MHz apart are the SDR's own spurs, not repeaters.

**GPS fix:** run `cgps -s` on the scout. A cold start can take a few minutes near a window, and indoors away from one it may never get a fix. Once it has one, `chronyc sources` lists `GPS`.

**Run Repeater Scout as a service.** Set up a route first ([data-setup.md](data-setup.md)). Then, on the Pi:

```bash
cd ~/repeater-scout/pi
sudo ./scout-install.sh
```

It installs two services that start at boot. `rtl-tcp` runs the SDR, and `repeater-scout` is Repeater Scout itself, in collect mode until the radio's CI-V cable is set in `~/.config/repeater-scout/config.toml`. [software.md](software.md) explains the pieces.

While `rtl-tcp` runs, it holds the SDR, so the checks above can't use it. Run `sudo systemctl stop rtl-tcp repeater-scout` first, and `sudo systemctl start rtl-tcp repeater-scout` after.

To watch it work with no hardware, run `python3 tools/demo_drive.py` and open `http://scout.local:8080/` on your phone. It drives a simulated truck along your route with its own log.

**Done when:**

- `rtl_test` is clean.
- The weather recording is intelligible.
- `cgps` shows a 3D fix.
- `chronyc sources` lists GPS (supports ISC-12, ISC-13, ISC-20).
- `systemctl is-active repeater-scout` prints `active`, and with the SDR and GPS plugged in, `journalctl -u repeater-scout` shows no "SDR unavailable" after the first minute.

## Step 4: Voice output (dropped)

Dropped 2026-12-11. Music and audiobooks in the cab drown out a voice, so Repeater Scout doesn't speak. Every alert is a buzzer pattern from the head unit, followed by a glance at its screen ([step 5](#step-5-the-head-unit-on-the-bench)). There's no speaker to buy or set up.

## Step 5: The head unit on the bench

**Parts:** Pico 2 W (headers pre-soldered), Pimoroni Pico Omnibus, Pimoroni Display Pack 2.0, arcade buttons, the piezo buzzer with one 2N3904 and one 1 kΩ resistor, the 10 ft USB-A to micro-USB data cable and the USB power meter.

**Firmware for bench testing.** Pimoroni's MicroPython release v1.29.0-2 (2026-08-31) has a Pico 2 W build, `pico2_w-v1.29.0-2-pimoroni-micropython.uf2`, which matches the board (its onboard LED is wired through the wireless chip). The wireless chip stays off: the head unit talks to the Pi over USB only. The build is on the [pimoroni-pico releases page](https://github.com/pimoroni/pimoroni-pico/releases). To flash it:

1. Hold BOOTSEL while you plug the Pico 2 W into the Mac (your USB-C to micro-USB cable fits here).
2. Drag the `.uf2` onto the `RP2350` drive.

**Screen first.** Plug the Pico into the Omnibus's female headers and the Display Pack onto one of its two male landing areas. Match the USB end printed on each board: a pack plugged in backwards puts power on the wrong pins. Then run Pimoroni's `button_test.py` from their `micropython/examples/pico_display` folder with the display type set to `DISPLAY_PICO_DISPLAY_2`, using Thonny or `mpremote run`. The screen should draw, and the pack's four small buttons should respond.

**Pins.** These assignments come from Pimoroni's driver source:

| Used by the Display Pack 2.0 | GPIO |
|------------------------------|------|
| Small buttons A, B, X, Y | GP12, GP13, GP14, GP15 |
| RGB LED | GP6, GP7, GP8 |
| Screen (SPI0): DC, CS, SCK, MOSI, backlight | GP16, GP17, GP18, GP19, GP20 |

Everything else is free. This plan has room for six arcade buttons:

| Arcade button | Switch to | LED + to |
|---------------|-----------|----------|
| 1 | GP0 (pin 1) | GP9 (pin 12) |
| 2 | GP1 (pin 2) | GP10 (pin 14) |
| 3 | GP2 (pin 4) | GP11 (pin 15) |
| 4 | GP3 (pin 5) | GP21 (pin 27) |
| 5 | GP4 (pin 6) | GP22 (pin 29) |
| 6 | GP5 (pin 7) | GP26 (pin 31) |
| Ground (switches and LED −) | GND (pins 3, 8, 38) | |
| 5 V, buzzer and full-brightness option | VBUS (pin 40) | |
| Buzzer transistor's base, through 1 kΩ | GP27 (pin 32) | |

GP28 stays spare. The G1 design pack sets the real button count and what each one does.

**Wiring the switches.** Each arcade button has four terminals: two for the switch and two for the LED. Wire one switch terminal to its GPIO and the other to GND. Firmware turns on the internal **pull-up**, so a press reads low. Use pull-ups, not pull-downs, because the RP2350 has a known erratum (E9) with its internal pull-downs.

**Getting wires to the pins.** The Display Pack covers the pins it plugs onto, so the button and buzzer wires go on the Omnibus's other landing area, with female jumper wires and no soldering. Its male headers are mirrored, so go by the GP labels printed beside them, not by the Pico's pin numbers in the table above. Every pin there is shared with the Display Pack, so use only the GPIOs in the table. Jumper wires can shake loose in a truck: once everything works on the bench, fix them in place (a dab of hot glue, for example) before the enclosure closes. The Omnibus is about 94 × 52 × 12 mm, so design the enclosure around it.

**Button LEDs.** The buttons are the clear Adafruit 3491. Each has two LEDs in parallel, and each LED has its own resistor built in. That means a Pico pin can drive them directly: about 2 mA at 3.3 V.

```
GPIO (e.g. GP9) ---- LED +   (check the + mark on the button; an LED only lights one way round)
GND ---------------- LED -
```

On the back of the button, hold it so the maker's name on the grey switch reads upright. The two contacts above the name are the switch. The two below it are the LED: − on the left, + on the right, as the marks on the switch body show.

PWM on that GPIO dims the LED at night. Six lit buttons add only about 40 mW.

**Full-brightness option.** At 3.3 V the LEDs are dimmer than their 5 V rating (10 mA), and they may wash out in direct sun. If they do, power each LED from VBUS and switch it with a transistor. The same circuit is required for the red and yellow buttons, whose LEDs are in series and won't light at 3.3 V.

```
VBUS (pin 40) ------------------- LED +
                                  LED - ----------- C  \
GPIO (e.g. GP9) ---[ 1 kΩ ]---------------------- B   > 2N3904 (flat face toward you, legs down: E B C)
GND -------------------------------------------- E  /
```

At 5 V each LED draws about 10 mA, so six lit buttons use about 0.3 W of the head unit's 1 W budget.

**The buzzer.** It's how every alert reaches you over music; the screen then says what the alert was. Run it from 5 V through a transistor, so it's louder than 3.3 V allows and the Pico pin carries only a couple of milliamps:

```
VBUS (pin 40) ------------------- buzzer +
                                  buzzer - -------- C  \
GP27 (pin 32) ---[ 1 kΩ ]------------------------ B   > 2N3904 (flat face toward you, legs down: E B C)
GND -------------------------------------------- E  /
```

Drive GP27 high for a second to learn which kind you have. A steady tone means it's **active**: firmware switches it on and off, so its patterns are rhythms. A click means it's **passive**: firmware plays a PWM tone near its rated frequency (often 2 to 4 kHz), so its patterns can also change pitch. Either kind works, and it only draws power while it sounds. The G1 design pack sets the patterns (ISC-40).

**Connect it to the Pi.** Plug the 10 ft cable into a blue port. `ls /dev/serial/by-id/` should show a MicroPython device. Put the USB power meter inline and read the draw with the backlight full and any LEDs lit.

**Stop here until G1 is approved:** no screen-layout or button-behavior firmware, and no enclosure design (ISC-40). A pin test is fine.

**Done when:**

- Every arcade button reads in a test script.
- The screen draws.
- A test pattern from the buzzer is clearly heard over music playing at your usual volume.
- The draw is under 1 W (ISC-45, ISC-46).

## Step 6: The dash power button

**Parts:** the red and black J2 leads from step 1, a 2-pin inline connector, two-conductor wire to the dash, and a momentary, normally-open button.

```
J2 red lead ---- connector ---- wire ---- button ---- wire ---- connector ---- J2 black lead
```

Put the connector just outside the Pi's case, so the Pi unplugs from the dash run when it comes out of the truck. It carries only a signal, no power. Twist the pair and clip a ferrite onto it near the Pi. The G1 design pack decides where the button sits: in the head unit enclosure or on its own.

**Behavior:**

- A brief press on a halted Pi boots it.
- A brief press on a running Pi does nothing, because of `HandlePowerKey=ignore` from step 1.
- Holding it down forces a hard power-off. That's for a hung Pi only, because it skips the clean shutdown.

**Done when:**

- `sudo halt`, then a press, boots the Pi (ISC-43).
- Short presses on a running Pi don't shut it down (ISC-38).

## Step 7: Install in the truck

### The Pi case

The Pi goes in the GeeekPi metal case ([shopping list](shopping-list.md#pi-storage-and-power)). Its listing names the Active Cooler and GeeekPi's own M.2 boards, which sit on top of the Pi the same way the M.2 HAT+ does, but not the official HAT+ itself. Check the fit when you close it up:

- The lid closes over the HAT+ and SSD without pressing on them, and nothing on the HAT+ touches the metal.
- The Active Cooler's fan has clear air from the case vents.
- The J2 leads leave through an opening without being pinched by the lid.

The metal works both ways. It keeps the Pi's own noise away from the SDR, but it also weakens the Pi's Wi-Fi, which the phone view uses (checked below).

**Placement:**

- **Jackery:** on the floor or back seat, **strapped down**. A loose battery is a projectile in a hard stop.
- **Pi:** in its case, out of the sun, under or behind a seat, with the case vents unobstructed. Fix it with Velcro to something that doesn't move.
- **SDR:** on its USB extension, a foot or more from the Pi, with the limiter on its input.
- **Roof antenna:** exactly where step 0 measured it, on the tape mark.
- **Coax entry:** through the door seal. If the seal pinches the cable, use the flat SMA pass-through. Pinched coax crushes its dielectric and loses signal.
- **Head unit:** on the dash, where you can reach it without leaning and read it with a glance. Keep it out of the airbag zones: the passenger dash panel, the steering wheel hub and the pillars. It also shouldn't block any of your view.
- **Cables:** route them along the floor and trim, never across a pillar's curtain-airbag seam, and away from the pedals.
- **Ferrites:** clip one at each end of the SDR's USB extension, one on the converter's 5 V lead near the Pi, one on the head unit cable at the Pi, and one on the J2 pair. Also clip two or three, side by side, on the Icom's antenna coax just behind the radio. They choke RF riding on the outside of the coax's shield, which is strongest there and can knock USB devices off the bus when you transmit.

**Interference check, with the Icom aboard:** tune the Icom to a weak repeater or an empty channel. Listen while the Pi boots and runs, then shut the Pi down. New noise that comes and goes with the Pi means it needs more ferrites or more distance.

**Done when:**

- The Pi runs from the Jackery in the truck.
- In its case, on the Jackery, 30 minutes of `stress-ng --cpu 4` (`sudo apt install stress-ng`) leaves `vcgencmd get_throttled` at `throttled=0x0`: no throttling and no undervoltage (ISC-57).
- The SDR, GPS and head unit all show up.
- With the case closed, your phone joins the Pi's Wi-Fi hotspot from the driver's seat.
- With the truck running and your music at its usual volume, you hear the buzzer.
- If the Icom is aboard, step 0 has passed.

## Step 8: Shakedown drive

Do this before January, even before Repeater Scout's own software exists. It proves the hardware and records real data for the replay tests (ISC-53, ISC-56).

1. **Start logging before you pull out:**

   ```bash
   gpspipe -r > track.nmea &
   rtl_power -f 144M:148M:10k -g 30 -i 10 drive-2m.csv &
   ```

2. **Drive a 30 to 60 minute loop that includes highway.** On a stretch you know, record 10 minutes of raw I/Q for test fixtures. That's about 2.9 GB. One dongle can't sweep and record at once, so stop the sweep first, then restart it after the recording:

   ```bash
   pkill rtl_power
   rtl_sdr -f 146.25M -s 2.4M -g 30 -n 1440000000 capture-2m.u8
   ```

   Centered on 146.25 MHz, one capture covers 145.05 to 147.45 MHz, which is the whole 2 m repeater output segment (ISC-20).

3. **Afterward, check:**

   - `vcgencmd get_throttled` reads `0x0`.
   - `dmesg` shows no USB disconnects.
   - The GPS track has no gaps.
   - The 2 m log shows repeater carriers along the route.

**When the software exists**, the January readiness test is ISC-51: a full drive session with the CI-V cable unplugged that completes with a full observation log. Also run ISC-25, a session with networking off.

**Done when:** the loop finishes with no throttling, no USB dropouts and a continuous GPS track.

## Step 9: After January: the radio

This step needs the CI-V cable and a 3.5 mm stereo (TRS) plug.

**The SP2 jack needs a stereo plug, wired a particular way.** On the ID-5100A's main unit, SP2's **ring** carries CI-V data (half duplex), its **sleeve** is ground, and its **tip** carries speaker audio. That's the ISA's constraint, and it matches the community reports in the [Digirig forum thread](https://forum.digirig.net/t/cables-for-icom-id-5100/441) and a [Hamlib discussion](https://sourceforge.net/p/hamlib/discussion/134214/thread/eb8f4c4257/).

A CT-17-style cable ends in a **mono** plug (data on the tip). Pushed into SP2, it grounds the CI-V ring and feeds speaker audio into the cable, so CI-V won't work.

```
3.5 mm stereo plug into SP2:   tip    -> leave unconnected (radio's speaker audio)
                               ring   -> cable's CI-V data wire
                               sleeve -> cable's ground
```

1. **Look at the cable's plug.** One insulating band means mono. Two bands means stereo, and it may already be wired for SP2.
2. **Map the plug with the multimeter.** Ground is the contact that has continuity to the USB plug's metal shell.
3. **If it's mono, cut it off and solder on the stereo plug** as shown above. Don't use a store-bought mono-to-stereo adapter: most of them join tip and ring, which puts the radio's speaker audio onto the CI-V line.
4. **Confirm before plugging into the radio.** Check against the ID-5100A manual's remote (CI-V) jack page.

**Bench:**

1. Set and read the CI-V address and baud rate in the radio's menu, then record them in `docs/civ.md` (ISC-1).
2. Plug in the cable and confirm that Sub audio still comes out of the speaker you normally use. If plugging into SP2 moves Sub audio there, find the speaker-output setting.
3. Plug the CI-V cable into the free blue USB 3 port.
4. Find the cable's stable name under `/dev/serial/by-id/`.

The CI-V driver work (ISC-1 to ISC-7, and the never-transmit check ISC-30) starts from there.

**Done when:**

- A read-frequency command gets a valid reply (ISC-1).
- Repeater Scout moves from collect mode to full mode within 10 s of the radio answering (ISC-52).

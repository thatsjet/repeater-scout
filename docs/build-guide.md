# Build guide

This guide takes you from a box of parts to a first drive. You build a Raspberry Pi 5 that listens for repeaters with an RTL-SDR, knows where it is from a USB GPS, and serves a web page to your phone over its own Wi-Fi hotspot. If you connect a radio, the phone can tune it.

Each step says what you need, what to do, and how you know it worked. Run the commands over SSH on the Pi unless a step says your computer. `<you>` is the username you set in step 3.

1. [Get the parts](#1-get-the-parts)
2. [Assemble the Pi](#2-assemble-the-pi)
3. [Install Raspberry Pi OS](#3-install-raspberry-pi-os)
4. [Plug in the SDR and GPS](#4-plug-in-the-sdr-and-gps)
5. [Install Repeater Scout](#5-install-repeater-scout)
6. [Set up your radio](#6-set-up-your-radio)
7. [Load your route and repeaters](#7-load-your-route-and-repeaters)
8. [Check it on the bench](#8-check-it-on-the-bench)
9. [Pair your phone](#9-pair-your-phone)
10. [Go for a drive](#10-go-for-a-drive)

## 1. Get the parts

The [shopping list](shopping-list.md) has every part, with links, prices and what has been tested, and the tools you need. A radio is optional.

This is how the parts connect:

```mermaid
flowchart LR
    ant["Mag-mount antenna"] -->|coax| lim["RF limiter"] --> sdr["RTL-SDR"]
    sdr -->|USB 2| pi["Raspberry Pi 5"]
    gps["USB GPS"] -->|USB 2| pi
    radio["Your radio"] -.->|CI-V cable on USB 3, or Bluetooth| pi
    src["12 V source"] --> plug["Fused plug, 5 A fuse"] --> conv["12 V to 5 V 5 A converter"] -->|USB-C| pi
    pi -.->|Wi-Fi hotspot| phone["Your phone"]
```

## 2. Assemble the Pi

You need the Pi 5, the Active Cooler, the M.2 HAT+ with its stacking header, spacers and ribbon, the NVMe drive, the case, the fused plug, the converter, a 12 V source and a multimeter.

1. Fit the Active Cooler. Peel the film off its thermal pads, push its two pins into the mounting holes, and plug its cable into the **FAN** connector.
2. Press the 16 mm stacking header onto the GPIO pins until every pin is seated.
3. Lift the latch on the Pi's PCIe connector from both sides. Insert the ribbon with its metal contacts facing the USB ports, and press the latch down evenly.
4. Screw on the spacers. Put the drive in the HAT+'s M.2 slot and secure it with its screw.
5. Seat the HAT+ on the stacking header. Insert the ribbon into its connector with the copper contacts facing up, and close that latch.
6. Put the stack in the case. The lid must close without pressing on the HAT+ or the drive, nothing on the HAT+ may touch the metal, and the fan needs clear air from the vents.

Then build the power lead:

1. Swap the plug's 15 A fuse for a 5 A fuse of the same type.
2. Find the plug's + lead with the multimeter. Plug it into the 12 V port, turn the port on, and measure. The plug's center pin is +. Don't trust the wire colors.
3. Join the plug's leads to the converter's input, + to + and − to −. Use crimped butt splices or solder, and cover each joint with heat-shrink. Add strain relief, because a vehicle vibrates for hours.

![A fused 12 V plug in a power station's car port, spliced under heat-shrink to the converter, which feeds the Pi in its case over USB-C](photos/power-from-jackery.jpg)

*The finished power lead: the fused plug, the splices under heat-shrink, the converter, and USB-C into the Pi.*

## 3. Install Raspberry Pi OS

You need the assembled Pi and its power lead, a 12 V source, the microSD card, and a computer on your home Wi-Fi. The system goes onto the card first, then moves to the NVMe drive.

**Starting over on a Pi that already boots from its NVMe drive?** It boots the drive before the card, so the new card would never run. Before you shut the old system down, run `sudo rpi-eeprom-config --edit` and set `BOOT_ORDER=0xf461`, which tries the card first. Step 8 below sets it back. Copy anything you want to keep off the Pi first: step 7 erases the drive. On your computer, `ssh-keygen -R scout.local` forgets the old system's SSH key, which would otherwise block step 4.

1. On your computer, install Raspberry Pi Imager from [raspberrypi.com/software](https://www.raspberrypi.com/software/).
2. In Imager, choose **Raspberry Pi 5**, then **Raspberry Pi OS Lite (64-bit)** under **Raspberry Pi OS (other)**, then your microSD card.
3. In the customization settings, set the hostname to `scout`. Set your username and password, your home Wi-Fi network and its country, and your time zone. On the road, Repeater Scout changes the time zone to match where you are. Turn SSH on. Then write the card.
4. Put the card in the Pi and plug in its power. Wait about 2 minutes, because the first boot restarts once. Then, from your computer:

	```bash
	ssh <you>@scout.local
	```

5. Update the system and the boot firmware:

	```bash
	sudo apt update && sudo apt full-upgrade -y
	sudo rpi-eeprom-update -a
	sudo reboot
	```

6. Check that `lsblk` lists `nvme0n1`. If it doesn't, power off and reseat the ribbon at both ends.
7. Copy the running system to the NVMe drive with Jeff Geerling's rpi-clone, which handles NVMe drives:

	```bash
	sudo apt install -y git
	git clone https://github.com/geerlingguy/rpi-clone.git
	sudo cp rpi-clone/rpi-clone rpi-clone/rpi-clone-setup /usr/local/sbin/
	sudo rpi-clone nvme0n1
	```

	Answer `yes`. Press Enter to skip the label, and press Enter again when it asks to unmount. Then check that `lsblk` shows `nvme0n1p1` and `nvme0n1p2`.

8. Set the boot options. Set `PSU_MAX_CURRENT` only when the Pi runs from the 5 A converter or another supply that really gives 5 A, never from a 3 A supply. Run `sudo rpi-eeprom-config --edit`, keep the lines that are there, and set these three. Change `BOOT_ORDER` in place. Don't add a second one.

	```ini
	BOOT_ORDER=0xf416
	POWER_OFF_ON_HALT=1
	PSU_MAX_CURRENT=5000
	```

	`BOOT_ORDER=0xf416` boots from the NVMe drive first, then the card. `POWER_OFF_ON_HALT=1` lets a shut-down Pi draw almost nothing. `PSU_MAX_CURRENT=5000` tells the Pi its supply gives 5 A. The converter can't tell the Pi over USB-C, so without this setting the Pi limits its USB devices to 600 mA in total. If the editor fails with "Error opening terminal", run `sudo TERM=xterm-256color rpi-eeprom-config --edit`.

9. Run `sudo halt`. Unplug the power, take the card out, and plug the power back in. SSH in again.

It worked if:

- `findmnt -no SOURCE /` prints `/dev/nvme0n1p2`.
- `vcgencmd get_throttled` prints `throttled=0x0`, which means no undervoltage.

If the Pi doesn't come back without the card, put the card back in and power it again. It boots from the card when the drive has nothing to boot, and you can run the copy again.

The Pi starts whenever its power comes on. To shut it down by hand, run `sudo poweroff`, or press the Pi's power button once.

## 4. Plug in the SDR and GPS

You need the RTL-SDR, the RF limiter, the mag-mount antenna, the USB GPS, and the USB extension if you have one. On the bench, set the antenna on a metal sheet, such as a baking sheet, for a ground plane.

1. Screw the limiter's male end onto the SDR's antenna input. Finger-tight is enough for SMA.
2. Screw the antenna's coax onto the limiter's female end.
3. Plug the SDR into one of the Pi's black USB 2 ports, on the extension if you have one. Plug the GPS into the other black port. Keep the blue USB 3 ports for a radio cable. USB 3 traffic is a known source of noise for GPS and SDR reception, and none of these devices need it. If the SDR's body blocks the other black port, the GPS works in a blue one too.
4. Put the GPS near a window. Indoors and away from a window it may never get a fix. Step 8 has a way around that.

![On a desk: a mag-mount antenna on a baking sheet, an SDR, a Raspberry Pi 5 in a metal case, and a power station](photos/bench-sdr-and-power.jpg)

*On the bench: the antenna on a baking sheet, the SDR, the Pi in its case, and the power station that runs it.*

![A clear RF limiter between the two SMA plugs it joins, with the SDR behind it](photos/rf-limiter.jpg)

*The first limiter tried in this build, between the antenna's coax and the SDR. It passed signal one way round only. If the bench check in step 8 hears nothing, suspect the limiter.*

## 5. Install Repeater Scout

You need the Pi from step 3, with the SDR and GPS plugged in. The scripts in the repository's `pi/` folder do the setup, and each one is safe to run again.

1. Get Repeater Scout:

	```bash
	git clone https://github.com/thatsjet/repeater-scout.git ~/repeater-scout
	```

2. Keep the NVMe drive from freezing. A Pi 5 can lock up when an NVMe drive without memory of its own, which is most 2230 drives, goes into deep power saving. This script turns that power saving off, keeps the system log across restarts, keeps the hardware watchdog on, and adds a watchdog that restarts the Pi if the drive stops answering. It restarts the Pi when it's done, so SSH in again after a minute.

	```bash
	cd ~/repeater-scout/pi
	sudo ./nvme-hardening.sh
	```

3. Set up the hotspot. Away from every Wi-Fi network saved on the Pi, the Pi runs an open hotspot named `scout`, with no password, so your phone can reach it on the road. It starts the hotspot about 30 seconds after it loses the saved networks. While the hotspot runs, the Pi looks for a saved network every 2 minutes and joins one that is in range. The script also keeps the Pi's name, `scout.local`, from changing.

	```bash
	cd ~/repeater-scout/pi
	sudo ./wifi-fallback-setup.sh
	```

4. Set up the SDR and the GPS. The script installs the SDR tools and gpsd, the service that reads the GPS. It keeps the TV-tuner driver off the SDR, and it sets the Pi's clock from the GPS, because there's no internet on the road.

	```bash
	sudo ./sdr-gps-setup.sh
	```

	It uses the one device under `/dev/serial/by-id/` with "GPS" in its name. If it finds none or more than one, it stops and lists them. Then run it again with your GPS's path: `sudo ./sdr-gps-setup.sh /dev/serial/by-id/<your GPS>`.

5. Check the SDR and the GPS before the next step takes over the SDR:

	```bash
	rtl_test -t
	cgps -s
	```

	`rtl_test` must find the dongle. `cgps` shows your position once the GPS has a fix. A cold start near a window can take a few minutes. Press `q` to quit.

6. Install the service:

	```bash
	sudo ./scout-install.sh
	```

	It installs two services that start at boot. `rtl-tcp` streams the SDR's samples, and `repeater-scout` is Repeater Scout itself. The script also lets your account shut the Pi down at the end of a drive, and writes your settings file, `~/.config/repeater-scout/config.toml`.

It worked if:

- `systemctl is-active repeater-scout` prints `active`.
- `journalctl -u repeater-scout -f` says there are no listings yet, which step 7 fixes, and shows no "SDR unavailable" after the first minute. Press Ctrl+C to stop following the log.

To check the SDR by hand later, stop the services first with `sudo systemctl stop repeater-scout rtl-tcp`, and start them again with `sudo systemctl start rtl-tcp repeater-scout`.

Repeater Scout confirms a repeater by its Morse ID, its tone or its D-STAR header. To read spoken IDs too, build whisper.cpp as [software.md](software.md#voice-ids) shows. It's optional.

## 6. Set up your radio

Skip this step if you have no radio. Repeater Scout then runs in collect mode. It finds and logs repeaters, and the phone shows each one's frequency, offset and tone so you tune by hand.

**Your callsign.** Repeater Scout has no callsign setting, because it never transmits. You identify when you transmit, as always.

Repeater Scout tunes a radio through [Hamlib](https://hamlib.github.io), a library that can control a few hundred radios, by the radio's model name alone. Hamlib can't set D-STAR routing, so Repeater Scout tunes FM repeaters only. [Connecting your radio](radios.md#tested-with) lists the radios it has been tried with.

1. Build Hamlib 4.7.2. Debian's own copy is too old for the newest radios. It takes several minutes.

	```bash
	sudo apt install -y build-essential curl
	cd ~/repeater-scout/pi
	./hamlib-setup.sh
	```

2. Find your radio's name in Hamlib's list, as [Connecting your radio](radios.md#set-it-up) shows.
3. Connect the radio by its computer cable, and find the cable's path with `ls -l /dev/serial/by-id/`. An Icom radio that carries CI-V over Bluetooth can pair instead, as [Connecting your radio](radios.md#over-bluetooth) shows.
4. Set the radio in `~/.config/repeater-scout/config.toml`. Open it with `nano ~/.config/repeater-scout/config.toml`. Every setting in it is commented out and shows its default. Remove the `#` from a line to change it.

	```toml
	[radio]
	model = "the name from rigctl -l"
	device = "/dev/serial/by-id/usb-..."
	```

	Over Bluetooth, `device` is `"bluetooth:AA:BB:CC:DD:EE:FF"`, with your radio's address.

### The band Repeater Scout tunes

Repeater Scout tunes the band selected on your radio, and never selects one itself. Before you press **Tune radio**, select the band you want tuned. On a radio with one receiver, Repeater Scout tunes its one channel. It waits only while you transmit. A signal on the band doesn't stop it, so pressing Tune leaves whatever you were hearing.

Then restart Repeater Scout and read its log:

```bash
sudo systemctl restart repeater-scout
journalctl -u repeater-scout -f
```

It worked if the log shows no error about the radio. The log names the radio when it connects, and names anything it can't do. A wrong model name stops the service with a message that lists close matches. Step 8 shows the radio on the phone. After you pair your phone in step 9, [check your first tune](radios.md#check-your-first-tune) before you rely on it.

## 7. Load your route and repeaters

Repeater Scout works from the routes you drive. You draw each route once, and it sets which repeaters you load and which map you download. [Setting up your routes](data-setup.md) has every detail. This is the short version.

1. Draw the route with directions in [Google My Maps](https://www.google.com/mymaps), with your stops in driving order. Export it as KML or KMZ, and leave **Keep data up to date with network link KML** unchecked. A GPX file from another tool works too.
2. Copy the route to the Pi, from your computer:

	```bash
	ssh <you>@scout.local mkdir -p repeater-scout/exports
	scp OR-AZ.kmz <you>@scout.local:repeater-scout/exports/
	```

	Then add it on the Pi. It lists the route's stops.

	```bash
	cd ~/repeater-scout
	python3 -m scout.routes add exports/OR-AZ.kmz
	```

3. Subscribe to [RepeaterBook Plus](https://www.repeaterbook.com/rbplus/). Run a **Route Search** with the same stops in the same order. Pick the bands and modes your radio can use.
4. From the same results, export twice: as **CSV**, and as **Icom > Repeater Group List (near repeater)** with Repeater Name set to "Near City", the comma separator, and tone squelch Off. Name the files after the route, such as `or-az.csv` and `or-az_groups.csv`.
5. Copy both files to the Pi, from your computer:

	```bash
	scp or-az.csv or-az_groups.csv <you>@scout.local:repeater-scout/exports/
	```

	Then import them on the Pi:

	```bash
	python3 -m scout.listings import exports/or-az.csv exports/or-az_groups.csv
	```

6. At home, with internet, fetch the offline map. Answer `y` when it shows the size.

	```bash
	tools/fetch_map.sh
	```

7. Restart Repeater Scout so it loads the listings: `sudo systemctl restart repeater-scout`.

It worked if the import prints how many listings it loaded and how much of the route has a repeater nearby, and `ls data/map.pmtiles` finds the map. If most of the route shows no repeater, the Route Search took another road. [Run it again](data-setup.md#4-run-a-route-search-with-the-same-stops) with towns along your road added.

## 8. Check it on the bench

You need a phone on your home Wi-Fi. At home the Pi stays on your Wi-Fi, so the hotspot doesn't start.

1. If the GPS can't get a fix where you are, give Repeater Scout a stand-in position. Under `[gps]` in the config, set your bench's latitude and longitude in decimal degrees:

	```toml
	[gps]
	bench_position = [40.0, -105.0]
	```

	The bench position stands in until the GPS's first fix. While it's set, the Pi never shuts itself down after a drive. Restart Repeater Scout after you change it: `sudo systemctl restart repeater-scout`.

2. On your phone, open `http://scout.local/`. If the phone can't find that name, run `hostname -I` on the Pi and open `http://` followed by the first address it prints.

It worked if:

- The map shows your area and your position. "Bench" shows at the top while the bench position is in use.
- The repeaters near you show on the map, if your listings cover where you are. A repeater turns green once Repeater Scout has heard it, which takes a decoded ID or tone, or a signal heard twice at least a minute apart. On a drive, a green dot can go out again: a signal that stays the same strength for 5 km is noise from your vehicle, not a repeater.
- Tap a repeater. With a radio connected, its card has a **Tune radio** button. Without one, it says "Tuning needs the radio connected."

If it doesn't:

- "No map" at the top means `data/map.pmtiles` is missing. Fetch it (step 7).
- A red "No position" card means the GPS has no fix and no bench position is set.
- If no repeater turns green, check the log for "SDR unavailable". Then check the antenna and the limiter. The first limiter tried in this build cut signals by 29 to 44 dB in one direction. A loose plug or a bad adapter can do the same.
- Never run with the SDR's antenna unplugged. Repeater Scout can't tell, and after 5 minutes of listening it logs the repeaters around you as silent. Set `enabled = false` under `[sdr]` until the antenna is back.

## 9. Pair your phone

Anyone who joins the hotspot can see the page, but only a paired phone can tune. Each phone pairs once, with a code made on the Pi for that phone alone. You need a radio connected (step 6).

1. On the Pi, make a code and name the phone it's for:

	```bash
	cd ~/repeater-scout
	python3 -m scout.pairing new Pixel
	```

	It prints six digits. The code works once, within 10 minutes.

2. On the radio, select the band to tune.

3. On the phone, tap a repeater and press **Tune radio**. Enter the code and press **Pair**.

It worked if the button reads "Tuning…", then "✓ Tuned", and the band you selected shows the repeater. The phone keeps a key of its own and doesn't ask again. Pair each phone with its own code.

To see the paired phones, run `python3 -m scout.pairing list`. To unpair one, run `python3 -m scout.pairing remove Pixel`. Five wrong codes within ten minutes lock pairing for ten minutes. Phones already paired still tune.

Pairing doesn't make the hotspot private. The hotspot has no password and the page is plain HTTP, so someone nearby who captures Wi-Fi traffic can copy a phone's key and tune your radio until you remove that phone. Tuning never makes the radio transmit. [The phone view](phoneview.md#pairing-a-phone) has the details.

## 10. Go for a drive

Before you go, put the `#` back in front of `bench_position` in the config, and restart Repeater Scout.

### Power

Plug the power lead into a 12 V port: a portable power station's car port, or your vehicle's 12 V socket. This build was tested on a Jackery Explorer 550. A socket that goes dead with the ignition cuts the Pi's power before it can shut down, so use one that stays on.

On the power station's display, the Pi 5 with its NVMe drive drew 3 W idle, 7 W at full load, and too little to show once shut down. The SDR adds about 1.5 W. Expect 5 to 10 W on the road. Runtime is about the station's watt-hours × 0.85 ÷ the watts, so 45 to 90 hours on a 550 Wh station.

### Placement

- Strap the power station down.
- Put the Pi out of the sun, with its vents clear, and fix it with Velcro to something that doesn't move.
- Put the SDR a foot or more from the Pi, on its extension.
- Put the antenna on the roof, as far from any transmit antenna as the roof allows.
- Take the coax through the door seal. If the seal pinches it, use the flat SMA pass-through.
- Run cables along the floor and trim, away from the pedals. Never run them across a pillar's curtain-airbag seam.
- Clip a ferrite at each end of the SDR's USB extension, and one on the power lead near the Pi. Clip two or three on your radio's antenna coax, just behind the radio. They stop RF on the coax's shield from knocking USB devices off the Pi when you transmit.
- Put the phone in a dash mount where you can see it at a glance.

### Protect the SDR from your own transmitter

If you transmit from the same vehicle, your transmitter reaches the SDR. An RTL-SDR takes about +10 dBm at most. Two antennas on one roof isolate each other by only about 20 to 30 dB on 2 m, so a 50 W transmission reaches the SDR's antenna at about +17 to +27 dBm. The limiter holds its output to about +11.5 dBm, but it has a maximum of its own: 2 W (+33 dBm) for the VLM-33-S+. With 6 dB of margin, no more than +27 dBm may reach it, at 146 MHz and at 446 MHz.

| Transmitter | Output | Isolation needed |
|-------------|--------|------------------|
| 50 W mobile | +47 dBm | 20 dB or more |
| 5 W handheld | +37 dBm | 10 dB or more |

To measure the isolation, turn the radio off first. Never transmit while a NanoVNA is connected. Calibrate the NanoVNA with the leads you'll use. Disconnect the radio's antenna coax from the radio and connect it to port 1. Connect the SDR's antenna coax, at the limiter end, to port 2. Read S21 at 146 and 446 MHz. The isolation is the reading without its minus sign.

If both coaxes end in a PL-259, you need two SO-239 to SMA adapters, one on each. Check S11 at each antenna before you trust S21. An S11 near 0 dB at 146 and 446 MHz means the signal isn't reaching the antenna, and S21 will then show far more isolation than there is. Suspect the adapter first.

If the isolation is too low, move the roof antenna farther away, or use a limiter rated for more power. A 2 m/70 cm bandpass filter doesn't help, because your own transmissions are inside its passband. Shutting the Pi down to transmit doesn't help either, because the RF reaches the SDR whether the Pi is on or off.

Then check for interference. Tune your radio to a weak repeater or an empty channel, and listen while the Pi starts and runs. Noise that comes and goes with the Pi calls for more ferrites or more distance.

### On the road

1. Turn on the power. The Pi starts, and about a minute after it leaves your home Wi-Fi it starts the hotspot `scout`. In your driveway, the Pi may still be on your home Wi-Fi. Use `http://scout.local/` there, or drive off.
2. On the phone, join `scout` and open `http://scout.local/`, the address you paired at. Bookmark it. A pairing belongs to the address it was made at, so at any other address the page asks for a new code. If the phone can't find that name, open `http://10.42.0.1/`: the map works there, but tuning needs its own pairing.
3. The map shows your vehicle as an arrow and up to four repeaters ahead as pins. The amber pin is the best confirmed repeater ahead. Below the map, that repeater shows its frequency, offset, town, distance, tone and the date it was last heard, and a list shows the others.
4. Select the band to tune on the radio. Then tap a pin, a dot or a row, and press **Tune radio**. While you transmit, the card says Repeater Scout is waiting. For a simplex calling frequency, press **Call** in the top right corner, then **2 m** or **70 cm**.

Where the law or the traffic needs your hands on the wheel, let a passenger tap, or tap when you're stopped.

If it doesn't work:

- If the page doesn't load, the phone may be sending it over mobile data, because the hotspot has no internet. Turn mobile data off, or tell the phone to stay connected to `scout` when it warns that the network has no internet.
- "Not logging" at the top means the Pi doesn't have the right date yet. The GPS sets it, about a minute after power-on. If the words stay once the map shows where you are, run `chronyc sources` on the Pi: the line for `GPS` should start with `#*`.
- A red "No position" card means the last GPS fix is older than 30 seconds. Move the GPS to where it sees the sky.

### When you park

After a drive, when the vehicle has been stopped for 15 minutes, Repeater Scout counts down 60 seconds and shuts the Pi down. Driving off before then cancels the countdown, and nothing else does. The phone doesn't show the countdown. If a radio that was connected stops answering while you're stopped after a drive, the countdown starts at once. A drive means a minute or more above 5 mph that covers at least 300 m, so a GPS that wanders indoors doesn't count. To change the times, set `parked_min` and `countdown_s` under `[drive_end]` in the config.

After it shuts down, the Pi stays off even though its power is still on. To start it again, switch its power off and on.

After a drive, `python3 -m scout.report` lists the trips, the repeaters heard and confirmed, and the listings that were silent on three or more passes and never heard. Last, it lists the channels where your vehicle makes noise. To find the source, park with everything on, then switch things off one at a time while you listen to that channel.

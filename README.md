<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="scout/phoneview/static/logo.svg">
    <img src="docs/logo-light.svg" alt="Repeater Scout's logo: a pickup truck with a radio mast sending out signal arcs" width="220">
  </picture>
</p>

# Repeater Scout

**A Raspberry Pi in the truck that finds the ham repeaters that are actually on the air, and puts the best one ahead on the radio.**

Repeater directories go stale. On the Oregon to Arizona drive, listings for repeaters that went silent, changed tone, or moved are common, so programming the radio from RepeaterBook alone has never worked. Repeater Scout treats the directory as a starting guess and trusts only what it hears: a repeater's own Morse or voice ID, the tone it transmits, and how many times it has been silent when it should have been heard.

It's built for any operator: load your own route, hook up your radio, and go. Repeater Scout finds and tunes whatever repeaters your radio supports, analog or digital. The Icom ID-5100A in the author's truck has its own driver (FM and D-STAR on 2 m and 70 cm). Many other radios work through one shared driver: you name your model in the config ([docs/radios.md](docs/radios.md)). Today that's the goal, not yet the state: see [Status](#status).

The full design, criteria and decisions live in [`ISA.md`](ISA.md).

## How it works

1. **Listen.** While you drive, an RTL-SDR on its own roof antenna watches the 2 m and 70 cm repeater outputs near your GPS position. When the radio is idle, Repeater Scout also checks weak candidates with the radio's own, more sensitive receiver over CI-V.
2. **Confirm.** Before it trusts a listing, Repeater Scout decodes the repeater's ID (CW, voice via whisper.cpp, or D-STAR header) or its CTCSS tone and matches it to the directory. If it can't tell two repeaters apart, it says so and sets no tone.
3. **Propose.** The head unit buzzes loud enough to hear over your music, and its screen shows the best confirmed repeater ahead in large text: how far it is, its frequency, its town, and its offset and tone.
4. **Tune.** It sets the radio's **B** band to that repeater (frequency, offset and tone, or a D-STAR repeater's routing). One button press, or one touch on the radio, and you're on it. The A band stays yours, whichever one you're on. You can swap the two in the config.
5. **Remember.** Every pass is logged, heard or silent. Each trip sharpens a liveness score for every listing, and the cleaned list can be exported to the radio's SD card so its built-in Near Repeater search improves too.

**No radio? It still scouts.** With the radio unplugged or not in the truck, Repeater Scout runs in collect mode. It listens, confirms and logs exactly as it does with the radio, and it still buzzes and shows the best repeater ahead, with frequency, offset and tone, so you can tune by hand. A collect-mode trip counts just as much toward every listing's liveness score. It picks the mode by itself and switches when the radio connects or drops off.

![The head unit's 2-inch screen showing a proposal in large text: Accept, 12 mi, 147.250, Grants Pass, Skip, + 136.5](docs/photos/head-unit-big-text.jpg)

*The head unit's screen on the bench, with a made-up proposal. The text is sized to read from the driver's seat without reading glasses.*

## Safety rules

- **Repeater Scout never transmits.** No kerchunking, no beacons, no automatic IDs. It only changes receive settings and tones; you always key the mic.
- **Repeater Scout tunes one band, B unless you choose A, and never touches the other**, whichever one you're on. A radio with one receiver has that one tuned.
- **No retune while that band's squelch is open, or for 10 seconds after you transmit.** A few radios can't report that they're transmitting ([docs/radios.md](docs/radios.md)).
- **No tone is written on a frequency match alone.**
- **Stale GPS (older than 30 seconds) means no proposals.**

## Hardware

![On a desk: a mag-mount antenna on a baking sheet, a NESDR SMArt receiver, a Raspberry Pi 5 in a metal case, and a Jackery power station](docs/photos/bench-sdr-and-power.jpg)

*On the bench: the antenna on a baking sheet for a ground plane, the SDR, the Pi in its case, and the Jackery that powers it.*

| Part | Role | Status |
|------|------|--------|
| Icom ID-5100A | The radio; Repeater Scout controls its B band over CI-V via the 3.5 mm SP2 jack | Have |
| Raspberry Pi 5 + active cooler | Runs Repeater Scout in the cab | Have |
| CI-V USB cable (3.5 mm, CT-17 compatible) | Pi to radio | To buy |
| USB GPS dongle | Position for every observation | Have |
| Dual-band mag-mount antenna | Dedicated receive antenna on the cab roof, about 8 ft from the Icom's antenna | Have |
| Nooelec NESDR SMArt v5 (an RTL-SDR) | Wideband receiver | Have |
| Inline SMA RF limiter | Protects the SDR from the Icom's 50 W transmissions | Ordered: Mini-Circuits VLM-33-S+ (the first one failed) |
| Jackery Explorer + fused 12 V plug + 5 V/5 A converter | Power for the Pi, kept off the truck's electrical system | Have |
| NVMe drive + M.2 adapter | Storage that survives constant logging | Have |
| Piezo buzzer on the head unit | Alerts you can hear over music; the screen says what each one is | Have |
| Dash head unit: Pico 2 W, 2.0 in IPS screen, 30 mm buttons | Glanceable current and next repeater and system health; accept, skip, repeat, mute, long-press shutdown | Have the Pico 2 W, screen and buttons |
| 3D-printed PETG enclosure | Houses the head unit, with a sun hood | To design and print |
| GeeekPi metal Pi 5 case | Houses the Pi 5, Active Cooler and M.2 HAT+ out of sight in the cab | Bought |
| Dash power button on the Pi 5's J2 pads | Boots the Pi | To wire |
| Clip-on ferrites, short USB extension, flat coax pass-through | Noise control and cable routing | Have |
| NanoVNA | Measures antenna-to-antenna isolation before the first drive | Have |
| HackRF One | Parked band surveys only, never on the roof antenna while driving | Have |

**Why the limiter matters:** two antennas 8 ft apart only isolate each other by about 20 to 30 dB on 2 m. A 50 W transmission still reaches the SDR at roughly +17 to +27 dBm. A 2 m / 70 cm bandpass filter does not help, because the Icom transmits inside that band. Cheap limiters are themselves rated for only +20 dBm, so the real isolation gets measured with a NanoVNA before the SDR rides on the roof antenna.

Links and buying notes for every part: [`docs/shopping-list.md`](docs/shopping-list.md). The order to build it in, with wiring and a check for each step: [`docs/build-guide.md`](docs/build-guide.md).

## What gets built

Everything below ships together as one build. There's no staged version 1 and version 2.

- **CI-V driver and B-band control.** Confirm the radio's CI-V address and baud rate, and which reads (squelch, S-meter) the ID-5100A supports.
- **A shared driver for other radios,** through Hamlib, by model name alone.
- **RTL-SDR discovery.** Wideband capture of the 2 m and 70 cm repeater outputs, gated on the NanoVNA isolation measurement.
- **Radio-as-receiver confirmation.** Idle scans of candidates on B, heard/not-heard logging with GPS.
- **ID and tone confirmation.** CW decoder, whisper.cpp voice ID, CTCSS decoder.
- **Liveness and linked systems.** Scores across trips, dead-listing flags, detecting linked repeater networks.
- **Dash head unit and phone view.** A small Pico-based head unit in a 3D-printed enclosure (2-inch screen, big lit buttons, night dimming, and a buzzer for alerts), and a phone view. Away from any Wi-Fi network it knows, the Pi runs its own open hotspot, `scout`, and a phone that joins it sees an offline map of where the truck is, which way it's heading, and the repeaters ahead to check, with when each was last heard. The head unit and phone view go through a design review before any UI code is written.
- **Power and shutdown.** Runs from the Jackery. When the drive ends, Repeater Scout counts down 60 seconds and shuts itself down unless you press a button, and a dash power button boots it again.

## Routes and repeater data

Repeater Scout works from the routes you drive. You draw each route once, and it sets the repeaters you load and the map you download:

1. Draw the route with directions in [Google My Maps](https://www.google.com/mymaps), export it, and add it on the Pi with `python3 -m scout.routes add`. It lists the route's stops. A GPX file from another mapping tool works too.
2. Run a Route Search with the same stops in [RepeaterBook Plus](https://www.repeaterbook.com/rbplus/) ($2.99 for a month in December 2026; it renews until you cancel). RepeaterBook declined API access for Repeater Scout, so each user exports their own listings. Export the results twice, as **CSV** and as **Icom → Repeater Group List (near repeater)**, and import both with `python3 -m scout.listings import`. The import checks the repeaters against the saved route and names any long stretch of road without one.
3. Fetch the offline map with `tools/fetch_map.sh`. It covers 25 km either side of every saved route.

Routes, exports, listings and the map stay on your Pi: git ignores all of them. [`docs/data-setup.md`](docs/data-setup.md) walks a new user through every step.

## Open questions

- The ID-5100A's CI-V address (probably 8Ch) and baud rate.
- Whether the radio reports squelch state and S-meter level over CI-V.
- Whether CI-V works over the UT-133 Bluetooth module.

## Credit

Repeater listings: Data courtesy of [RepeaterBook.com](https://www.repeaterbook.com). Repeater Scout ships no RepeaterBook data; each user exports the listings for their own routes from their own RepeaterBook Plus account (see [Repeater data](#repeater-data)).

Inspired by [AE4JC's VHF travel project](https://x.com/AE4JC/status/2126860555306598897): a phone, an SDR and an IC-705 working through a 630-mile trip.

## Status

Built, not yet driven. The service runs on the author's Pi in collect mode, and the software is tested end to end on simulated drives: hearing repeaters, confirming them, proposing them and logging every pass. What's left needs hardware on the road: a drive with the SDR and GPS, the ID-5100A on the bench over CI-V (January), and the head unit built. [docs/software.md](docs/software.md) describes the software, and `python3 tools/demo_drive.py` shows it working on a simulated drive along your own route.

`tools/rb_pull.py` is a RepeaterBook API pull tool that can't run, because RepeaterBook declined API access; listings come from RepeaterBook Plus exports instead (see [Repeater data](#repeater-data)).

## License

MIT. See [`LICENSE`](LICENSE). The license covers Repeater Scout's code and docs only, not RepeaterBook's data, which stays under RepeaterBook's terms.

# Repeater Scout

**A Raspberry Pi in the truck that finds the ham repeaters that are actually on the air, and puts the best one ahead on the radio.**

Repeater directories go stale. On the Oregon to Arizona drive, listings for repeaters that went silent, changed tone, or moved are common, so programming the radio from RepeaterBook alone has never worked. Repeater Scout treats the directory as a starting guess and trusts only what it hears: a repeater's own Morse or voice ID, the tone it transmits, and how many times it has been silent when it should have been heard.

It's built for any operator: load your own route, hook up your radio, and go. Repeater Scout finds and tunes whatever repeaters your radio supports, analog or digital, and each supported radio gets its own driver. The first is the Icom ID-5100A (FM and D-STAR on 2 m and 70 cm), in the author's truck. Today that's the goal, not yet the state: see [Status](#status).

The full design, criteria and decisions live in [`ISA.md`](ISA.md).

## How it works

1. **Listen.** While you drive, an RTL-SDR on its own roof antenna watches the 2 m and 70 cm repeater outputs near your GPS position. When the radio is idle, Repeater Scout also checks weak candidates with the radio's own, more sensitive receiver over CI-V.
2. **Confirm.** Before it trusts a listing, Repeater Scout decodes the repeater's ID (CW, voice via whisper.cpp, or D-STAR header) or its CTCSS tone and matches it to the directory. If it can't tell two repeaters apart, it says so and sets no tone.
3. **Propose.** The head unit buzzes loud enough to hear over your music, and its screen shows the best confirmed repeater ahead: "Ahead: Grants Pass, 147.25 plus, tone 136.5, heard on the last two trips."
4. **Tune.** It sets the radio's **Sub** band to that repeater (frequency, offset and tone, or a D-STAR repeater's routing). One button press, or one touch on the radio, and you're on it. Main stays yours.
5. **Remember.** Every pass is logged, heard or silent. Each trip sharpens a liveness score for every listing, and the cleaned list can be exported to the radio's SD card so its built-in Near Repeater search improves too.

**No radio? It still scouts.** With the radio unplugged or not in the truck, Repeater Scout runs in collect mode. It listens, confirms and logs exactly as it does with the radio, and it still buzzes and shows the best repeater ahead, with frequency, offset and tone, so you can tune by hand. A collect-mode trip counts just as much toward every listing's liveness score. It picks the mode by itself and switches when the radio connects or drops off.

## Safety rules

- **Repeater Scout never transmits.** No kerchunking, no beacons, no automatic IDs. It only changes receive settings and tones; you always key the mic.
- **Repeater Scout never touches Main.**
- **No retune while Sub's squelch is open, or for 10 seconds after you transmit.**
- **No tone is written on a frequency match alone.**
- **Stale GPS (older than 30 seconds) means no proposals.**

## Hardware

| Part | Role | Status |
|------|------|--------|
| Icom ID-5100A | The radio; Repeater Scout controls its Sub band over CI-V via the 3.5 mm SP2 jack | Have |
| Raspberry Pi 5 + active cooler | Runs Repeater Scout in the cab | Have |
| CI-V USB cable (3.5 mm, CT-17 compatible) | Pi to radio | To buy |
| USB GPS dongle | Position for every observation | Have |
| Dual-band mag-mount antenna | Dedicated receive antenna on the cab roof, about 8 ft from the Icom's antenna | Have |
| Nooelec NESDR SMArt v5 (an RTL-SDR) | Wideband receiver | Have |
| Inline SMA RF limiter | Protects the SDR from the Icom's 50 W transmissions | Ordered: Mini-Circuits VLM-33-S+ (the first one failed) |
| Jackery Explorer + fused 12 V plug + 5 V/5 A converter | Power for the Pi, kept off the truck's electrical system | Have |
| NVMe drive + M.2 adapter | Storage that survives constant logging | Have |
| Piezo buzzer on the head unit | Alerts you can hear over music; the screen says what each one is | Have |
| Dash head unit: Pico 2 W, 2.0 in IPS screen, 30 mm buttons | Glanceable current and next repeater and system health; accept, skip, repeat, mute, long-press shutdown | Have the Pico 2 W; screen and buttons to buy |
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

- **CI-V driver and Sub-band control.** Confirm the radio's CI-V address and baud rate, and which reads (squelch, S-meter) the ID-5100A supports.
- **RTL-SDR discovery.** Wideband capture of the 2 m and 70 cm repeater outputs, gated on the NanoVNA isolation measurement.
- **Radio-as-receiver confirmation.** Idle scans of candidates on Sub, heard/not-heard logging with GPS.
- **ID and tone confirmation.** CW decoder, whisper.cpp voice ID, CTCSS decoder.
- **Liveness and linked systems.** Scores across trips, dead-listing flags, detecting linked repeater networks.
- **Dash head unit and phone view.** A small Pico-based head unit in a 3D-printed enclosure (2-inch screen, big lit buttons, night dimming, and a buzzer for alerts), and a phone view. Away from any Wi-Fi network it knows, the Pi runs its own open hotspot, `scout`, and a phone that joins it sees an offline map of where the truck is, which way it's heading, and the repeaters ahead to check, with when each was last heard. The head unit and phone view go through a design review before any UI code is written.
- **Power and shutdown.** Runs from the Jackery. When the drive ends, Repeater Scout counts down 60 seconds and shuts itself down unless you press a button, and a dash power button boots it again.

## Repeater data

Repeater Scout starts from RepeaterBook's listings, and each user gets their own. RepeaterBook declined API access for Repeater Scout, so the listings come from a RepeaterBook Plus export instead:

1. Subscribe to [RepeaterBook Plus](https://www.repeaterbook.com/rbplus/) for one month ($2.99 in December 2026). It renews automatically until you cancel.
2. Run a Route Search for each route you drive. Route Search is a Plus-only feature.
3. Export each route's results twice: once as **CSV**, and once as **Icom → Repeater Group List (near repeater)** with Repeater Name "Near City", comma separator and tone squelch Off. Save both in the repo's `exports/` folder, which git ignores. RepeaterBook doesn't say what the account keeps after you cancel, so don't rely on it.
4. Cancel if you don't plan to use Plus again. Another month later refreshes your routes.

Repeater Scout reads both files. The group list carries each repeater's position. The CSV carries separate uplink and downlink tones, DCS codes and linked systems (AllStar, EchoLink, IRLP). Both list the same repeaters in the same order. Import each route's pair, in either order:

```bash
python3 -m scout.listings import exports/<the CSV> exports/<the group list>
```

It keeps every listing in the pair, whatever its band or mode, in `data/listings.sqlite`, which git ignores, and refuses a pair whose rows don't match. Importing a newer export of the same route updates its listings in place. [`docs/data-setup.md`](docs/data-setup.md) walks a new user through all of it, step by step.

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

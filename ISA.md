---
task: "Pi that finds live repeaters and tunes ID-5100A"
slug: 20261129-100000_tripper-repeater-discovery
project: Repeater Scout
effort: E3
effort_source: explicit
phase: observe
progress: 15/70
mode: interactive
started: 2026-11-29T10:00:00-08:00
updated: 2026-12-14T09:00:00-07:00
---

## Problem

On the Oregon to Arizona drive, finding a working 2 m / 70 cm repeater is guesswork. The Icom ID-5100A has never been programmed successfully for the route, because RepeaterBook listings along it are often stale or wrong: repeaters that went silent years ago, changed tones, moved frequency, or never existed as listed. The radio's own DR "Near Repeater" search only checks a fixed list, so it inherits every error in that list. Nothing in the truck tells you which repeaters are actually on the air right now, and nothing remembers what was heard on the last trip.

## Vision

You pull out of the driveway, and Repeater Scout already has the next repeater on the Sub band. A chirp cuts through the music, and a glance at the head unit shows "Ahead: Grants Pass, 147.25 plus, tone 136.5, heard active on the last two trips." One press puts you on it. Every listing Repeater Scout hands you is one it has heard identify itself, not one copied from a website. With each run up or down I-5 and US-93, the map of live repeaters gets more accurate, and the radio's own SD card list gets cleaner even on days the Pi stays home.

## Out of Scope

- **No automatic transmitting.** Repeater Scout never keys the radio: no kerchunking to test a repeater, no automatic IDs, no beacons. It only changes receive and tone settings; you always press the mic.
- **No control of the Main band.** Main belongs to you. Repeater Scout reads it but never writes to it.
- **No live internet dependency while driving.** Most of the route has no cell coverage; online lookups happen only at home.
- **No HackRF in the driving setup.** It's reserved for parked band surveys.
- **No wiring into the truck's electrical system.** No ignition sense and no fuse taps. The Pi runs from the Jackery.
- **No dash display or phone UI code before a G1 design pack is approved** (product ceremony, G0 to G5 gates).
- **Not a general scanner app.** Scope is amateur repeater outputs along a known route, in the bands and modes the operator's radio supports.

## Principles

- **Evidence beats the directory.** RepeaterBook is a prior, not truth. A repeater's own decoded ID, a decoded tone, and repeated silence all outrank a listing.
- **Never guess a tone.** When two repeaters share a frequency and Repeater Scout can't tell them apart, it shows both and writes no tone (AE4JC's rule).
- **The operator stays in command.** Repeater Scout proposes; the driver decides. Anything that changes what you're talking on needs your touch.
- **Eyes on the road.** Every in-motion alert is a buzzer pattern you can hear over music, so you know what kind of alert it is before you look. What it's about takes one glance at the head unit, and acting on it takes one physical button. Repeater Scout has no spoken voice: in these criteria, "announce" means a buzzer pattern plus a message on the head unit's screen.
- **Fail quiet and safe.** On any doubt (stale GPS, ambiguous ID, lost CI-V link), Repeater Scout does nothing rather than something wrong.
- **The radio is optional.** Everything that listens, confirms and learns works the same with no radio connected. Only tuning needs a radio.
- **The operator's rig sets the scope.** Repeater Scout loads every listing the operator exports, and it finds and tunes whatever repeaters their radio supports, analog or digital. Each radio gets a driver that declares its bands and modes. Jet's ID-5100A (FM, narrow FM and D-STAR on 2 m and 70 cm) is the first.

## Constraints

These describe Jet's build, the reference rig and the first one tested. Another operator's rig will differ: the radio-specific constraints bind only the ID-5100A's driver.

- Radio is an Icom ID-5100A, controlled only over CI-V through the 3.5 mm [SP2] jack. CI-V on this jack is half-duplex (ring = TX/RX data, sleeve = ground, tip = speaker audio), so a mono CT-17 plug must be re-terminated as a stereo plug with nothing on the tip.
- Compute is a Raspberry Pi 5 with the Active Cooler and an M.2 HAT+, booting from NVMe, in a GeeekPi metal case mounted out of sight in the cab. The Pi and the head unit come out of the truck when it's parked, and the truck parks in a garage, so neither sits in a hot parked cab.
- Power comes from Jet's Jackery Explorer: its 12 V car port, through a plug fused at 5 A, into a 5 V/5 A converter.
- The dash head unit is a Raspberry Pi Pico 2 W (its wireless chip stays off) with a 2.0 in IPS screen, 30 mm lit buttons and a piezo buzzer, in a 3D-printed PETG enclosure with a sun hood. It connects to the Pi with one USB cable.
- The SDR is a Nooelec NESDR SMArt v5 (an RTL-SDR with a 0.5 ppm TCXO) on a dedicated dual-band mag mount on the cab roof, about 8 ft from the Icom's rear driver-side antenna, with an inline RF limiter. Antenna spacing gives only ~20 to 30 dB of isolation, so a 50 W transmission reaches the SDR far above any SDR's safe input without the limiter.
- A 2 m / 70 cm bandpass filter does not protect the SDR from the ID-5100's own transmissions (they are in-band).
- Jet may carry an Icom ID-52A handheld (5 W on 2 m and 70 cm) and transmit on it from the cab. Repeater Scout doesn't control it and can't tell when it keys, so the SDR learns of its transmissions only from clipping (ISC-56), and ISC-33 gates any drive with it aboard.
- Position comes from a USB GPS dongle. A fix older than 30 seconds is treated as no fix.
- Everything needed on the road (repeater data, map tiles, models, logs) is stored on the Pi.
- Operation stays within FCC Part 97. Automatic control of transmissions is not used.

## Goal

Any operator can load a route, hook up their radio, and go. Repeater Scout finds the repeaters along their route that are actually on the air and tunes their radio to them, for whatever repeaters that radio supports. The project isn't done until that works for an operator who isn't Jet (ISC-68). It doesn't all have to be built or tested on day one.

The first rig is Jet's: a Pi in the truck that, with no internet and no hands, keeps the ID-5100A's Sub band set to the best repeater ahead that it has confirmed is on the air, confirmed by the repeater's own ID or tone rather than by RepeaterBook alone. It logs every pass, both heard and silent, so each Oregon to Arizona trip makes the next one more accurate. With no radio connected it does all the same listening, confirming and logging, so a trip without the Icom adds just as much to what it knows.

## Criteria

**Radio control (CI-V)**

- [ ] ISC-1: The ID-5100A's CI-V address and baud rate are confirmed on the bench and recorded in `docs/civ.md` (probe: read-frequency command returns a valid frame).
- [ ] ISC-2: Repeater Scout reads the Main and Sub frequencies over CI-V and they match the radio's display.
- [ ] ISC-3: Repeater Scout sets the Sub band's frequency, duplex direction, offset, tone mode and tone frequency in one operation, and the radio's display shows all five.
- [ ] ISC-4: Whether the ID-5100A reports squelch state over CI-V is confirmed and recorded in `docs/civ.md`.
- [ ] ISC-5: Whether the ID-5100A reports S-meter level over CI-V is confirmed and recorded in `docs/civ.md`.
- [ ] ISC-6: Repeater Scout detects the radio's transmit state within 500 ms of PTT (via CI-V transceive or polling).
- [ ] ISC-7: Losing the CI-V link (cable pulled) is detected within 5 s, announced once, and Repeater Scout stops issuing radio commands until the link returns.

**Retune safety**

- [ ] ISC-8: Repeater Scout never retunes Sub while Sub's squelch is open (probe: replay log with open squelch shows zero writes).
- [ ] ISC-9: Repeater Scout never retunes within 10 s after a transmission ends.
- [ ] ISC-10: A new repeater must stay ranked best for a configurable hold time (default 20 s) before Repeater Scout moves Sub to it (hysteresis).
- [ ] ISC-11: Repeater Scout drops its own sweep and returns Sub to the chosen repeater within 2 s when you press the accept button.

**Position**

- [x] ISC-12: Repeater Scout rejects any GPS fix older than 30 s, and with no valid fix it announces "no position" and stops proposing repeaters. Evidence 2026-12-13: tests/test_position.py (a fix 30.1 s old is no position, and stamp() gives none), tests/test_proposer.py test_no_position_no_proposal, and tests/test_core.py (a fix going stale buzzes once; no fix at all since start is announced once after the 60 s start-up).
- [ ] ISC-13: Each observation log row records latitude, longitude, fix age and fix time.

**Discovery and confirmation**

- [ ] ISC-14: While idle, Repeater Scout also scans candidate repeater outputs on Sub over CI-V (the radio's receiver is the more sensitive one) and logs heard/not-heard for each with position.
- [ ] ISC-15: Repeater Scout decodes a CW repeater ID from recorded audio and matches it to a callsign in the local listings.
- [ ] ISC-16: Repeater Scout transcribes a voice repeater ID with whisper.cpp on the Pi and extracts a callsign.
- [ ] ISC-17: Repeater Scout decodes a CTCSS tone on a repeater's output from recorded audio to within ±1 Hz of the true tone.
- [ ] ISC-18: Repeater Scout writes a tone to the radio only when the repeater's ID or decoded tone matches a listing.
- [x] ISC-19: When two listings share a frequency and neither ID nor tone tells them apart, Repeater Scout announces both and writes no tone. Evidence 2026-12-13: tests/test_proposer.py test_two_listings_on_one_frequency_send_no_tone and test_twins_both_confirmed_still_send_no_tone (the proposal names its same-frequency twin and carries no tone unless this trip told them apart), and tests/test_headunit.py test_two_listings (both names on the screen, "Not told apart yet, so no tone is set.").
- [ ] ISC-20: With the RTL-SDR, Repeater Scout detects carriers across the 2 m repeater output segment (145.1 to 147.4 MHz) in one capture.

**Liveness ("absence is data")**

- [ ] ISC-21: Each pass through a listing's expected coverage records heard or not heard, with dwell time.
- [ ] ISC-22: Each listing carries a liveness score computed from its heard and silent passes across trips.
- [ ] ISC-23: Repeater Scout flags any listing that was silent on 3 or more separate passes and never heard.

**Running without the radio (collect mode)**

- [ ] ISC-51: With no radio connected, Repeater Scout runs a complete drive session in collect mode. SDR discovery, ID and tone confirmation, heard/silent logging, liveness scoring, proposals, alerts and the head unit all work, and the missing radio is announced once at start and never again. Probe: a full drive session with no CI-V cable completes with a full observation log.
- [ ] ISC-52: Repeater Scout picks its mode by itself. With no CI-V device, or no reply from the radio, it runs in collect mode. When the radio starts answering it moves to full mode within 10 s, and when the link drops (ISC-7) it moves back. Neither switch needs a restart or loses an observation.
- [ ] ISC-53: Collect mode gives up nothing on the data side. Replaying the same recorded SDR capture and GPS track in collect mode and in full mode (with a simulated radio) produces identical SDR detections, ID and tone confirmations, and SDR heard/silent records.
- [x] ISC-54: Every heard/silent record names the receiver that made it (SDR or radio) and the session's mode. An SDR pass counts the same toward the liveness score in either mode, and radio checks only add evidence, so collect-mode trips count fully on every later trip. Evidence 2026-12-13: tests/test_observations.py: every pass row carries its receiver and mode; test_collect_and_full_mode_count_the_same gives the same trips, heard trips and score; test_radio_silence_adds_no_silent_evidence.
- [x] ISC-55: In collect mode, proposals are announced and shown with frequency, offset and tone so they can be dialed in by hand, the display's status line shows "no radio", and no button sends anything to a radio. Evidence 2026-12-13: tests/test_core.py's replay proposes the confirmed repeater in collect mode and sends no radio command when Accept is pressed (the head unit's table offers no Accept there), and tests/test_headunit.py test_no_radio shows frequency, offset and tone with the Accept corner empty and NO RADIO in the status line.

**Data and offline**

- [x] ISC-24: At home, Repeater Scout imports the operator's own RepeaterBook Plus Route Search exports (every listing along the routes they drive, in whatever bands and modes they chose to export for their radio) into the local database, keeping each repeater's position, callsign, frequencies, tones and modes. Each route needs two files: the CSV export and the Icom Repeater Group List, matched row by row. Evidence 2026-12-13: `python3 -m scout.listings import` with Jet's Oregon to Arizona pair imported all 348 listings (123 on 2 m, 225 on 70 cm, 8 of them D-STAR only), on the Mac and again on the scout (`~/repeater-scout/data/listings.sqlite`). A separate cross-check script compared every row of both files with the database: 348 checked, 0 mismatched or missing, and 0 without input frequency or position. Each row matched on input frequency, both tones, position kind, Icom mode, modes, state and county. Two listings have no callsign because RepeaterBook lists none for them. The CSV alone is refused ("Missing the Icom Repeater Group List. The CSV export has no positions…"), and so is the ID-5100 memory export. `tests/test_listings.py` (14 tests, synthetic data, including D-STAR, DMR and 6 m rows) passes on both machines.
- [ ] ISC-25: Repeater Scout runs a full drive session with networking disabled (probe: `nmcli networking off`, session completes).
- [ ] ISC-26: Repeater Scout exports the confirmed listings as a CSV the ID-5100A imports from its SD card.
- [ ] ISC-49: `docs/data-setup.md` takes a new Repeater Scout user through getting their own data for their own routes: a one-month RepeaterBook Plus subscription, a Route Search per route, the export format Repeater Scout reads, downloading the files before cancelling, running the import, and the data-use terms they agree to. Probe: someone new to the project follows only that doc from a fresh clone and ends up with a filled listings database for their routes. Progress 2026-12-13: the doc is written. Its import steps, followed from a fresh GitHub clone with Jet's export pair renamed as the doc says, printed the doc's sample output (348 listings). The CSV on its own was refused with the message in the doc's table, and `git status` stayed clean. It stays unchecked until someone new walks it.

**Operator interface**

- [ ] ISC-27: Repeater Scout announces the next proposed repeater with its own buzzer pattern and shows its name, frequency, offset, tone and last-heard info on the head unit's screen.
- [ ] ISC-28: One physical button accepts the proposed repeater.

**Power and hardware**

- [ ] ISC-29: When the drive ends (GPS shows no movement for 15 min, or a radio that was connected this session drops off CI-V), Repeater Scout announces a 60 s countdown, then halts cleanly with no corrupted files on the next boot.
- [ ] ISC-33: Before the first drive with a transmitter in the truck, the isolation between its antenna and the roof antenna is measured with Jet's NanoVNA at 146 and 446 MHz and recorded in `docs/rf-isolation.md`. The transmitters are the ID-5100A (50 W, +47 dBm, at its rear driver-side antenna, connected over CI-V or not) and the ID-52A handheld (5 W, +37 dBm, on its own antenna at each spot in the cab it transmits from, the worst spot counting). With a transmitter aboard, the SDR is connected to the roof antenna in motion only if that transmitter's maximum output minus its isolation is below the limiter's rated maximum input, with margin. Any other transmitter is measured and named here before it rides. The limiter stays inline on every drive, with or without a transmitter.
- [x] ISC-34: The Pi boots and runs from the NVMe drive (probe: `findmnt /` shows an nvme device). Evidence 2026-12-11: with the SD card removed, `findmnt -no SOURCE /` over SSH returned `/dev/nvme0n1p2`, and `/boot/firmware` was `/dev/nvme0n1p1`.

**Dash display and buttons**

- [ ] ISC-35: The dash display shows the proposed next repeater and whether a radio is connected ("no radio" in collect mode). It doesn't repeat the Sub band, which the radio's own display already shows.
- [ ] ISC-36: The dash display shows system health: GPS fix age, CI-V link state and SDR state.
- [ ] ISC-37: Holding the shutdown button for 3 s or longer halts the Pi cleanly within 60 s, with no corrupted files on the next boot.
- [ ] ISC-38: Anti: a shutdown-button press shorter than 3 s never shuts the Pi down, and neither does a brief press of the dash power button (J2) or the onboard power button on a running Pi. Partial evidence 2026-12-11: with `HandlePowerKey=ignore`, brief presses of the onboard button and brief touches of the bare J2 leads left scout running; logind logged "Power key pressed short." three times and did nothing. The head unit's shutdown button is still to test.
- [ ] ISC-39: Anti: no in-motion function needs more than a glance at the screen; each is announced by a buzzer pattern and acted on with one arcade button.
- [ ] ISC-40: The button set, the display layout, the button lights and the buzzer patterns are defined in a G1 design pack that Jet approves before any display or button code is written.
- [ ] ISC-41: Any button press during the 60 s shutdown countdown cancels it.
- [ ] ISC-42: Anti: Repeater Scout never starts the drive-end countdown while GPS shows the truck moving faster than 5 mph.
- [ ] ISC-43: The dash power button, wired to the Pi 5's J2 pads, boots a halted Pi. Partial evidence 2026-12-11: after `sudo halt`, briefly touching the bare J2 leads together booted scout. The tick waits for the dash button on its full cable run (build guide step 6).
- [x] ISC-44: The Pi's EEPROM has `POWER_OFF_ON_HALT=1`, so a halted Pi draws about 0.01 W from the Jackery (probe: `rpi-eeprom-config` output). Evidence 2026-12-11: `vcgencmd bootloader_config` over SSH shows `POWER_OFF_ON_HALT=1` (and `BOOT_ORDER=0xf416`). The halted draw itself gets read on the Jackery's display in build guide step 2. Evidence 2026-12-12: after `sudo halt`, the Explorer 550 read 0 W, with the plug's LED and the Pi's red standby LED lit (`docs/power.md`).
- [ ] ISC-45: The head unit connects to the Pi with one USB cable that carries both power and data.
- [ ] ISC-46: The head unit draws under 1 W (probe: inline USB power meter).
- [ ] ISC-47: The head unit dims its backlight between sunset and sunrise, computed from GPS position and time.
- [ ] ISC-69: Skip shows the next best candidate without changing Sub, and only once: the skipped repeater can be proposed again on the next check if it's still the best.
- [ ] ISC-70: Quiet silences the buzzer until it's pressed again. Its light stays on while alerts are silenced, the screen keeps updating, and alerts sound again on the next drive.
- [ ] ISC-71: Each screen corner beside a button names what that button does in the current state, and a corner with no label means that button does nothing then.
- ~~ISC-48: The printed enclosure shows no deformation after 2 h at 80 °C.~~ Retired 2026-12-08: the printed parts never sit in a hot parked cab (see Decisions).

**Hotspot and phone view**

- [ ] ISC-58: Within 60 s of booting, or of losing every Wi-Fi network saved on the Pi (such as Jet's home network), the Pi runs its own open hotspot named `scout` (no password), and a phone that joins it can open the phone view. Hotspot half proven 2026-12-13 on the bench, with Jet's phone seeing and joining `scout`. After losing the saved networks, `pi/wifi-fallback-test.sh` logged "ISC-58 PASS: hotspot up 32 s after losing the saved networks". On its `boot` run, the hotspot was active 43.6 s after the kernel started (`journalctl -o short-monotonic`). The previous boot's last journal entry came 9.1 s before that kernel start, so the reboot itself took no more than 52.7 s to reach the hotspot. Of the 43.6 s, 35 s is the fallback waiting on purpose: 20 s for NetworkManager to try saved networks, then two checks 15 s apart. The phone view half waits on PhoneView, so this stays unchecked.
- [x] ISC-59: When a saved Wi-Fi network comes back in range (pulling into the driveway), the Pi drops its hotspot and joins that network within 5 minutes, so SSH and the at-home import work without touching the Pi. Evidence 2026-12-13: `pi/wifi-fallback-test.sh` on the bench, with the hotspot up and Jet's phone joined to it, turned the home network's autoconnect back on (the home network was physically in range all along, so the test stood in for arriving). The fallback's scan from hotspot mode found the network on its next pass, and the log reads "ISC-59 PASS: rejoined a saved network 73 s after it came back". `ssh scout.local` from the Mac worked right after. A real driveway arrival hasn't been timed yet.
- [ ] ISC-60: With no internet, the phone view shows a map of the truck's current position drawn from map data stored on the Pi, its direction of travel from the GPS track, and the upcoming target repeaters ahead, each with its frequency and the date it was last heard (or "never heard").
- [x] ISC-61: While the phone view is open, the position, direction and targets update at least every 5 s, and a fix older than 30 s shows as "no position" instead of a stale marker (ISC-12). Evidence 2026-12-13: the page polls /api/state every 2 s; in headless Chrome at a 390x844 viewport against the real daemon, "No position" appeared 151, 292 and 314 ms after the fix passed 30 s (tests/test_phoneview.py). A real phone on the hotspot is still to try.
- [ ] ISC-62: Anti: nothing Repeater Scout does in motion depends on the phone view. Every alert, and every action the head unit offers, works the same with no phone joined (ISC-39). Whether the phone view can also act on the radio is open (see Decisions).
- [x] ISC-63: The phone view's screens (map, direction of travel, target list) are in a G1 design pack that Jet approves before any phone view code is written. Evidence 2026-12-13: the pack's phone view (map with heading and targets, and the no-position state) is on the private G1 canvas, and Jet approved round 2 that day ("looks good for now"). No phone view code exists yet.

**Any operator's rig**

- [x] ISC-64: Repeater Scout proposes and tunes only listings the operator's radio can use, judged by that radio's profile (the bands and modes it supports), and keeps every other listing stored. With no radio connected, it proposes for the radio the operator has set up. The ID-5100A's profile is 2 m and 70 cm, with FM, narrow FM and D-STAR. Evidence 2026-12-13: tests/test_radio.py test_another_profile_picks_differently_from_the_same_listings (a tri-band DMR profile and the ID-5100A pick different listings from one set of FM, narrow FM, D-STAR, DMR, 6 m and 222 MHz entries) and tests/test_proposer.py (a DMR listing is never a target for the ID-5100A); the proposer only reads the stored listings.
- [x] ISC-65: In full mode, Repeater Scout tunes a D-STAR repeater on the ID-5100A's Sub band in DV mode, with the listing's repeater callsign and module as RPT1 and its gateway as RPT2. It only ever sets UR to CQCQCQ, because other UR values can link the repeater to a reflector. Evidence 2026-12-13, against the CI-V simulator: tests/test_civ.py test_dstar_sets_dv_routing_and_ur_cqcqcq and test_ur_is_only_ever_cqcqcq (Sub in DV on the listing's frequency with RPT1 and RPT2 from the listing, and no UR write but CQCQCQ in the command log). The radio itself is a January bench check (docs/civ.md).
- [ ] ISC-66: Repeater Scout confirms a D-STAR repeater by decoding the repeater callsign from a D-STAR header the SDR hears and matching it to the listing.
- [ ] ISC-67: Each radio Repeater Scout supports is one driver that declares the radio's profile and how to tune it. Adding a radio means adding a driver, and nothing else in Repeater Scout changes.
- [ ] ISC-68: Done means any operator can "load a route, hook up their radio, and go" (Jet). An operator new to the project, with a radio Repeater Scout supports, follows only the repo's docs from a fresh clone. They import their own route's exports, connect their radio, and drive with Repeater Scout tuning it, with no code changes and no help from Jet.
- [x] ISC-57: In its case and on the Jackery supply, the Pi 5 runs 30 minutes of full CPU load without throttling or undervoltage (probe: `vcgencmd get_throttled` returns `throttled=0x0`). Evidence 2026-12-12: in the GeeekPi case on the Explorer 550's car port, through the fused plug and the PlusRoc converter, with `PSU_MAX_CURRENT=5000`, `stress-ng --cpu 4 --timeout 30m` passed (15:18 to 15:48). Sampled every 30 s, all 63 readings showed `throttled=0x0`, with a peak of 66.4 °C and a lowest 5 V input of 5.15 V. The kernel logged no undervoltage that boot, and `get_throttled` was still `0x0` after the run. The Jackery read 7 W under load with no USB devices attached.

**Anti-criteria**

- [ ] ISC-30: Anti: Repeater Scout never sends a CI-V command that keys the transmitter (probe: grep the CI-V driver for the TX command codes; command log over a full drive shows none).
- [ ] ISC-31: Anti: Repeater Scout never writes to the Main band (probe: command log over a full drive shows zero Main-band writes).
- [ ] ISC-32: Anti: Repeater Scout never writes a tone from a listing that was matched only by frequency.
- [x] ISC-56: Anti: Repeater Scout never records a heard or silent pass while the SDR is blinded by a nearby transmitter. It knows it's blinded from the radio's transmit state in full mode (ISC-6) and from SDR sample clipping in either mode, and logs those seconds as blinded only. Probe: a replay with an injected near-overload carrier yields zero heard or silent records for that window. Evidence 2026-12-13: dwell counts only the seconds the SDR listened unblinded (tests/test_observations.py test_blinded_seconds_record_nothing and test_an_sdr_that_isnt_listening_records_no_silence); a clipping capture is blinded with no readings (tests/test_sdr.py test_clipping_means_blinded_and_no_readings); in full mode the radio's transmit state blinds too (tests/test_core.py test_transmitting_blinds_the_sdr_in_full_mode: 0 detections, 0 heard passes, one 'transmitting' blinded row).
- [x] ISC-50: Anti: the repository never contains RepeaterBook listing data or a real API token (probe: `git log -p --all` finds no token and no listings file; `.gitignore` covers `data/`, `exports/` and `.env`). Evidence 2026-12-03 at abf6a97: 0 token-pattern hits in `git log -p --all`, 0 `data/`, `.sqlite` or `.env` paths in the history, `.gitignore` lines 3–4, and `test_gitignore_keeps_data_and_secrets_out` passes. Evidence 2026-12-06 (uncommitted): Jet's Plus exports sit in `exports/`, which is now `.gitignore` line 4; `git status --untracked-files=all` lists none of them; the same test now also asserts `exports/`. It's an "always" check, so re-run the probe before every push that touches the pull tool, the importer or a sample export.

## Test Strategy

```yaml
- isc: ISC-1
  type: bench-probe
  check: read-frequency command gets a valid CI-V reply
  threshold: valid FE FE ... FD frame from the radio's address
  tool: civ-probe script over the CI-V USB cable

- isc: ISC-3
  type: bench-probe
  check: radio display after a set-repeater operation
  threshold: frequency, duplex, offset, tone mode and tone all match
  tool: CI-V driver + photo of the radio display

- isc: ISC-6
  type: bench-timing
  check: time from PTT press to Repeater Scout's TX event
  threshold: ≤ 500 ms
  tool: event log timestamps vs. a dummy-load transmission

- isc: ISC-8
  type: replay-test
  check: Sub writes while squelch open
  threshold: 0
  tool: pytest replaying recorded drive logs

- isc: ISC-9
  type: replay-test
  check: Sub writes within 10 s after TX ends
  threshold: 0
  tool: pytest replaying recorded drive logs

- isc: ISC-12
  type: unit-test
  check: fix older than 30 s is rejected
  threshold: no proposal issued; "no position" announced once
  tool: pytest with a mocked gpsd stream

- isc: ISC-15
  type: fixture-test
  check: CW ID decoded from recorded audio clips
  threshold: callsign correct on ≥ 9 of 10 clips
  tool: pytest over tests/fixtures/cw/

- isc: ISC-17
  type: fixture-test
  check: CTCSS tone decoded from recorded audio clips
  threshold: within ±1 Hz on ≥ 9 of 10 clips
  tool: pytest over tests/fixtures/ctcss/

- isc: ISC-19
  type: unit-test
  check: shared-frequency ambiguity
  threshold: both announced, zero tone writes
  tool: pytest with two listings on one frequency

- isc: ISC-24
  type: integration-test
  check: import a synthetic sample export (never real RepeaterBook data in the repo), then one real export of Jet's route
  threshold: every record in the export, whatever its band or mode, lands with frequency, input, tones, modes, position and callsign; an export format without position is refused with a clear message
  tool: tests/test_listings.py + `python3 -m scout.listings import` with Jet's own export

- isc: ISC-49
  type: walkthrough
  check: a person new to Repeater Scout follows only docs/data-setup.md from a fresh clone
  threshold: filled listings database for their own AO, with no help beyond the doc
  tool: fresh clone + their own RepeaterBook Plus subscription

- isc: ISC-25
  type: field-test
  check: session with networking off
  threshold: session completes, log written
  tool: nmcli networking off + drive session

- isc: ISC-29
  type: replay-test
  check: drive-end shutdown from a replayed parked GPS stream
  threshold: countdown announced; clean halt after 60 s; fsck clean on next boot
  tool: replayed gpsd log + journalctl + fsck

- isc: ISC-42
  type: anti-probe
  check: countdown starts during replayed highway and stop-and-go drives
  threshold: 0
  tool: pytest replaying recorded drive logs

- isc: ISC-46
  type: bench-measurement
  check: head unit power draw at full backlight
  threshold: < 1 W
  tool: inline USB power meter

- isc: ISC-57
  type: bench-test
  check: Pi 5 throttling in its case under full CPU load
  threshold: throttled=0x0 after 30 min
  tool: stress-ng --cpu 4 on the Jackery supply, then vcgencmd get_throttled

- isc: ISC-37
  type: bench-test
  check: long-press shutdown
  threshold: clean halt ≤ 60 s; fsck clean on next boot
  tool: button press + journalctl + fsck

- isc: ISC-38
  type: anti-probe
  check: short presses (0.2 s, 1 s, 2.5 s) of the shutdown button, plus brief presses of the J2 dash power button and the onboard power button
  threshold: Pi stays up after every one
  tool: bench press test + uptime; logind.conf shows HandlePowerKey=ignore

- isc: ISC-33
  type: bench-measurement
  check: S21 between each transmitter's antenna (ID-5100A, ID-52A) and the roof antenna at 146 and 446 MHz
  threshold: each transmitter's max output (ID-5100A +47 dBm, ID-52A +37 dBm) minus its isolation is below the limiter's max input by ≥ 6 dB
  tool: NanoVNA, port 1 on the transmitter's antenna, port 2 on the roof antenna

- isc: ISC-30
  type: anti-probe
  check: transmit-keying commands
  threshold: none in code or command log
  tool: grep CI-V driver + scan command log

- isc: ISC-31
  type: anti-probe
  check: Main-band writes
  threshold: 0
  tool: scan command log

- isc: ISC-32
  type: anti-probe
  check: tone writes without ID or tone evidence
  threshold: 0
  tool: pytest + scan decision log

- isc: ISC-50
  type: anti-probe
  check: RepeaterBook listings or real tokens in the repo or its history
  threshold: 0
  tool: git log -p --all / git grep for token patterns and listings files + the .gitignore test in tests/test_rb_pull.py

- isc: ISC-51
  type: field-test
  check: drive session with no radio connected
  threshold: session completes; log has SDR detections, confirmations and heard/silent rows; "no radio" announced exactly once
  tool: drive session with the CI-V cable unplugged + log scan

- isc: ISC-52
  type: bench-test
  check: plug and unplug the CI-V cable and power the radio on and off mid-session
  threshold: mode switches within 10 s each way; no restart; no gap in the observation log
  tool: bench session with the radio + event log

- isc: ISC-53
  type: replay-test
  check: same SDR capture and GPS track replayed in collect mode and in full mode with a simulated radio
  threshold: SDR-derived rows identical (empty diff)
  tool: pytest replay with a fake CI-V port

- isc: ISC-54
  type: unit-test
  check: liveness score from a mix of collect-mode and full-mode passes
  threshold: an SDR pass weighs the same in either mode; every record has receiver and mode set
  tool: pytest

- isc: ISC-55
  type: replay-test
  check: proposals and button presses in collect mode
  threshold: proposals announced with frequency, offset and tone; zero radio writes
  tool: pytest replay + command log

- isc: ISC-56
  type: anti-probe
  check: heard or silent records during an injected near-overload carrier
  threshold: 0
  tool: pytest replay with a synthetic strong carrier

- isc: ISC-58
  type: bench-test
  check: boot, and separately take away every saved network (`pi/wifi-fallback-test.sh` turns their autoconnect off), with the Pi in its closed case; a phone in the driver's seat joins the hotspot and loads the phone view
  threshold: hotspot up and the view loads within 60 s
  tool: pi/wifi-fallback-test.sh log, phone + stopwatch, NetworkManager log

- isc: ISC-59
  type: bench-test
  check: with the hotspot up, bring the home network back in range (`pi/wifi-fallback-test.sh` turns its autoconnect back on after the hold)
  threshold: Pi joined to the home network and `ssh scout.local` works within 5 min
  tool: pi/wifi-fallback-test.sh log + ssh from the Mac

- isc: ISC-60
  type: replay-test
  check: phone view on the hotspot with the internet unreachable, fed a replayed GPS track
  threshold: map, position, direction of travel and target list with frequency and last-heard date all draw; zero requests leave the Pi
  tool: replayed gpsd track + browser network log

- isc: ISC-61
  type: replay-test
  check: phone view while the replayed track advances and then stops sending fixes
  threshold: updates at least every 5 s; "no position" within 1 s of the fix passing 30 s old
  tool: replayed gpsd track + browser timestamps

- isc: ISC-62
  type: anti-probe
  check: the same drive session replayed with and without a phone joined
  threshold: identical alerts, head-unit actions and observation log
  tool: replay + event and command log comparison

- isc: ISC-63
  type: review
  check: G1 design pack approval before phone view code
  threshold: Jet's approval is dated before the first phone view commit
  tool: git log + the design pack's approval note

- isc: ISC-64
  type: unit-test
  check: one listings set (FM, narrow FM, D-STAR, DMR, 6 m and 222 MHz entries) proposed for two different radio profiles
  threshold: each profile's proposals hold only its own bands and modes; the stored listings are unchanged
  tool: unittest with synthetic listings and two profiles

- isc: ISC-65
  type: integration-test
  check: a D-STAR proposal accepted in full mode, against the ID-5100A (or its CI-V simulator before January)
  threshold: Sub is in DV on the listing's frequency with RPT1 and RPT2 from the listing; 0 UR writes other than CQCQCQ across the whole command log
  tool: CI-V command log + readback over CI-V

- isc: ISC-66
  type: replay
  check: recorded D-STAR transmissions from a known repeater, plus one from a repeater with a different callsign on the same frequency
  threshold: the known repeater is confirmed; the other is not matched to that listing
  tool: SDR recordings + the D-STAR header decoder

- isc: ISC-67
  type: review + test
  check: a second, simulated radio driver added in its own module
  threshold: it passes the shared driver tests, with 0 edits outside its module
  tool: git diff --stat + the shared driver tests

- isc: ISC-68
  type: walkthrough
  check: an operator who isn't Jet, with a supported radio, follows only the repo's docs from a fresh clone, through their own route import, radio hookup and a drive
  threshold: Repeater Scout proposes and tunes on their drive; 0 code edits; no help beyond the docs
  tool: fresh clone + their own exports, radio and vehicle

- isc: ISC-69
  type: unit-test
  check: Skip pressed on a proposal, then the next proposal check with the skipped repeater still the best
  threshold: the next best shows at once, 0 Sub commands, and the skipped one is proposed again on the next check
  tool: unittest on the proposer with a simulated button and CI-V command log

- isc: ISC-70
  type: unit-test
  check: Quiet pressed, then three alerts, then Quiet again; separately, Quiet left on across a restart
  threshold: 0 buzzer patterns while on and the light lit; screen updates continue; alerts sound after the second press and after the restart
  tool: unittest with a simulated buzzer and head unit

- isc: ISC-71
  type: review + unit-test
  check: every head unit state in the G1 pack, rendered by the firmware
  threshold: each labeled corner matches what its button does in that state; each unlabeled corner's button does nothing there
  tool: state-by-state capture of the real screen + button-press log
```

## Features

```yaml
- name: RadioDriverInterface
  description: The boundary every radio driver implements, its profile (bands and modes) and its tuning commands, plus the shared tests every driver must pass.
  satisfies: [ISC-67]
  depends_on: []
  parallelizable: false  # the drivers and Proposer build on it

- name: CivDriver
  description: The ID-5100A's driver, thin over CI-V (read/set frequency, duplex, offset, tone; DV mode with RPT1, RPT2 and UR CQCQCQ only; TX state; squelch and S-meter if supported). No TX commands.
  satisfies: [ISC-1, ISC-2, ISC-3, ISC-4, ISC-5, ISC-6, ISC-7, ISC-30, ISC-65]
  depends_on: [RadioDriverInterface]
  parallelizable: false  # everything else drives the radio through it

- name: ModeSupervisor
  description: Detects whether the ID-5100A answers on CI-V, runs collect mode or full mode, switches live without a restart, and keeps the radio-only parts (SubBandController, RadioScanner) off the data path.
  satisfies: [ISC-51, ISC-52, ISC-53]
  depends_on: []  # collect mode must not wait on the CI-V work; it asks CivDriver only when a CI-V port exists
  parallelizable: true

- name: Proposer
  description: Ranks the best confirmed repeater ahead from position, listings and liveness, among the listings the operator's radio profile can use. Feeds the head unit in both modes, and SubBandController in full mode.
  satisfies: [ISC-55, ISC-64]
  depends_on: [PositionService, ListingsStore, IdConfirmer, LivenessModel, RadioDriverInterface]
  parallelizable: true

- name: SubBandController
  description: Owns the Sub band in full mode; enforces squelch/TX guards, hysteresis and the accept button. Never touches Main.
  satisfies: [ISC-8, ISC-9, ISC-10, ISC-11, ISC-28, ISC-31]
  depends_on: [CivDriver, Proposer]
  parallelizable: false

- name: PositionService
  description: gpsd client with fix-age rejection; stamps every observation.
  satisfies: [ISC-12, ISC-13]
  depends_on: []
  parallelizable: true

- name: ListingsStore
  description: SQLite store; at-home import of the operator's own RepeaterBook Plus Route Search exports, and the setup doc that lets any user do it; SD-card CSV export for the radio.
  satisfies: [ISC-24, ISC-26, ISC-49, ISC-50]
  depends_on: []
  parallelizable: true

- name: RadioScanner
  description: Second sensor using the radio itself; idle scans of SDR candidates and weak listings on Sub with heard/not-heard logging.
  satisfies: [ISC-14]
  depends_on: [SubBandController, PositionService, ListingsStore]
  parallelizable: false

- name: IdConfirmer
  description: CW ID decoder, whisper.cpp voice ID, CTCSS decoder, D-STAR header decoder; matching rules that gate every tone write.
  satisfies: [ISC-15, ISC-16, ISC-17, ISC-18, ISC-19, ISC-32, ISC-66]
  depends_on: [ListingsStore]
  parallelizable: true

- name: LivenessModel
  description: Per-pass heard/silent records tagged with receiver and mode, liveness score across trips, dead-listing flags. SDR passes drive it; RadioScanner adds radio passes when the radio is connected.
  satisfies: [ISC-21, ISC-22, ISC-23, ISC-54]
  depends_on: [SdrDiscovery, PositionService]
  parallelizable: true

- name: SdrDiscovery
  description: RTL-SDR wideband capture and channelizer over the 2 m and 70 cm output segments; marks itself blinded during a nearby transmission (radio TX state in full mode, sample clipping in either mode).
  satisfies: [ISC-20, ISC-33, ISC-56]
  depends_on: [PositionService]
  parallelizable: true

- name: AlertsAndButtons
  description: Buzzer-pattern alerts with a message on the screen, the button lights, and the head unit's buttons (accept, long-press shutdown, and the rest of the button set from the G1 design pack). Accept reaches SubBandController only in full mode.
  satisfies: [ISC-27, ISC-28, ISC-37, ISC-38, ISC-69, ISC-70]
  depends_on: [Proposer, DashDesignPack]
  parallelizable: true

- name: DashDesignPack
  description: G1 design pack for the dash display layout, the button set, the button lights, the buzzer patterns and the phone view's screens, reviewed with Jet as real pixels before any UI code.
  satisfies: [ISC-39, ISC-40, ISC-63]
  depends_on: []
  parallelizable: true

- name: DashDisplay
  description: Pico 2 W head unit firmware. Draws the next repeater, system health and the corner button labels on the 2.0 in IPS screen, reads the buttons, dims at night, talks to the Pi over USB serial.
  satisfies: [ISC-35, ISC-36, ISC-45, ISC-46, ISC-47, ISC-71]
  depends_on: [DashDesignPack, Proposer, PositionService]
  parallelizable: true

- name: HeadUnitEnclosure
  description: 3D-printed PETG enclosure with sun hood, 30 mm button cutouts and dash mount, sized from the G1 design pack.
  satisfies: []
  depends_on: [DashDesignPack]
  parallelizable: true

- name: PiCase
  description: GeeekPi metal case (bought) for the Pi 5, Active Cooler and M.2 HAT+ stack, with the J2 leads routed out and the fit checked at install.
  satisfies: [ISC-57]
  depends_on: []
  parallelizable: true

- name: PiPowerAndBoot
  description: Jackery-fed 5 V supply, drive-end auto-shutdown with a cancelable countdown, J2 power button, POWER_OFF_ON_HALT, NVMe boot, offline-session hardening.
  satisfies: [ISC-25, ISC-29, ISC-34, ISC-41, ISC-42, ISC-43, ISC-44]
  depends_on: []
  parallelizable: true

- name: WifiFallback
  description: NetworkManager setup that joins the Wi-Fi networks saved on the Pi and otherwise runs the Pi's own open hotspot, `scout`, switching back when a saved network returns. One interface: the radio scans for saved networks while the hotspot runs.
  satisfies: [ISC-58, ISC-59]
  depends_on: []
  parallelizable: true

- name: PhoneView
  description: Web page the Pi serves over its hotspot. Shows an offline map of the current position, the direction of travel, and the upcoming targets with frequency and last-heard date. The map data comes from a source that allows offline storage (such as a Protomaps extract of OpenStreetMap), never bulk-downloaded from OpenStreetMap's tile servers, whose policy forbids it.
  satisfies: [ISC-60, ISC-61, ISC-62]
  depends_on: [DashDesignPack, WifiFallback, PositionService, Proposer, LivenessModel]
  parallelizable: true

- name: OperatorGuide
  description: The docs that take an operator who isn't Jet from a fresh clone to a drive: their own data (docs/data-setup.md), the build, hooking up their radio, and the first drive.
  satisfies: [ISC-68]
  depends_on: [ListingsStore, RadioDriverInterface, CivDriver, Proposer, SubBandController, PiPowerAndBoot]
  parallelizable: false  # the last walkthrough; it proves everything else together
```

## Decisions

- 2026-11-29: Inspired by AE4JC's phone-plus-SDR setup for an IC-705 (X post 2126860555306598897). Carried over his two lessons: stale GPS caused a wrong tone, and shared frequencies must never be guessed.
- 2026-11-29: Repeater Scout controls only the Sub band. Main stays the operator's, so a retune can never change the frequency you're talking on.
- 2026-11-29: ~~v1 uses the ID-5100A itself as the receiver (CI-V scan) before adding the SDR.~~ Superseded the same day, see the next entry.
- 2026-11-29: refined: no v1/v2 split. Jet: "We're going straight for the whole enchilada." The RTL-SDR and the radio's own receiver both ship in the one build. The SDR does wideband discovery; the radio confirms weak candidates on Sub when idle. ISC-33 (antenna isolation) now gates the first drive.
- 2026-11-29: Dedicated receive antenna is the dual-band mag mount on the cab roof, feeding an RTL-SDR Blog V4 (bought new; better form factor for the Pi than the HackRF).
- 2026-11-29: HackRF is parked-surveys only. Its rated max input is −5 dBm; a 50 W transmission 8 ft away arrives around +17 to +27 dBm.
- 2026-11-29: ❌ DEAD END: a 2 m / 70 cm bandpass filter as SDR protection. It passes the Icom's own in-band transmissions. Use an inline limiter instead.
- 2026-11-29: Killed auto-kerchunking (an automatic, unidentified transmission) and live RepeaterBook lookups while driving (no coverage).
- 2026-11-29: The cheap 0 dBm SMA PIN limiters protect the RTL-SDR (max input about +10 dBm), but their own rated max input is only +20 dBm. Estimated coupling from 50 W at 8 ft is +17 to +27 dBm. Added ISC-33: measure the antenna isolation with a NanoVNA before the SDR rides on the roof antenna. If the margin is too small, the fixes are more separation, a higher-power limiter, or a TX-keyed coax relay.
- 2026-11-29: The Pi 5 doesn't need a USB-C PD supply. Its USB load (RTL-SDR, GPS, CI-V cable) should fit the 600 mA limit, and `usb_max_current_enable=1` lifts that limit anyway.
- 2026-11-29: Storage is NVMe (Pi 5 M.2), not microSD. Constant logging, map tiles and whisper models would wear out an SD card.
- 2026-11-29: Added a dash display and a USB button panel, with long-press shutdown among the buttons (Jet's request). Layout and button set go through a G1 design pack first.
- 2026-11-29: refined: power locked to the Jackery Explorer (Jet). No truck wiring, no brownouts when cranking, no risk of draining the truck battery, and no UPS HAT cells in a hot cab. Ignition sense dropped. Its one benefit, never forgetting to shut down, comes instead from software drive-end detection (ISC-29, ISC-41, ISC-42) plus a J2 power button (ISC-43). ISC-29 was rewritten from "ignition-off" to drive-end detection.
- 2026-11-29: ❌ DEAD END: a 7 in HDMI dash display (about 10 W). Jet: overkill. Replaced by a Pico 2 head unit with a 2.0 in IPS screen in a 3D-printed ASA enclosure: under 1 W, one USB cable. Chosen over a display HAT because a HAT puts the Pi on the dash in the sun, and HAT buttons are too small to hit while driving. This also replaces the USB arcade-encoder button panel.
- 2026-11-29: Renamed the project from Tripper to Repeater Scout (Jet approved). "Tripper" named the trip, not the job. A scout goes ahead, checks what's really there and reports back without engaging, which matches the never-transmit rule. The repo folder is now `repeater-scout`. The `slug` in the frontmatter keeps its original value on purpose, because LifeOS work tracking is keyed on it.
- 2026-12-03: Since 2026-04-25, RepeaterBook's API only answers approved clients: a token in an `X-RB-App-Token` header, plus a User-Agent naming the app and a contact email. The API page offers no CSV export, so ISC-24 was rewritten from "imports a RepeaterBook CSV export" to an API pull of the operator's AO by `tools/rb_pull.py`. That tool is Python, standard library only, and doesn't settle the open language question for the in-truck code. The terms allow caching only "the minimum data reasonably necessary" and require written permission for offline bundling. So pulls cover only the AO (OR, CA, NV, AZ for Jet), never all of North America, and the token request asks in writing for offline use in the vehicle. Draft: `docs/repeaterbook-token-request.md`.
- 2026-12-03: Every Repeater Scout user gets their own data with their own token. Jet: future users need to know how to get the data for their own AO. The terms forbid redistribution and the repo is public, so the repo ships no listings and no tokens (ISC-50), and ISC-49 requires a setup doc a new user can follow on their own. Repeater Scout is requested as a RepeaterBook "distributed app" so each user can generate a personal token on RepeaterBook's site. `docs/data-setup.md` gets written after the first approved live pull proves the steps, not before.
- 2026-12-03: Jet submitted RepeaterBook's distributed-app request the same day; what was submitted is recorded in `docs/repeaterbook-token-request.md`. After approval: generate a per-user token at `/user/api_apps.php`, run the first live pull (OR, CA, NV, AZ), confirm `FIELD_KEYS` and the `state_id` format, then write `docs/data-setup.md` (ISC-49). To keep its answers true: each pull now replaces its region's listings, so anything RepeaterBook no longer returns is deleted ("minimum data reasonably necessary"), and "Data courtesy of RepeaterBook.com." with a link is in the README and printed after every pull. The form also commits the setup guide and the phone view's footer to that credit line. ISC-49's doc and the G1 design pack carry it.
- 2026-12-03: Added the MIT license (Jet approved it with "commit and push"; commit abf6a97). The RepeaterBook request said "Open source," and a public repo without a license isn't. The license covers Repeater Scout's code and docs, never RepeaterBook's data, and the README says so.
- 2026-12-04: The SDR is now a Nooelec NESDR SMArt v5 (RTL2832U, R860 tuner, 0.5 ppm TCXO), bought from Nooelec's Amazon store (Jet). RTL-SDR Blog discontinued the V4 and warns that many V4 marketplace listings are fakes. RTL-SDR Blog has no V5 yet (no news expected before 2027), so "RTL-SDR V5" listings are clones or Nooelec's v5. Losing the V4's HF and extra front-end filtering doesn't matter much here: Repeater Scout only listens on 2 m and 70 cm, and filtering can't stop the Icom's in-band transmissions anyway (the limiter and ISC-33 handle those). If strong out-of-band signals such as FM broadcast or pagers overload it on the road, an FM notch or 2 m / 70 cm bandpass filter is the fix for that, not for the Icom. A genuine RTL-SDR Blog V3 is the equal fallback. The V4L (Lite) was passed over: it handles strong signals no better than the V3, and one reader reports it needs drivers built from source on Raspberry Pi OS.
- 2026-12-04: Jet plans to build Repeater Scout by the end of December and make the first drive in January without the Icom. Jet: "Make sure this works equally well if it's just collecting data vs. also controlling the radio." So the radio is optional at runtime. It's one build with two modes, collect (SDR and GPS only) and full (also the radio), picked by whether the radio answers on CI-V. This isn't a v1/v2 split; the "whole enchilada" decision stands. Collect-mode data has to count fully on later trips, so the data path (SdrDiscovery, IdConfirmer, LivenessModel and a new Proposer) no longer depends on CivDriver or SubBandController, and every record names its receiver and mode (ISC-51 to ISC-56). ISC-29 and ISC-33 were reworded so neither assumes the radio: drive-end works from GPS alone, and the isolation measurement gates the first drive with the Icom aboard, not the January drive. The limiter stays inline on every drive. A transmitter in the truck without CI-V (for example a handheld) would blind the SDR and fake "silent" passes, so ISC-56 makes clipping mark those seconds as blinded. The January drive needs every feature except CivDriver, SubBandController and RadioScanner.
- 2026-12-04: Wrote `docs/build-guide.md` (Jet: "let's do a build guide, like basically step by step, where do you start, when do you need each piece, wiring, all of it"). It runs in order: isolation first, Pi, power, SDR and GPS, voice, head unit, J2 button, truck install, shakedown drive, then the radio after January. Checking facts against Raspberry Pi's docs, Pimoroni's driver source and the hardware listings turned up six things:
  - The shopping list had told Jet to confirm a *mono* CI-V plug. That was wrong: SP2's tip carries speaker audio and CI-V is on the ring (community reports, which match the constraint above). It's now corrected.
  - No part gave the Pi a voice. The Pi 5 has no headphone jack, so a USB-audio speaker is recommended, pending Jet.
  - On Raspberry Pi OS Lite, one press of the power button or J2 shuts a running Pi down. `HandlePowerKey=ignore` stops that, and ISC-38 now covers it.
  - The M.2 HAT+ fits the official Pi 5 case only with the lid and fan removed, so the Active Cooler is required.
  - The red Adafruit 3489 buttons' series LEDs need 5 V. Jet then chose the clear 3491 instead ("easier to see in the dark anyway"). Its parallel LEDs run straight from a Pico pin at 3.3 V, about 2 mA each, so no transistors are needed. The transistor circuit stays in the guide as the full-brightness option.
  - Pimoroni's MicroPython v1.29.0-2 has a Pico 2 build, which closes that shopping-list caveat.
  - Also confirmed: on the Pi 5, `POWER_OFF_ON_HALT=1` needs no `WAKE_ON_GPIO`. `PSU_MAX_CURRENT=5000` replaces `usb_max_current_enable=1` as the way to lift the 600 mA USB limit on the non-PD converter.
- 2026-12-06: RepeaterBook declined Repeater Scout's API request as too similar to its RepeaterBook Connect product, an app subscription that sends a listing's frequency, offset and tone to a radio. `tools/rb_pull.py` has no token to run with. Their email said they aren't asking Jet not to build Repeater Scout, only not to call the API for the data. Jet read the Plus Terms of Use and judged that each user exporting their own data under their own account is a different thing, and fine as is. Jet: advise users to "sign up for repeaterbook plus for one month $2.99, and do a route search", save the routes they travel, then cancel. RepeaterBook's own pages (read 2026-12-06) confirm:
  - Plus costs $2.99 a month or $19.99 a year, and it renews automatically until cancelled.
  - Route Search is Plus-only. It runs from a start to a destination through optional stops, with a corridor of 10 to 50 miles each side, and shows only open, on-air repeaters.
  - The pages don't say what a lapsed account keeps, so the docs say to download every export before cancelling.
  - The only Route Search export the wiki documents is a printable PDF (its KML status conflicts). Plus's Radio Plan lists CHIRP, Icom and RT Systems exports. No published field list shows both position and callsign for any of them, and Repeater Scout needs both, so the import format waits for Jet's first real export.
  ISC-24 and ISC-49 were rewritten around the export, and the README now carries the advice. ISC-50 is unchanged: RepeaterBook's exports exist for programming your own radio, Repeater Scout uses one user's export on that user's own Pi and radio, the repo still ships no listings, and the "Data courtesy of RepeaterBook.com." credit stays.
- 2026-12-06: Jet's first Plus export (his Oregon to Arizona route, 348 repeaters: OR 144, AZ 99, NV 79, WA 23, CA 3) settled the import format. Three exports were compared:
  - **Icom Repeater Group List** (Repeater Name "Near City", comma, tone squelch Off): position for all 348 (242 exact, 106 approximate), callsign, frequency, offset and mode. It has only one tone column, and the 10 DCS repeaters come out as tone OFF. The exporter appends a digit to repeated callsigns (146 rows), and the 2 listings without a callsign come out as NOCALL.
  - **CSV:** separate uplink and downlink tones (17 repeaters list a different downlink tone, and 135 list none), DCS codes, linked systems (AllStar, EchoLink, IRLP and others), county and state. It has no position.
  - **ID-5100 memory export:** nothing the other two lack, so it's dropped.
  The CSV and the group list hold the same repeaters in the same order: 346 of 348 rows match on frequency and base callsign, and the other 2 are the callsign-less listings. So ISC-24 imports both, matched row by row, with each row checked on frequency and base callsign, and a mismatch stops the import. Every listing is in 144–148 or 420–450 MHz. The exports live in `exports/`, now in `.gitignore` (ISC-50's test checks it).
- 2026-12-06: The head unit's board is a Pico 2 W (Jet). It has the same RP2350 and header pinout as the Pico 2, plus a CYW43439 wireless chip on internal pins GP23, GP24, GP25 and GP29. The build guide's pin plan uses none of those (GP0–GP5, GP9–GP11, GP21, GP22, GP26). The Wi-Fi stays off, because the head unit talks to the Pi over USB only, and it runs Pimoroni's `pico2_w` build from release v1.29.0-2 (confirmed in the release assets).
- 2026-12-08: The CanaKit Pi 5 came with no case (Jet). Jet chose to print a vented ASA case for the Pi stack over the official case's base with the lid off or a store-bought case. ASA already suits the cab's heat for the head unit, so ISC-48 now covers both printed parts, and ISC-57 checks that the Active Cooler still keeps the Pi from throttling inside the case. The case is measured from the assembled stack in build guide step 1 and needed by step 7.
- 2026-12-08: Both printed parts are PETG, not ASA. Jet: "I won't be leaving this in the car" and "I'll be parking my car in the garage." The ASA choice and ISC-48's 80 °C heat soak assumed a summer cab parked in the sun, which never happens, and Jet has plenty of PETG and no ASA. ISC-48 is retired. ISC-57's throttle check stays, because the Pi still runs inside a case.
- 2026-12-11: Repeater Scout doesn't speak. Jet usually has music or an audiobook playing, so a voice would get lost. Jet: a beep or buzz "distinct enough to be heard through the din of the cab, then glance at display to see what it is." Every alert is now a pattern from a piezo buzzer on the head unit (Jet has one), with the button lights and a message on the screen. The eyes-on-road principle now allows one glance at the screen instead of none, and acting on an alert is still one arcade button. The G1 design pack (ISC-40) also sets the buzzer patterns and button lights. Dropping the USB speaker frees a USB port, so the CI-V cable no longer needs a hub.
- 2026-12-11: The dash power button's leads are soldered straight to J2, red on one pad and black on the other, with no header. Jet soldered the header first and found that with the M.2 HAT+ fitted there's no room for its connector. A 2-pin inline connector just outside the Pi's case lets the Pi unplug from the dash run when it comes out of the truck.
- 2026-12-11: The Pi goes in a bought GeeekPi metal case (Amazon B0CYNX2P9Z, $12.50) instead of a printed one. Jet: "way less hassle than printing one." Its listing names the Active Cooler and GeeekPi's own top-mounted M.2 boards but not the official M.2 HAT+, so build guide step 7 checks the fit. The metal keeps the Pi's noise away from the SDR but weakens its Wi-Fi, so step 7 also checks that the phone view's hotspot reaches the driver's seat. ISC-57's throttle check still applies.
- 2026-12-12: ISC-33 now covers the ID-52A handheld. Jet may bring it on the January drive and transmit on a repeater the scout finds. At 5 W (+37 dBm) it needs at least 23 dB of isolation from the roof antenna, measured at each spot in the cab it transmits from. So with the ID-52A aboard, ISC-33 gates the January drive after all. Shutting the scout down to transmit was ruled out: it protects nothing, because the limiter is passive and the RF reaches it and the SDR whether the Pi is on or off. The scout keeps running, and ISC-56 marks the clipped seconds as blinded. A TX-keyed coax relay can't protect against the ID-52A, since nothing tells the Pi when it keys.
- 2026-12-12: The scout gets the four NVMe changes from another of Jet's Pi 5s, a server that froze overnight: PCIe and NVMe power saving off (`pcie_aspm=off nvme_core.default_ps_max_latency_us=0`), a persistent journal, the hardware watchdog pinned at 1 min, and a userspace I/O watchdog that reboots after about 2 minutes of disk stall. The hardware watchdog can't see a stall, because the kernel keeps running; the server froze once more with the first three in place. The scout's drive, a Micron 2550, has no onboard memory, which is the kind that freezes. The server's per-minute health log was skipped; ISC-57 tests throttling and undervoltage on the real supply. Current Pi OS keeps the journal in RAM through `40-rpi-volatile-storage.conf`, so creating `/var/log/journal` isn't enough, and a `90-persistent.conf` drop-in overrides it. Build guide step 1 and `pi/nvme-hardening.sh` carry the changes. Verified on scout the same day: APST latency 0, "PCIe ASPM is disabled" in the kernel log, journal files in `/var/log/journal`, `RuntimeWatchdogUSec=1min`, and the I/O watchdog active with `armed=1`.
- 2026-12-12: The phone view gets criteria (ISC-58 to ISC-63). The README already promised a phone view over the Pi's hotspot, but no criterion said what it shows or when the hotspot runs. Jet: when the scout isn't near a Wi-Fi network it knows, "it should spin up its own hotspot which would allow us to present a UX for the user, a map of current location, possibly direction of travel, and upcoming targets to check, maybe with last heard dates." The view is never needed in motion, and alerts stay on the head unit. The home network's name and the hotspot's password stay out of this public repo. The phone view's screens join the G1 design pack.
- 2026-12-12: The first limiter failed its bench test and is replaced by a Mini-Circuits VLM-33-S+ (recorded 2026-12-13). The first one, an Acxico PIN diode SMA limiter with a +20 dBm maximum input, passed signal one way round only. The other way it cut 29 to 44 dB, by a different amount each time it was reconnected: an intermittent internal fault. The VLM-33-S+ covers 30 to 3000 MHz with about 0.23 dB loss and takes 2 W (+33 dBm). Jet ordered it from Digi-Key ($76.34 plus $8.49 shipping). With the same 6 dB margin, ISC-33's pass mark moves from +14 dBm to +27 dBm at the SDR end. The ID-5100A now needs at least 20 dB of isolation (was 33 dB), and the ID-52A at least 10 dB (was 23 dB). The rating comes from search results, because Mini-Circuits' site refused automated reads, so the datasheet gets checked when the part arrives. On the bench with the antenna straight into the SDR, gain 20 gave a clear NOAA recording, gain 40 and up overloaded the SDR indoors, and `rtl_test -p` settled at 0 to −1 ppm. Build guide steps 0 and 3 carry the new numbers and the setup script.
- 2026-12-13: The hotspot is open and named `scout`, in the repo, reversing the 2026-12-12 call to keep its name and password off the repo. Jet: "I don't want a hidden ssid or password. This is going to be in my truck and on the road, no others nearby to join and if they do so what? Very similar to DigiPi." He chose no password over a documented one. A stranger who joins reaches only the phone view, because SSH takes keys only. A probe on the Pi 5 showed its radio can scan (`iw scan ap-force`) while the hotspot runs, and the hotspot stayed up through it, so the fallback needs no second interface or radio.
- 2026-12-13: The listings store is `scout/listings.py`, the first module of a `scout` Python package the runtime will grow from. It uses only the standard library, in line with `tools/rb_pull.py` and Jet's preference for Python. The real export decided four rules. A listing's identity is its output frequency, callsign and position, because two Nevada repeaters share a frequency, a callsign and a place name but sit 55 km apart with different tones. The input frequency is stored as listed and never computed from the offset sign, because one row's sign disagrees with its input. Tones are kept as listed, such as "107.2" (CTCSS) or "D023" (DCS), with `CSQ` and blank both meaning no tone. Whatever writes a tone to a radio checks its form first. Every listing in the export is stored, whatever its band or mode. Jet: "for other users who might try this project, I want ANYTHING they export (their choice as to their radio's capabilities) to get loaded into the database," and "same goes for DMR, whatever." The operator's radio decides which of them Repeater Scout proposes and tunes (ISC-64). A D-STAR listing also keeps the group list's routing: its repeater callsign with module letter ("W7ABC  B", RPT1) and its gateway ("W7ABC  G", RPT2). All 9 D-STAR listings on Jet's route have both. Re-importing a route updates its listings in place and keeps their ids, so liveness history stays attached. A listing missing from a newer export stays in the database for now.
- 2026-12-13: Repeater Scout is for any operator's rig, not only Jet's truck. Jet: "I'm building this for anyone who might want to use repeaterscout in their rig to load a route and tune their radio. The ultimate goal is to support finding and tuning whatever repeaters the operator's rig supports." And: "we don't have to BUILD it all today, or even test it on day one. But want to be clear that the project isn't done until any operator can load a route, hook up their radio, and go." The Goal now opens with that, and ISC-68 is the done gate: an operator who isn't Jet gets from a fresh clone to a drive using only the docs. The out-of-scope line "No DMR/P25/digital voice operation" is removed. Each radio's profile decides what Repeater Scout proposes and tunes (ISC-64), and a new radio is one more driver (ISC-67). Jet's build stays the reference rig and the first one tested. For the ID-5100A that brings D-STAR into scope: tuning with RPT1, RPT2 and UR CQCQCQ only (ISC-65), and confirming by the callsign in a D-STAR header (ISC-66). DMR and Fusion wait for a radio whose driver supports them; the ID-5100A can't use either.
- 2026-12-13: First whisper.cpp measurement for ISC-16, on the scout. Setup: v1.9.6, a Release build (Cortex-A76 flags, dotprod), 3 threads to leave a core for the SDR, and a 30 s NOAA Weather Radio clip from the bench SDR (synthetic voice, no station ID). The rule, written before the runs: pick the largest English model that transcribes the clip in 15 s or less with the forecast's words right. On the Jackery supply (`get_throttled` 0x0 throughout, CPU at 2.4 GHz in every sample, input no lower than 5.12 V), the medians of 5 alternating runs were tiny.en 3.79 s (3.78–3.80), base.en 8.91 s (8.84–8.98) and small.en 28.50 s (28.41–28.55). Encoding takes half to two thirds of each run, and whisper always encodes a 30 s window, so a short voice ID costs about as much as this clip. All three got the forecast's words except one town name, Scappoose, which every model misspelled. base.en heard "wind calm" as "wind column" twice; tiny.en and small.en got it right. Each model's 5 transcripts were identical. By the rule, small.en is too slow and tiny.en is the pick, but the clip has no callsign, so the model choice waits on recorded repeater voice IDs. An earlier run on the bench supply was invalid: it sagged to 4.67 V under load, and the CPU dropped to 1.0 GHz for part of the run.
- 2026-12-13: G1 design pack round 1, on a private canvas (claude.ai artifact "Repeater Scout head unit design pack (G1)"). Jet picked Direction A, "Ahead first", over side-by-side Sub and Ahead, and over a three-repeater route strip. He dropped its Sub line: "I can see main and sub on the screen for the 5100, so having it again makes little sense." ISC-35 and ISC-55 now say the display shows what's ahead and whether a radio is connected. The four buttons go two on each side of the screen, Jet: "Accept top left, skip below it, quiet top right, power bottom right." Each screen corner labels the button beside it. The phone view stays as drawn (Jet: "looks super cool"). Quick picks: Skip removes a proposal just this once, so it can come back on the next check; night keeps the same colors and dims the screen and lights; Quiet stays on until pressed again and resets each drive; the five buzzer rhythms get judged by ear on the bench with the real piezo before they're final. Round 2, with every state in Direction A, is on the canvas for approval. G1 isn't approved yet.
- 2026-12-13: G1 approved for the head unit's screen, buttons and button lights, and for the phone view. Jet approved round 2: "looks good for now." The five buzzer rhythms stay open until he judges them by ear on the bench, so ISC-40 waits on them; ISC-63 is checked. The pack's behaviors are now criteria: Skip (ISC-69), Quiet (ISC-70) and the corner labels (ISC-71). Jet may redo the head unit later with smaller buttons, but the 30 mm buttons are already ordered, so nothing changes now.
- 2026-12-13 (overnight): Jet asked for everything that can be built without the antenna, GPS or him, built: "make assumptions, record any decision I should weigh in on but if it's a two way door just build it." He granted passwordless sudo on scout for it. The software is now complete for a first drive: the `scout` package (position, profiles and drivers, the ID-5100A's CI-V driver and simulator, listings, observation log, liveness, proposer, Sub band controller, mode supervisor, drive-end, SDR discovery through rtl_tcp, listening, ID and tone confirmation with CTCSS, CW, whisper and D-STAR headers, the head unit's protocol and link, the phone view and its offline-map tooling, the SD-card export, the after-drive report, config and the daemon), the head unit's MicroPython firmware and bench buzzer test, and the service install. 369 tests pass on the Mac (with and without numpy) and on scout. An independent review found 14 faults a drive would hit; each was reproduced and fixed with a test, the deepest being that dwell counted clock time rather than the SDR's listening time. The service runs on scout in collect mode, and a simulated drive there (tools/demo_drive.py) swept, detected, confirmed five repeaters by CTCSS through the real listener and confirmer, and proposed them on the phone view. ISC-12, ISC-19, ISC-54, ISC-55, ISC-56, ISC-61, ISC-64 and ISC-65 are checked. Built and tested but waiting on hardware, recordings or a drive: ISC-1 to ISC-9 (the radio), ISC-15 to ISC-17 and ISC-66 (real recordings), ISC-20 to ISC-23, ISC-25, ISC-29, ISC-51 to ISC-53 (a drive), ISC-26 (an import on the radio), ISC-27, ISC-28, ISC-35 to ISC-41, ISC-45 to ISC-47, ISC-71 (the head unit), ISC-60 (the map on the Pi). The decision trail is in the overnight log; the calls that are Jet's are the next entry.
- 2026-12-13 (overnight), waiting for Jet. Each was built one way so the work could go on; each is a two-way door.
  1. **The ID-5100A can't write Sub in place.** Icom's CI-V table has no unselected-band command, so tune_sub makes Sub the MAIN band for about 150 ms plus the radio's replies, writes and reads back, then restores and verifies the operator's band (docs/civ.md). PTT pressed in that window would transmit on the new repeater. Accept the window, or say what else.
  2. **Skip (ISC-69).** A skipped repeater comes back only by staying best for a full 20 s hold again; coming back on the very next check would undo the skip at once. ISC-69's threshold says "the next check".
  3. **Quiet (ISC-70).** Quiet silences every alert but the drive-end countdown's rhythm, because that one ends in the Pi powering off. ISC-70's threshold says no patterns while Quiet is on.
  4. **The idle radio scan on Sub (ISC-14) isn't built.** It would move Sub without a press, which the approved design rules out ("Sub changes only through Accept"). Keep ISC-14, or retire it.
  5. **Proposals need a confirmed ID or tone** on some trip (`propose_unconfirmed = false`), so the first trips mostly build history and propose little.
  6. **Guesses to tune from real drives:** coverage 40 km on 2 m and 30 km on 70 cm (+10 km for an approximate position), a silent pass needs 120 s of actual listening, and drive-end needs the truck to have moved faster than 5 mph this session.
  7. **Head unit:** Quiet's and Power's corners are blank on most approved screens, so their printed panel names serve as their labels (ISC-71); Power moves to arcade slot 5 (GP4, LED on GP22) because slot 3's LED shares a PWM channel with the buzzer (docs/headunit.md); if the service dies, the head unit keeps its last screen until systemd restarts it.
  8. **Tones:** an ID that matches while the output carries a tone the listing doesn't list confirms the listing and writes no tone; a decoded tone may match either the uplink or the downlink tone; twin listings that share a tone still get none; callsign matching is exact.
  9. **D-STAR:** a header is sent only when a transmission starts, so D-STAR confirmations depend on traffic.
  10. **Phone view:** "Data courtesy of RepeaterBook.com." is in its footer; the map ignores touch; it needs iOS Safari 15 or later; no captive portal, so it's bookmarked as http://scout.local.
  11. **Not run:** the auto-mode safety check refused tools/fetch_map.sh on scout (it downloads and runs the pmtiles tool and about 220 MB). Run it on scout to give the phone view its map.
- 2026-12-14: Recordings of real repeaters stay local. Jet: "keep the recordings local, don't commit them". They carry other hams' voices and callsigns. Clips live in `data/recordings/` on the machine that made them, and `.gitignore` also ignores audio and IQ files (`.wav`, `.flac`, `.mp3`, `.ogg`, `.cu8`, `.cs8`, `.iq`) anywhere else in the repo; `test_recordings_are_ignored_wherever_they_are_saved` checks it. The repo's decoder tests stay synthetic, so ISC-15, ISC-17 and ISC-66 are proven by a local run against Jet's clips, recorded as evidence here, and a fresh clone skips them.
- Open: CI-V address (likely 8Ch) and baud; squelch and S-meter read support; which CI-V commands set DV mode, RPT1, RPT2 and UR on the ID-5100A, and whether its Sub band can run DV; which radios get drivers after the ID-5100A; whether CI-V works over the UT-133 Bluetooth module; implementation language for the SDR/DSP parts (the listings store is Python; Python is the likely fit for the rest, not yet decided); whether to retire `tools/rb_pull.py` and its tests now that the API is closed to Repeater Scout; whether the phone view only shows information or can also tune the radio (Jet: he might want to "press a target on the map on our route and choose 'tune in'"). His phone already rides in a dash holder in portrait, which he sees as a safe way to engage. What it adds over the accept button is picking a target other than the proposed one. Picking a pin and then choosing "tune in" is two aimed touches, so the design pack weighs it against the one-glance, one-button principle, and the hands-free laws on the route (Oregon, California, Nevada, Arizona) differ on touching even a mounted phone while driving. If it can tune, that request goes through the same retune safety as the accept button (ISC-8 to ISC-10), works only in full mode, and the design pack decides who may use it in motion. The hotspot is open, so anyone nearby can reach the phone view: a tune-in control would also have to refuse a phone that isn't the operator's.

# Repeater Scout's software

Repeater Scout runs on the Pi as one Python service, `scout.daemon`. It uses only Python's standard library, plus numpy for the SDR's arithmetic. The heavy signal work runs in other programs: `rtl_tcp` streams the SDR's samples, and whisper.cpp transcribes voice IDs.

## How it fits together

Once a second, the daemon gathers what its edges collected and hands it to the core, `scout/core.py`. The core returns what the head unit and the phone view should show, and which buzzer pattern to play.

| Edge | Module | What it brings in |
|------|--------|-------------------|
| GPS | `scout/position.py` | The latest fix from gpsd. A fix older than 30 s counts as no position (ISC-12). |
| Radio | `scout/supervisor.py`, `scout/radio/` | Collect mode without a radio, full mode when one answers (ISC-51, ISC-52). The ID-5100A's driver is `scout/radio/id5100.py`; [civ.md](civ.md) has its commands and the band-swap check for the bench. Every other radio goes through Hamlib with `scout/radio/hamlib.py` ([radios.md](radios.md)). |
| SDR | `scout/sdr.py`, `scout/listen.py` | Which listings' outputs carry a signal, for how long the SDR listened to each, whether it was blinded, and a closer listen to carriers that need confirming. |
| ID and tone | `scout/confirm.py`, `scout/idconfirm/`, `scout/dstar.py` | CTCSS tones, CW and voice IDs (whisper.cpp), and D-STAR headers, matched to listings ([dstar.md](dstar.md)). |
| Head unit | `scout/headunit.py`, `scout/headunit_link.py`, `headunit/` | Button presses in; screens, lights and buzzer patterns out. The firmware and its bench buzzer test are in `headunit/` ([headunit.md](headunit.md)). |
| Phone view | `scout/phoneview/` | A web page over the hotspot, with an offline map from `tools/fetch_map.sh`; a paired phone can tune the radio from it ([phoneview.md](phoneview.md)). |
| Routes | `scout/routes.py` | The roads you drive, drawn in Google My Maps. Each import is checked against them, and the map covers a corridor along them ([data-setup.md](data-setup.md)). |

The core holds the logic:

- `scout/observations.py` logs every pass through a listing's coverage as heard or silent, with position (ISC-13, ISC-21, ISC-54, ISC-56). Heard needs a decoded ID or tone, or a signal twice at least a minute apart: a lone blip isn't a repeater.
- `scout/liveness.py` scores each listing from those passes across trips (ISC-22, ISC-23).
- `scout/proposer.py` picks the best confirmed repeater ahead that your radio can use (ISC-10, ISC-55, ISC-64, ISC-69).
- `scout/subband.py` puts an accepted repeater on the radio only when that band is quiet and you haven't just transmitted (ISC-8, ISC-9). The band is the one you aren't talking on, unless the config says otherwise (ISC-84). It also puts the repeater back after the radio has been off (ISC-85).
- `scout/driveend.py` starts the shutdown countdown when the drive ends (ISC-29, ISC-41, ISC-42).

`scout/state.py` defines the snapshot the screens draw from; its phases map one to one onto the screens in the approved G1 design pack.

Your data lives in `data/`, which git ignores:

- `data/routes/`: your saved routes ([data-setup.md](data-setup.md)).
- `data/listings.sqlite`: your RepeaterBook listings ([data-setup.md](data-setup.md)).
- `data/map.pmtiles`: the offline map along your routes.
- `data/observations.sqlite`: everything Repeater Scout has heard and when. Re-importing listings never touches it.

## Settings

The service reads `~/.config/repeater-scout/config.toml`. [`pi/config.example.toml`](../pi/config.example.toml) lists every setting with its default; the install script copies it into place. An unknown setting stops the service with a message naming it, rather than being silently ignored.

The first thing to set is your radio, under `[radio]`: its `model`, and the `device` it's connected to. [radios.md](radios.md) walks through both. Without a device, Repeater Scout runs in collect mode.

## Installing the service

On the Pi, with build guide step 3 done (rtl-sdr, gpsd, chrony) and a route imported:

```bash
cd ~/repeater-scout/pi
sudo ./scout-install.sh
```

It installs two services, `rtl-tcp` and `repeater-scout`, and a polkit rule that lets your account power the Pi off at the end of a drive. Then:

- `systemctl status repeater-scout` shows whether it's running.
- `journalctl -u repeater-scout -f` follows its log.

## Running the tests

From the repo:

```bash
python3 -m unittest discover -s tests
```

The SDR tests need numpy and skip without it. On the Pi, `sudo apt install python3-numpy` provides it. On a Mac, put it in a virtual environment with `uv venv .venv` and `uv pip install --python .venv/bin/python numpy`, then run the tests with `.venv/bin/python`.

The shared radio driver's tests run against a stand-in for Hamlib's `rigctld`. Where Hamlib 4.7 or later is installed, they also run against the real one, driving its own simulated radio and the CI-V simulator.

The tests use made-up repeaters only: no RepeaterBook data lives in the repo (ISC-50). `tests/test_core.py` replays one synthetic drive in collect mode and in full mode and checks both log the same data (ISC-53). `tests/test_daemon.py` runs the real service against a fake gpsd and a fake rtl_tcp.

## Exporting to the radio

```bash
python3 -m scout.export_radio --out /path/to/sd-card
```

This writes the repeaters Repeater Scout has confirmed as an ID-5100A memory-channel file and a repeater list for its DR Near Repeater search (ISC-26).

## After a drive

`python3 -m scout.report` lists the trips logged, the repeaters heard and confirmed, and the listings silent on three or more passes and never heard (ISC-23).

## Watching it with no hardware

`python3 tools/demo_drive.py` drives a simulated truck along your own route. Stand-ins for gpsd and rtl_tcp run as their own process, and they put every repeater within 25 km on the air with its listed tone. The real service runs against them in collect mode, with its own log in `data/demo-observations.sqlite`, and the phone view is at `http://scout.local:8080/`. On the scout, a 5-minute run confirms repeaters by CTCSS and proposes them.

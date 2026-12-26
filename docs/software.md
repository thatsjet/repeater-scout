# Repeater Scout's software

This page is for developers. Repeater Scout runs on the Pi as one Python service, `scout.daemon`. It uses Python's standard library, plus numpy for the SDR's arithmetic. The heavy signal work runs in other programs: `rtl_tcp` streams the SDR's samples, and whisper.cpp transcribes voice IDs.

## How it fits together

Once a second, the daemon gathers what its edges collected and hands it to the core, `scout/core.py`. The core returns what the phone view shows.

| Edge | Module | What it brings in |
|------|--------|-------------------|
| GPS | `scout/position.py` | The latest fix from gpsd. A fix older than 30 s counts as no position. |
| Time zone | `scout/timezone.py` | The zone the GPS puts the Pi in, looked up offline. Two checks in a row, 30 s apart, switch the Pi to it. |
| Radio | `scout/supervisor.py`, `scout/radio/` | Collect mode without a radio, full mode when one answers. Every radio goes through Hamlib with `scout/radio/hamlib.py` ([radios.md](radios.md)). |
| SDR | `scout/sdr.py`, `scout/listen.py` | Which listings' outputs carry a signal, how long the SDR listened to each, whether it was blinded, and a closer listen to carriers that need confirming. |
| ID and tone | `scout/confirm.py`, `scout/idconfirm/`, `scout/dstar.py` | CTCSS tones, CW and voice IDs, and D-STAR headers, matched to listings ([dstar.md](dstar.md)). |
| Phone view | `scout/phoneview/` | A web page over the hotspot, with an offline map. A paired phone can tune the radio from it ([phoneview.md](phoneview.md)). |
| Routes | `scout/routes.py` | The roads you drive. Each import is checked against them, and the map covers a corridor along them ([data-setup.md](data-setup.md)). |

The core holds the logic:

- `scout/daemon.py` starts the log's session once GPS or internet time has set the clock. The Pi has no clock battery, so it starts with an old date. Until then the map, the proposals and Tune work, and nothing is logged.
- `scout/observations.py` logs every pass through a listing's coverage as heard or silent, with position. Heard needs a decoded ID or tone, or a signal twice at least a minute apart, because a lone blip isn't a repeater.
- `scout/liveness.py` scores each listing from those passes across trips. It leaves out noise from the vehicle: a signal whose strength changes less than 1 dB from one spot to the next, over 5 km or more. A repeater's signal rises and falls as you drive. A decoded ID or tone overrides this. The log keeps the noise, so changing the rule changes every past trip too.
- `scout/proposer.py` picks the best confirmed repeater ahead that your radio can use.
- `scout/subband.py` puts a repeater on the band selected on the radio, as soon as you press Tune, unless you're transmitting. After the radio has been off, it sends the repeater's mode, offset and tone again if the band is still on its frequency.
- `scout/driveend.py` starts the shutdown countdown when the drive ends.

`scout/state.py` defines the snapshot the phone view draws from.

Your data lives in `data/`, which git ignores:

- `data/routes/`: your saved routes.
- `data/listings.sqlite`: your RepeaterBook listings.
- `data/map.pmtiles`: the offline map along your routes.
- `data/observations.sqlite`: everything Repeater Scout has heard and when. Importing listings again never touches it.
- `data/phones/`: the phones paired to tune.

## Settings

The service reads `~/.config/repeater-scout/config.toml`. [`pi/config.example.toml`](../pi/config.example.toml) lists every setting with its default, and `pi/scout-install.sh` copies it into place. An unknown setting stops the service with a message that names it.

## Installing the service

[Build guide step 5](build-guide.md#5-install-repeater-scout) runs the scripts in `pi/`. `pi/scout-install.sh` installs two services, `rtl-tcp` and `repeater-scout`, and a polkit rule that lets your account power the Pi off at the end of a drive and set its time zone.

- `systemctl status repeater-scout` shows whether it's running.
- `journalctl -u repeater-scout -f` follows its log.

## Updating

```bash
cd ~/repeater-scout
git pull
sudo systemctl restart repeater-scout
journalctl -u repeater-scout -f
```

Your data and settings stay as they are. An update can drop a setting, and then the service stops with a message that names it. Delete that line from the config and restart. If the log says Scout couldn't set the time zone, run `sudo pi/scout-install.sh` once: an update that needs a new permission gets it there. `git log -1` shows the version you have.

## Voice IDs

Repeater Scout reads spoken repeater IDs with whisper.cpp's `whisper-cli` and its `tiny.en` model. Without them it skips voice IDs and still confirms repeaters by Morse ID, tone and D-STAR header. To build them where Repeater Scout looks, `~/whisper.cpp`:

```bash
sudo apt install -y build-essential cmake
git clone https://github.com/ggml-org/whisper.cpp.git ~/whisper.cpp
cd ~/whisper.cpp
cmake -B build
cmake --build build -j 4 --config Release
sh ./models/download-ggml-model.sh tiny.en
```

To use another location, set `whisper_cli` and `whisper_model` under `[paths]` in the config. On the Pi, `tiny.en` transcribed a 30 s clip in about 4 s. `base.en` took about 9 s and `small.en` about 28 s.

## Running the tests

From the repo:

```bash
python3 -m unittest discover -s tests
```

To run one file, add `-p test_cw.py`. Some files don't load any other way.

The SDR tests need numpy and skip without it. On the Pi, `sudo apt install python3-numpy` provides it. On a Mac, put it in a virtual environment with `uv venv .venv` and `uv pip install --python .venv/bin/python numpy`, then run the tests with `.venv/bin/python`.

The shared radio driver's tests run against a stand-in for Hamlib's `rigctld`. Where Hamlib 4.7 or later is installed, they also run against the real one, driving its own simulated radio and the CI-V simulator.

The tests use made-up repeaters only, and no RepeaterBook data lives in the repo. `tests/test_core.py` replays one synthetic drive in collect mode and in full mode and checks that both log the same data. `tests/test_daemon.py` runs the real service against a fake gpsd and a fake rtl_tcp.

## Exporting to the radio

```bash
python3 -m scout.export --out repeaters.csv
```

This writes the FM repeaters Repeater Scout has confirmed, and hasn't found silent, as a [CHIRP](https://chirpmyradio.com) CSV file. Open it in CHIRP, copy its memories into your radio's, and upload them. Each memory is named by the repeater's callsign, with its place in the comment, and carries its listed tone. D-STAR repeaters aren't included, because CHIRP doesn't read D-STAR routing from a CSV file.

## After a drive

`python3 -m scout.report` lists the trips logged, the repeaters heard and confirmed, the listings silent on three or more passes and never heard, and the ones whose signal was only noise.

## Watching it with no hardware

`python3 tools/demo_drive.py` drives a simulated vehicle along your own route. Stand-ins for gpsd and rtl_tcp run as their own process, and they put every repeater within 25 km on the air with its listed tone. The real service runs against them in collect mode, with its own log in `data/demo-observations.sqlite`. The phone view is on port 8080, such as `http://scout.local:8080/`. On the Pi, a 5-minute run confirms repeaters by CTCSS and proposes them.

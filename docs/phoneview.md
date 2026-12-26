# The phone view

The phone view is a web page the Pi serves over its open `scout` hotspot. A phone that joins the hotspot sees an offline map of where the vehicle is, which way it's heading, and the target repeaters ahead, each with the date it was last heard. It needs no internet. The page, its map library, its font and the map itself all come from the Pi.

Anyone nearby can join the open hotspot and look. Only a paired phone can act. A repeater's card has a Tune radio button, which tunes the band selected on the radio, and the Call button does the same for a calling frequency.

The code is in `scout/phoneview/`. `server.py` serves the page and the state, `static/` holds the page, and `attach` in `__init__.py` starts the server for the daemon.

## Pairing a phone

Each phone pairs once, with a code made on the Pi for that phone alone.

1. On the Pi, in the repo folder, make a code and name the phone it's for:

   ```
   python3 -m scout.pairing new Pixel
   ```

   It prints six digits. The code works once, within 10 minutes. A second code for the same name ends the first.

2. On the phone, open a repeater's card and press Tune radio. Enter the code and press Pair.

The phone gets a key of its own, keeps it, and doesn't ask again. To see the paired phones and the codes not used yet, run `python3 -m scout.pairing list`. To unpair one, run `python3 -m scout.pairing remove Pixel`. Its next Tune is refused, and the page asks for a new code.

The Pi keeps one file per phone in `data/phones`, holding a hash of its key, never the key itself. The server answers every method except GET and HEAD with 405, with two exceptions. `POST /api/pair` trades a code in its `X-Scout-Code` header for a key, and `POST /api/tune` tunes for a key it knows, sent in `X-Scout-Key`, to the `listing_id` or `calling_hz` in its body. Five wrong codes within ten minutes lock pairing for ten minutes. Phones already paired still tune.

**What pairing doesn't protect.** The hotspot has no password and the page is plain HTTP, so a phone's key crosses the air with every tune. Someone nearby capturing Wi-Fi traffic can copy it and tune your radio until you remove that phone. Tuning never keys the radio, so the most a copied key can do is put the band selected on your radio on another repeater.

## What the page shows

The page is for a phone held upright in a dash mount. Everything needed while driving is at least 27 px, which makes capitals 3 mm tall on an iPhone, so it reads without reading glasses. Only the two data credits are smaller. From the top:

- **Map.** The vehicle is a white arrow pointed along its GPS track. Up to four targets ahead are pins: the proposed one amber and larger, the others white, and hollow if never heard. Repeaters at one site share a pin, with "+2" after its frequency for two more. Every other repeater in range is a dot: green once the scout has heard it (a decoded ID or tone, or a signal twice a minute apart, never a lone blip), larger the more separate times it's been heard on every trip, up to full size at 50, and small and hollow until then. Pins and dots are labelled with their frequencies where there's room. The proposal is labelled first, and a label that would cover another label, a pin or a green dot is left off. The map zooms to fit the arrow and the pins until you pinch or drag it; then it stays where you put it until you press Fit.
- **Status.** Beside the logo, only when something needs saying: "Connecting", "Not logging" until the Pi has the right date, "Bench" for the bench position, or "No map" when `data/map.pmtiles` is missing.
- **Call.** In the top right corner. It opens a card with a button for each calling frequency: 146.520 for 2 m and 446.000 for 70 cm, unless `calling_mhz` under `[phoneview]` in the config says otherwise. A press tunes it as simplex FM with no tone. It needs no GPS fix. The card leaves out a frequency the radio can't use, and without a radio it still shows them, to dial by hand. Once you've moved the map, Fit sits under Call.
- **The proposal.** Its frequency and offset in large amber type, its town, its site, then the distance, the tone and the date last heard.
- **The other targets,** nearest first: frequency, offset and distance, then the town and the date last heard, or "never".

Tapping a dot or pin on the map, the proposal, or a row in the list slides a card up over the list, so the map stays in view. It has the frequency, offset, place, distance and direction, tone, callsign, when it was last heard and how many times in all. Above the Tune radio button, a line asks you to select the band to tune on the radio first. After a press the button reads "Tuning…", then turns green with "✓ Tuned" once the radio has taken it, and two seconds later the card closes. If the scout hasn't said so within 15 s, the card says to check the radio. While the scout waits for the radio, the card says "Waiting: you're transmitting" or "Waiting for the radio".

A GPS fix older than 30 s counts as no position. With no position, the arrow leaves the map and the map dims. A red card reads "No position" and says how old the fix is, and every distance shows "—".

The page asks for the state every 2 s. Between answers it keeps ageing the fix, so the no-position state appears within half a second of the fix passing 30 s. If the phone hears nothing from the scout for 10 s, the card reads "Not connected".

Without a map file, or on a phone where the map library can't run, the pins and the arrow sit on a plain dark background in their true positions relative to each other. The list works the same.

## What the server serves

| Path | What it is |
| --- | --- |
| `/` and the files in `scout/phoneview/static/` | The page. Paths that lead outside that folder get 404. |
| `/map.pmtiles` | `data/map.pmtiles`, with HTTP range requests, which the map reader uses to fetch only the tiles it draws. 404 when the file is missing. |
| `/api/state` | The JSON below, built from the latest `ScoutState`. Never cached. 503 until the daemon takes its first step. |

`/api/state` holds these fields:

| Field | Meaning |
| --- | --- |
| `fix_age_s` | Age of the latest GPS fix in seconds, or `null` with no fix since the scout started. |
| `bench` | `true` while the position is the configured bench position, not a GPS fix. |
| `stale_after_s` | `30`. A fix older than this is no position. |
| `no_position` | `true` when there's no position to show. |
| `position` | `lat`, `lon` and `track_deg`, or `null` when `no_position` is `true`. |
| `targets` | Up to four targets ahead, nearest first. The proposal is always among them. |
| `radio` | `"full"` when the radio answers, so Tune works, or `"collect"` without it. |
| `tune` | The last Tune, while it waits for the radio and just after it lands, or `null`. |
| `nearby` | Every listing in range, for the map's dots. Empty when `no_position` is `true`. |
| `calling_hz` | The calling frequencies the radio can use, in Hz. |
| `logging` | `false` until GPS or internet time has set the Pi's clock, when logging starts. |

Each target has `listing_id`, `output_hz`, `offset` (`"+"`, `"−"` or `""`), `mode`, `tone` as listed (such as `"136.5"` or `"D023"`), `name`, `callsign` (`null` if none is listed), `lat`, `lon`, `distance_m` and `bearing_deg` (both `null` with no position), `last_heard` (an ISO 8601 date, or `null` if never heard) and `proposed`.

`tune` has the `listing_id` or the `calling_hz` it's for (the other is `null`), `state` (`"tuned"` or `"waiting"`), the `reason` it's waiting, such as `"transmitting"` (else `null`), and `tone` (`"confirmed"`, `"unconfirmed"` or `"none"`).

Each nearby listing has `listing_id`, `lat`, `lon`, `output_hz`, `name`, `offset`, `tone`, `mode`, `callsign`, `distance_m`, `bearing_deg`, `heard` (heard on this pass or an earlier trip), `heard_now` (heard since the scout started), `last_heard` (the last earlier trip it was heard on) and `times_heard` (separate signals on its output, over every trip, without the noise).

## The offline map

The map is a Protomaps extract of OpenStreetMap, cut to a corridor along your saved routes by `tools/fetch_map.sh`. [Setting up your routes](data-setup.md#8-fetch-the-offline-map), step 8, walks through fetching it. Until it's fetched, the page says "No map".

The map data is © OpenStreetMap contributors, under the [Open Database License](https://www.openstreetmap.org/copyright). The basemap is built by [Protomaps](https://protomaps.com). The page shows the OpenStreetMap credit on the map, and the script prints both credits after each download.

## Open the page

The daemon (`scout/daemon.py`) starts the phone view with `scout.phoneview.attach`. The `[phoneview]` section of your config file sets it: `enabled` (default `true`), `bind` (default `0.0.0.0`) and `port` (default `80`). `pi/repeater-scout.service` lets the daemon listen on port 80 without running as root. If the phone view can't listen, the daemon logs a warning and runs on without it.

On the road, join `scout` from the phone and open `http://10.42.0.1/`. NetworkManager gives a shared hotspot the address 10.42.0.1 unless told otherwise, and `pi/scout-hotspot.nmconnection` sets no address. At home, where the Pi is on your Wi-Fi, open `http://scout.local/` from a phone on the same network.

To watch the page with no hardware, run the simulated drive. It needs numpy and an imported route:

```bash
python3 tools/demo_drive.py
```

It serves the phone view on port 8080. On the computer that runs it, open `http://localhost:8080/`.

## Update the vendored files

The page loads its third-party files from `scout/phoneview/static/vendor/`, each from its official npm package with its license beside it:

| Folder | What | License |
| --- | --- | --- |
| `maplibre-gl-6.22.0` | MapLibre GL JS, which draws the map, and its worker | BSD-3-Clause |
| `pmtiles-4.5.0` | The pmtiles reader, which fetches tiles from `/map.pmtiles` | BSD-3-Clause, and MIT for the copy of fflate inside it |
| `atkinson-hyperlegible-5.3.1` | Atkinson Hyperlegible, regular and bold | SIL Open Font License 1.1 |

`tools/vendor_phoneview.sh` fetches them again. Rerun it with the same versions, and a clean `git status` afterwards shows that the committed files are the upstream releases. To move to a new release, change the version in the script, run it, and change the folder names in `index.html`, `style.css` and `app.js`. The server caches the vendored files for a year, so each new release needs a new folder name.

## What still needs the hotspot and a phone

The tests in `tests/test_phoneview.py` cover the server and `attach`. Where Chrome or Chromium is installed, they also load the page in it, headless. These checks need the Pi, its hotspot and a real phone:

- **The hotspot from the driver's seat.** With the Pi's case closed, join `scout` from the driver's seat and open `http://10.42.0.1/`. Time it from boot, and from losing the saved networks.
- **Nothing leaves the Pi.** With the phone's mobile data off, the map, the arrow, the heading and the list all draw. Connect the phone to a Mac and use Safari's Web Inspector to confirm that no request leaves the Pi. The page's Content-Security-Policy already blocks any other origin.
- **Updates and stale fixes.** Feed a replayed GPS track. Check that the page updates at least every 5 s, and shows no position within 1 s of the fix passing 30 s. In headless Chrome the card appeared 151 to 314 ms after the fix passed 30 s, over three runs.
- **The map in the phone's browser.** MapLibre needs WebGL and a module worker started from a `blob:` URL. Only desktop Chrome has drawn it so far. If the map stays blank on the phone, the pins and the list still show.
- **Fit in the dash holder.** Check whether the list shows without scrolling under the browser's toolbars, and whether the text reads in daylight and at night.
- **First load over the hotspot.** The page and its files come to about 1.8 MB on first load, then the browser caches the vendored files. Tiles come from the NVMe as the map needs them.

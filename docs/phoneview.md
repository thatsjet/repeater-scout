# The phone view

The phone view is a web page the Pi serves over its open `scout` hotspot. A phone that joins the hotspot sees an offline map of where the truck is, which way it's heading, and the target repeaters ahead, each with the date it was last heard (ISC-60, ISC-61). It needs no internet. The page, its map library, its font and the map itself all come from the Pi.

The view only reads. Anyone near the truck can join the open hotspot, so the page has no controls, and the server answers every method except GET and HEAD with 405. Alerts and tuning stay on the head unit, which works the same with no phone joined (ISC-62).

The code is in `scout/phoneview/`. `server.py` serves the page and the state, `static/` holds the page, and `attach` in `__init__.py` starts the server for the daemon.

## What the page shows

The screens are the ones approved in the G1 design pack. From the top:

- **Header.** "Repeater Scout", and on the right the age of the GPS fix followed by "offline map", or by "no map" when `data/map.pmtiles` is missing. The right side turns red when there's no position.
- **Map.** The truck is a white arrow pointed along its GPS track. Up to four targets ahead are pins labelled with frequency, offset and place. The proposed target is amber, the others are white, and a target never heard is a hollow pin labelled "never heard". Repeaters at one site share a pin, labelled for the proposal or else the nearest of them, with "and 2 more" after its frequency. The map zooms to fit the truck and the pins, and it takes no touches. "© OpenStreetMap contributors" sits in its bottom-right corner whenever it draws the map.
- **Heading bar.** "Heading north · 61 mph", from the GPS track and speed.
- **AHEAD ON YOUR ROUTE.** One row per target: the distance, the frequency and offset, then the place, the tone and the date last heard. The proposal's distance is amber, and its row carries an amber PROPOSED tag.
- **Footer.** "View only. Alerts and tuning stay on the head unit." and "Data courtesy of RepeaterBook.com."

A GPS fix older than 30 s counts as no position (ISC-12). With no position, the truck leaves the map and the map dims. A red card reads "No position" and says how old the fix is. The heading bar reads "Heading unknown", the list heading reads "ON YOUR ROUTE · DISTANCES NEED GPS", and every distance shows "—".

The page asks for the state every 2 s. Between answers it keeps ageing the fix, so the no-position state appears within half a second of the fix passing 30 s. If the phone hears nothing from the scout for 10 s, the header and the card read "Not connected".

Without a map file, or on a phone where the map library can't run, the pins and the truck sit on a plain dark background in their true positions relative to each other. The list works the same.

## What the server serves

| Path | What it is |
| --- | --- |
| `/` and the files in `scout/phoneview/static/` | The page. Paths that lead outside that folder get 404. |
| `/map.pmtiles` | `data/map.pmtiles`, with HTTP range requests, which the map reader uses to fetch only the tiles it draws. 404 when the file is missing. |
| `/api/state` | The JSON below, built from the latest `ScoutState`. Never cached. 503 until the daemon takes its first step. |

`/api/state` holds these fields:

| Field | Meaning |
| --- | --- |
| `phase` | The `ScoutState` phase, such as `"proposing"` or `"no_position"`. |
| `fix_age_s` | Age of the latest GPS fix in seconds, or `null` with no fix since the scout started. |
| `stale_after_s` | `30`. A fix older than this is no position. |
| `no_position` | `true` when there's no position to show. |
| `position` | `lat`, `lon`, `speed_mps` and `track_deg`, or `null` when `no_position` is `true`. |
| `targets` | Up to four targets ahead, nearest first. The proposal is always among them. |

Each target has `listing_id`, `output_hz`, `offset` (`"+"`, `"−"` or `""`), `mode`, `tone` as listed (such as `"136.5"` or `"D023"`), `name`, `lat`, `lon`, `distance_m` (`null` with no position), `last_heard` (an ISO 8601 date, or `null` if never heard) and `proposed`.

## Get the offline map

The map is a Protomaps extract of OpenStreetMap. Protomaps publishes a build of the whole world every day, and `tools/fetch_map.sh` cuts your area out of the newest one with the `pmtiles` tool. It never touches OpenStreetMap's tile servers, whose policy forbids bulk downloads.

Before you start, import your listings ([Getting your repeater data](data-setup.md)). The script sizes the map to them.

1. At home, with internet, run the script from the repo on the Pi:

	```bash
	cd ~/repeater-scout
	tools/fetch_map.sh
	```

	The first run downloads the `pmtiles` tool from its GitHub release into `data/bin/` and checks it against a pinned SHA-256.

2. Read the expected size, then answer `y` to download it:

	```text
	Map: Protomaps build 20261213, box -124.0050,32.7626,-110.5707,46.7387, zoom 0 to 12.
	Expected size: 217 MB (a 227 MB download).
	Download it to /home/you/repeater-scout/data/map.pmtiles? [y/N]
	```

	The script writes the map to `data/map.pmtiles`, where the phone view looks for it. Git leaves `data/` out of the repository. If you set `map_pmtiles` under `[paths]` in your config file, pass the same path to the script with `--out`.

To fetch the map on another computer, run the same command there, then copy the file to the Pi:

```bash
scp data/map.pmtiles <you>@scout.local:repeater-scout/data/
```

The box holds every repeater in `data/listings.sqlite`, plus 0.25 degrees on each side (about 25 km). To change the box or the detail, use these options:

| Option | Effect |
| --- | --- |
| `--bbox MIN_LON,MIN_LAT,MAX_LON,MAX_LAT` | Use this box instead of the listings. |
| `--margin DEGREES` | Widen the listings' box by this much on each side. |
| `--maxzoom N` | Most detailed zoom, default 12. Each level up made the map two to three times larger in the dry runs below. |
| `--build YYYYMMDD` | Use this day's build. Protomaps keeps daily builds for one week. |
| `--out PATH` | Write the map somewhere other than `data/map.pmtiles`. |
| `--yes` | Download without asking. |

For a route from Oregon to Arizona (the box above), the script's dry runs gave 41 MB at zoom 10, 85 MB at zoom 11, and 217 MB at zoom 12. Zoom 12 shows the streets in a town.

To refresh the map, run the script again. It downloads beside the old map and swaps the new one in only when it's complete, so a failed run leaves the old map in place.

The map data is © OpenStreetMap contributors, under the [Open Database License](https://www.openstreetmap.org/copyright). The basemap is built by [Protomaps](https://protomaps.com). The page shows the OpenStreetMap credit on the map, and the script prints both credits after each download.

## Open the page

The daemon (`scout/daemon.py`) starts the phone view with `scout.phoneview.attach`. The `[phoneview]` section of your config file sets it: `enabled` (default `true`), `bind` (default `0.0.0.0`) and `port` (default `80`). `pi/repeater-scout.service` lets the daemon listen on port 80 without running as root. If the phone view can't listen, the daemon logs a warning and runs on without it (ISC-62).

On the road, join `scout` from the phone and open `http://10.42.0.1/`. NetworkManager gives a shared hotspot the address 10.42.0.1 unless told otherwise, and `pi/scout-hotspot.nmconnection` sets no address.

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

- **ISC-58, the phone half.** With the case closed, join `scout` from the driver's seat and open `http://10.42.0.1/`. Time it from boot, and from losing the saved networks.
- **ISC-60.** With the phone's mobile data off, the map, the truck, the heading and the list all draw. Connect the phone to a Mac and use Safari's Web Inspector to confirm that no request leaves the Pi. The page's Content-Security-Policy already blocks any other origin.
- **ISC-61.** Feed a replayed GPS track. Check that the page updates at least every 5 s, and shows no position within 1 s of the fix passing 30 s. In headless Chrome the card appeared 151 to 314 ms after the fix passed 30 s, over three runs.
- **The map in the phone's browser.** MapLibre needs WebGL and a module worker started from a `blob:` URL. Only desktop Chrome has drawn it so far. If the map stays blank on the phone, the pins and the list still show.
- **Fit in the dash holder.** Check whether the list shows without scrolling under the browser's toolbars, and whether the text reads in daylight and at night.
- **First load over the hotspot.** The page and its files come to about 1.8 MB on first load, then the browser caches the vendored files. Tiles come from the NVMe as the map needs them.

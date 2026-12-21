# Setting up your routes

Repeater Scout works from the routes you drive. You draw each route once, in Google My Maps, and that route decides everything else: the repeaters you load from RepeaterBook come from a search along the same roads, the import checks them against it, and the offline map covers a corridor along it. Save as many routes as you drive, such as one road out and another home: every import is checked against all of them, and one map covers them all. This guide takes you from a fresh clone to a route that's ready to drive.

## What you need

- A Google account, for [Google My Maps](https://www.google.com/mymaps). A GPX file from any other mapping tool works too.
- A computer with a web browser, to draw the route and download the exports.
- Your Repeater Scout Pi, set up through [step 5 of the build guide](build-guide.md#5-install-repeater-scout) and on your home network.
- A payment card for RepeaterBook Plus. It cost $2.99 for a month, or $19.99 for a year, in December 2026, and it renews automatically until you cancel.

## 1. Draw the route in Google My Maps

1. Go to [google.com/mymaps](https://www.google.com/mymaps) and click **Create a new map**. Name the map after the route, such as "OR-AZ". The name becomes the file's name, and Repeater Scout names the route after the file.
2. Click **Add directions**, under the search box. Enter where you start in A and your first stop in B. **Add destination** adds the next one after the last, so add the rest in driving order, ending with your destination. To fix the order, drag a stop up or down the list.
3. Check the line follows the roads you drive. Where it doesn't, add a stop on the road you take. If My Maps won't take another destination, click **Add directions** again for a second layer that starts where the first one ends.
4. Open the map's menu (⋮, beside its name) and click **Export to KML/KMZ**. Leave **Keep data up to date with network link KML** unchecked: that file holds only a link to Google, not your route. KML and KMZ both work. Click **Download**.

A GPX file works in place of the My Maps export, such as a route planned in another tool or a track you recorded on an earlier drive.

## 2. Add the route on the Pi

On the Pi, make Repeater Scout's `exports` folder. Git leaves that folder out of the repository, so a fresh copy doesn't have it:

```bash
mkdir -p ~/repeater-scout/exports
```

From your computer, copy the route's file into it:

```bash
scp OR-AZ.kmz <you>@scout.local:repeater-scout/exports/
```

Then, on the Pi, add it:

```bash
cd ~/repeater-scout
python3 -m scout.routes add exports/OR-AZ.kmz
```

It saves the route in `data/routes/` and names its stops, ready for the next steps. For example:

```text
Saved route or-az (1,950 km) in /home/<you>/repeater-scout/data/routes/or-az.geojson.
Its stops, in order: Portland, OR; Reno, NV; Tucson, AZ.
Next, run RepeaterBook's Route Search with the same stops and import its exports (docs/data-setup.md).
```

To name the route something other than the file's name, add `--name`, such as `--name or-az`.

## 3. Subscribe to RepeaterBook Plus

Repeater Scout's repeaters come from RepeaterBook. RepeaterBook declined to let Repeater Scout fetch them for you, and its terms don't allow anyone to pass its data on. So every Repeater Scout user exports their own listings under their own RepeaterBook Plus account, and keeps them on their own Pi.

Sign up at [repeaterbook.com/rbplus](https://www.repeaterbook.com/rbplus/). Read Plus's Terms of Use while you're there: they're what you agree to, and they govern what you may do with the exports (see [The data's terms](#the-datas-terms) below).

## 4. Run a Route Search with the same stops

Route Search is a Plus feature. For each route:

1. Enter the start, the stops and the destination that `scout.routes add` listed, in the same order. RepeaterBook can still choose a different road from My Maps: for one Oregon to Arizona trip, My Maps took I-5 and I-10 and RepeaterBook went through Nevada. If the import's route check (step 7) shows most of the road with no repeater, search again with towns along your road added as waypoints.
2. Set the corridor, from 10 to 50 miles each side of the road.
3. Pick the bands and modes your radio can use. Repeater Scout loads everything in the export, so this is your choice to make.

Route Search lists only the repeaters RepeaterBook shows as open and on the air.

## 5. Export it twice

From the same Route Search results, one right after the other, without changing the search in between:

1. **CSV.** It carries each repeater's callsign, separate uplink and downlink tones, DCS codes, linked systems such as AllStar and EchoLink, and its county and state. It has no positions.
2. **Icom → Repeater Group List (near repeater)**, with Repeater Name set to "Near City", the comma separator, and tone squelch Off. It carries each repeater's position, and a D-STAR repeater's routing.

Repeater Scout needs both. It pairs their rows one to one, so it refuses a pair that came from different searches.

Name each route's two files after the route, for example `or-az.csv` and `or-az_groups.csv`. The group list can download under the same name every time (`rb_repeater_groups.csv`), so without new names a second route's file would replace the first.

## 6. Download everything before you cancel

RepeaterBook doesn't say what an account keeps after Plus lapses, so keep every export on your computer. Then cancel Plus if you don't plan to use it again. A month of Plus later on refreshes your routes (see [Refreshing your data](#refreshing-your-data)).

## 7. Import the repeaters on the Pi

From your computer, copy each route's two files into the Pi's `exports` folder:

```bash
scp or-az.csv or-az_groups.csv <you>@scout.local:repeater-scout/exports/
```

Then, on the Pi, import each route. The two files can come in either order:

```bash
cd ~/repeater-scout
python3 -m scout.listings import exports/or-az.csv exports/or-az_groups.csv
```

It reports what it loaded. For the Oregon to Arizona route this project was built on, that was:

```text
Imported 348 listings (348 new, 0 already there).
/home/<you>/repeater-scout/data/listings.sqlite now holds 348: 123 on 2 m, 225 on 70 cm.
By state: Oregon 144, Arizona 99, Nevada 79, Washington 23, California 3.
Data courtesy of RepeaterBook.com.
```

Then it checks the repeaters against each saved route: how much of the road has a repeater within 25 km (16 miles), and which stretches of 20 km or more have none. For example:

```text
Route or-az: a repeater is within 25 km (16 mi) of the road along 1,890 of its 1,950 km (97%).
  No repeater within 25 km of these stretches:
    km 1,204 to 1,264 (60 km), from 38.651,-118.402 to 38.214,-117.958
  If your RepeaterBook Route Search followed this road, they're just quiet. If it didn't, run it again with towns along this road added as waypoints (docs/data-setup.md, step 4).
```

A stretch with no repeater is a quiet road, or a sign the Route Search took a different road. If most of the route shows no repeaters, the search took another road: run it again with towns along your road added as waypoints (step 4).

The database is `data/listings.sqlite`, and git leaves `data/` out of the repository, so pulling an update never touches your listings. A repeater that's on two routes is stored once.

Repeater Scout reads the listings when it starts, so restart it after an import:

```bash
sudo systemctl restart repeater-scout
```

## 8. Fetch the offline map

The phone view's map is a Protomaps extract of OpenStreetMap. Protomaps publishes a build of the whole world every day, and `tools/fetch_map.sh` cuts a corridor along your saved routes out of the newest one with the `pmtiles` tool. It never touches OpenStreetMap's tile servers, whose policy forbids bulk downloads.

1. At home, with internet, run the script from the repo on the Pi:

	```bash
	cd ~/repeater-scout
	tools/fetch_map.sh
	```

	The first run downloads the `pmtiles` tool from its GitHub release into `data/bin/` and checks it against a pinned SHA-256.

2. Read the map's area and expected size, then answer `y` to download it. The area is 25 km either side of every saved route.

	The script writes the map to `data/map.pmtiles`, where the phone view looks for it. If you set `map_pmtiles` under `[paths]` in your config file, pass the same path to the script with `--out`.

To fetch the map on another computer, copy your `data/routes/` folder there, run the same command, then copy the map to the Pi:

```bash
scp data/map.pmtiles <you>@scout.local:repeater-scout/data/
```

To change the map's area or detail, use these options:

| Option | Effect |
| --- | --- |
| `--corridor-km KM` | Cover this far either side of each route, instead of 25 km. |
| `--bbox MIN_LON,MIN_LAT,MAX_LON,MAX_LAT` | Cover this box instead of the routes. It needs no saved route. |
| `--maxzoom N` | Most detailed zoom, default 12, which shows the streets in a town. Each level up made the map two to three times larger in dry runs. |
| `--build YYYYMMDD` | Use this day's build. Protomaps keeps daily builds for one week. |
| `--out PATH` | Write the map somewhere other than `data/map.pmtiles`. |
| `--yes` | Download without asking. |

To refresh the map, run the script again. It downloads beside the old map and swaps the new one in only when it's complete, so a failed run leaves the old map in place.

The map data is © OpenStreetMap contributors, under the [Open Database License](https://www.openstreetmap.org/copyright). The basemap is built by [Protomaps](https://protomaps.com).

## Adding, changing or removing a route

- **Another route:** follow steps 1, 2, 4, 5 and 7 for it, then fetch the map again (step 8). One map covers every saved route.
- **A changed route:** export it from My Maps again and add it under the same name. It replaces the saved one. Then fetch the map again.
- **A route you no longer drive:** run `python3 -m scout.routes remove or-az`, then fetch the map again. Its repeaters stay in your listings.

`python3 -m scout.routes list` shows each saved route, its stops, and how much of it your listings cover.

## If the import refuses

Nothing is written when an import is refused. The message says what's wrong:

| Message starts with | What happened | What to do |
|---------------------|---------------|------------|
| Missing the Icom Repeater Group List | You gave it only the CSV. | Export the group list from the same search (step 5) and import both. |
| Missing the CSV export | You gave it only the group list. | Export the CSV from the same search and import both. |
| … isn't a RepeaterBook CSV export or an Icom Repeater Group List | A file is some other export, such as a radio's memory channels. | Export the two formats in step 5. |
| … has N repeaters but … has M | The two files list different repeaters. | Export both again from one search, one right after the other. |
| Line N doesn't match | Row N lists a different frequency or callsign in each file. | Export both again from one search, one right after the other. |

`scout.routes add` refuses a file it can't read as a route, such as a My Maps export with **Keep data up to date** checked ("holds only a link to Google"). Nothing is saved; the message says what to do.

## Refreshing your data

Listings change, so refresh them now and then. Take another month of Plus, rerun your Route Searches, export as in step 5, and import as in step 7. Importing a route again updates each listing in place, so whatever Repeater Scout has learned about that repeater stays attached to it. A repeater that drops out of RepeaterBook stays in your database for now.

## The data's terms

The listings are RepeaterBook's: "Data courtesy of RepeaterBook.com." Plus's Terms of Use are what you agree to, so read them. They don't allow passing RepeaterBook's data on. Keep your exports and your listings database to yourself: don't commit them, post them or share them. Repeater Scout helps by keeping `exports/` and `data/` out of git, and it never sends your listings anywhere.

Your routes show where you drive, and often where you live. They stay on your Pi and your computer: git leaves `data/routes/` out of the repository, and ignores any `.kml`, `.kmz` or `.gpx` file anywhere in it.

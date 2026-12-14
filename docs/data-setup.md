# Getting your repeater data

Repeater Scout starts from RepeaterBook's listings for the routes you drive. RepeaterBook declined to let Repeater Scout fetch them for you, and its terms don't allow anyone to pass its data on. So every Repeater Scout user exports their own listings under their own RepeaterBook Plus account, and keeps them on their own Pi. This guide takes you from no account to a filled listings database.

## What you need

- A computer with a web browser, to sign up and download the exports.
- Your Repeater Scout Pi, set up through step 1 of the [build guide](build-guide.md) and on your home network.
- A payment card for RepeaterBook Plus. It cost $2.99 for a month, or $19.99 for a year, in December 2026, and it renews automatically until you cancel.

## 1. Subscribe to RepeaterBook Plus

Sign up at [repeaterbook.com/rbplus](https://www.repeaterbook.com/rbplus/). Read Plus's Terms of Use while you're there: they're what you agree to, and they govern what you may do with the exports (see [The data's terms](#the-datas-terms) below).

## 2. Run a Route Search for each route

Route Search is a Plus feature. For each route you drive:

1. Set the start, the destination and any stops along the way.
2. Set the corridor, from 10 to 50 miles each side of the road.
3. Pick the bands and modes your radio can use. Repeater Scout loads everything in the export, so this is your choice to make.

Route Search lists only the repeaters RepeaterBook shows as open and on the air.

## 3. Export each route twice

From the same Route Search results, one right after the other, without changing the search in between:

1. **CSV.** It carries each repeater's callsign, separate uplink and downlink tones, DCS codes, linked systems such as AllStar and EchoLink, and its county and state. It has no positions.
2. **Icom → Repeater Group List (near repeater)**, with Repeater Name set to "Near City", the comma separator, and tone squelch Off. It carries each repeater's position, and a D-STAR repeater's routing.

Repeater Scout needs both. It pairs their rows one to one, so it refuses a pair that came from different searches.

Name each route's two files after the route, for example `or-az.csv` and `or-az_groups.csv`. The group list can download under the same name every time (`rb_repeater_groups.csv`), so without new names a second route's file would replace the first.

## 4. Download everything before you cancel

RepeaterBook doesn't say what an account keeps after Plus lapses, so keep every export on your computer. Then cancel Plus if you don't plan to use it again. A month of Plus later on refreshes your routes (see [Refreshing your data](#refreshing-your-data)).

## 5. Import on the Pi

On the Pi, get Repeater Scout and make its `exports` folder. Git leaves that folder out of the repository, so a fresh copy doesn't have it:

```bash
git clone https://github.com/thatsjet/repeater-scout.git
mkdir -p ~/repeater-scout/exports
```

From your computer, copy each route's two files into it:

```bash
scp or-az.csv or-az_groups.csv <you>@scout.local:repeater-scout/exports/
```

Then, on the Pi, import each route. The two files can come in either order:

```bash
cd ~/repeater-scout
python3 -m scout.listings import exports/or-az.csv exports/or-az_groups.csv
```

It reports what it loaded. For the Oregon to Arizona route this project was built on, that was:

```
Imported 348 listings (348 new, 0 already there).
/home/<you>/repeater-scout/data/listings.sqlite now holds 348: 123 on 2 m, 225 on 70 cm.
By state: Oregon 144, Arizona 99, Nevada 79, Washington 23, California 3.
Data courtesy of RepeaterBook.com.
```

Import your other routes the same way. A repeater that's on two routes is stored once. The database is `data/listings.sqlite`, and git leaves `data/` out of the repository too, so pulling an update never touches your listings.

## If the import refuses

Nothing is written when an import is refused. The message says what's wrong:

| Message starts with | What happened | What to do |
|---------------------|---------------|------------|
| Missing the Icom Repeater Group List | You gave it only the CSV. | Export the group list from the same search (step 3) and import both. |
| Missing the CSV export | You gave it only the group list. | Export the CSV from the same search and import both. |
| … isn't a RepeaterBook CSV export or an Icom Repeater Group List | A file is some other export, such as a radio's memory channels. | Export the two formats in step 3. |
| … has N repeaters but … has M | The two files list different repeaters. | Export both again from one search, one right after the other. |
| Line N doesn't match | Row N lists a different frequency or callsign in each file. | Export both again from one search, one right after the other. |

## Refreshing your data

Listings change, so refresh them now and then. Take another month of Plus, rerun your Route Searches, export as in step 3, and import as in step 5. Importing a route again updates each listing in place, so whatever Repeater Scout has learned about that repeater stays attached to it. A repeater that drops out of RepeaterBook stays in your database for now.

## The data's terms

The listings are RepeaterBook's: "Data courtesy of RepeaterBook.com." Plus's Terms of Use are what you agree to, so read them. They don't allow passing RepeaterBook's data on. Keep your exports and your listings database to yourself: don't commit them, post them or share them. Repeater Scout helps by keeping `exports/` and `data/` out of git, and it never sends your listings anywhere.

# RepeaterBook API access request

**Status:** submitted 2026-12-03 through the "I develop or maintain a distributed app" form at https://www.repeaterbook.com/api/token_request.php. **Denied** (reported 2026-12-06): RepeaterBook found Repeater Scout too similar to its RepeaterBook Connect product. Their email said they weren't asking for Repeater Scout not to be built, only for it not to call the API for the data. Listings now come from each user's own RepeaterBook Plus export (see the README's [Repeater data](../README.md#repeater-data) section). This file stays as the record of what was asked.

This is a record of what was submitted, so follow-up questions can be answered consistently and the setup guide (ISA ISC-49) can build on it. The contact name and email came from the submitter's RepeaterBook account and aren't recorded here.

## What happens once it's approved

Repeater Scout becomes an approved distributed app. Every user, including the developer, then:

1. Logs in at repeaterbook.com and opens `/user/api_apps.php`.
2. Selects Repeater Scout and generates a token (it starts with `rbuapp_`). Copy it right away, because RepeaterBook shows it only once.
3. Sets `REPEATERBOOK_TOKEN` and `REPEATERBOOK_CONTACT` and runs `tools/rb_pull.py` for their own regions.

Distributed apps never get a shared `app_` token.

## Submitted answers

**Project / application name:** Repeater Scout

**Project website:** https://github.com/thatsjet/repeater-scout

**Application User-Agent:** `RepeaterScout/<version> (+https://github.com/thatsjet/repeater-scout; <user's contact email>)`
If RepeaterBook enforces this pattern, changing the project URL or the string's shape in `tools/rb_pull.py` needs their sign-off. A new version number is covered by the pattern.

**Primary RepeaterBook use:** Personal radio programming
**Who can use it:** Public users
**Estimated users:** 10
**Commercial status:** Non-commercial
**Implementation status:** Planned
**Source availability:** Open source
**Project categories:** Open-Source, Hobby/Personal

The form's required promises were accepted at submission: display "Data courtesy of RepeaterBook.com." and link back where practical, and never mirror, redistribute, bulk-export, re-serve, or use the data to build another directory, dataset, service or API without written permission.

### Application review details

Repeater Scout is an open-source, receive-only Raspberry Pi for a licensed ham's vehicle. It works out which 2 m and 70 cm analog repeaters along a route are actually on the air. It starts from the user's RepeaterBook listings, then confirms each repeater by hearing its CW or voice ID or decoding its tone, and keeps a heard/silent history across trips. It sets the radio's Sub band to the best confirmed repeater ahead, and the operator does all the talking. It never transmits on its own.

I'm building it for my own Oregon to Arizona drives (I-5 and US-93), where most of the route has no cell coverage. Other hams can build their own unit from the public repo; each one uses their own RepeaterBook token and pulls only their own area of operation.

The RepeaterBook part is a small home-side pull tool (tools/rb_pull.py in the repo). The rest of the project is in design.

User-Agent: the contact part is each user's own email, set when they configure the tool, so you can reach whoever is running it. The version number changes with releases; the rest of the string is fixed.

Because the Pi has to work offline in the vehicle, I'm also asking for written permission for each user to keep an offline copy of the 2 m and 70 cm analog listings for their own area on their own device, as described under Cache and retention.

### API workflow and data fields

Trigger: the user runs the pull tool by hand at home before a trip, naming the states or provinces in their area of operation (mine: OR, CA, NV, AZ). There is no background or scheduled fetching, and the in-vehicle unit never calls the API.

Requests: one GET to api/export.php per named region, with state_id and mode=analog. No callsign, city or wildcard searches. There is no "all of North America" option; the user must name each region. A typical run is 2 to 6 requests.

Results: whatever the region returns; no pagination is used. The tool keeps only analog listings between 144-148 MHz and 420-450 MHz and discards the rest. If a band or frequency filter is available, I'd use it so out-of-band listings are never sent.

Fields used: frequency, input frequency, PL/CTCSS uplink and TSQ downlink, callsign, latitude/longitude, nearest city, landmark, county, state, operational status, use, FM analog and bandwidth, last update, and RepeaterBook's state and repeater IDs as the key.

Use: the listings are the starting list Repeater Scout checks against what it actually hears, and the source of the tone and offset it sets on the user's own radio once a repeater is confirmed.

### Relationship to RepeaterBook

Repeater Scout doesn't search, map or list repeaters for anyone. It uses RepeaterBook as the starting list for one user's own radio, and its own work is receive-side checking: hearing a repeater's ID or tone before trusting a listing. It has no public directory, map, export or API, and it never shares listings between users. Users still go to RepeaterBook to browse, plan and look things up.

Over time Repeater Scout collects good evidence about listings that have gone silent or carry the wrong tone. If that's useful, I'm glad to pass it back through RepeaterBook's normal correction process.

### Credential handling and abuse prevention

Each user generates their own rbuapp_ token on RepeaterBook's API Apps page. No shared token exists or is embedded anywhere.

Storage: the token is read from an environment variable on the user's own computer or Pi. It is never passed on the command line, never written to the repo (the repo is public; a .gitignore and a test keep tokens and data out), and never logged or printed, including in error messages.

Transmission: HTTPS to www.repeaterbook.com only. The tool refuses any other host and does not follow redirects, so the token is never resent to another address.

Access: only the user who set it. Users can rotate or revoke it on RepeaterBook at any time.

Scraping prevention: the tool runs only by hand, only for regions the user names. It has no bulk or all-regions mode, no proxy, and nothing is exposed to other users.

### Rate and abuse controls

Concurrency: 1. Requests are strictly sequential.

Volume: one request per named region, with a 5 second pause between regions. A typical run is 2 to 6 requests, run by hand before a trip.

Pagination: none used.

Duplicates: each region is requested once per run; a region named twice is only requested once.

429: the tool waits for the Retry-After time (or 30 s, doubling, if none is given), retries at most 5 times, and gives up if asked to wait more than 15 minutes.

Auth, scope or User-Agent errors and any 3xx stop the whole run immediately with no retry. Any other error also stops the run.

### Cache and retention policy

Stored: yes, in a local SQLite file on the user's own computer or Pi, because the in-vehicle unit has no internet on most routes. Only the 2 m and 70 cm analog listings for the user's own named regions are kept.

How long: until the user's next pull of that region, which replaces it. Listings RepeaterBook no longer returns are deleted at that point. The user can delete the file at any time.

Who can read it: only the user, on their own device. It's never uploaded, shared between users, committed to the repo, or served to anyone.

Delivered elsewhere: only to the user's own radio, as a list of confirmed repeaters on its SD card for the radio's built-in nearby-repeater search.

Repeater Scout's own heard/silent observations are stored separately and are not RepeaterBook data.

I understand offline storage needs your written permission, and I'm asking for it with this request.

### Attribution and link-back plan

"Data courtesy of RepeaterBook.com." with a link to https://www.repeaterbook.com appears in the project README (already there), in the pull tool's output after every pull (already there), in the setup guide, and in the footer of the phone view wherever listing details are shown. The 2-inch dash screen, the spoken announcements and the radio's own memory list can't practically carry a credit line or link.

## Commitments this creates for the project

- **Credit line:** keep it in the README and the pull tool's output, and add it to the setup guide (ISC-49) and the phone view footer (G1 design pack).
- **Pull scope:** the tool pulls only regions the user names, run by hand. Never add a pull-everything or scheduled mode.
- **Local copy:** each pull replaces its region's listings, and the tool never uploads or shares them.
- **No data in the repo:** never commit RepeaterBook data or tokens (ISC-50).
- **Corrections offer:** the request offered to pass silent and wrong-tone evidence back through RepeaterBook's correction process.

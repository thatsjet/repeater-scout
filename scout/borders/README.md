# Time zone borders

`time-zones.json.gz` holds the world's time zone borders, simplified from [timezone-boundary-builder](https://github.com/evansiroky/timezone-boundary-builder) release 2026f by `tools/build_time_zones.py`. `scout/timezone.py` reads it.

Zones whose clocks agree from now on are merged under one name, so Boise is in America/Denver.

This file is a database made from OpenStreetMap data, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). It's under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), not Repeater Scout's MIT license.

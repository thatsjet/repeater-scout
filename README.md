<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="scout/phoneview/static/logo.svg">
    <img src="docs/logo-light.svg" alt="Repeater Scout's logo: a pickup truck with a radio mast sending out signal arcs" width="220">
  </picture>
</p>

# Repeater Scout

**A Raspberry Pi in your vehicle that finds the ham repeaters really on the air along your route, and tunes your radio to the one you tap on your phone.**

Repeater directories go stale. Repeaters go silent, change their tone or move. Repeater Scout treats your RepeaterBook listings as a starting guess and trusts only what it hears: a repeater's Morse or voice ID, its D-STAR header, or the tone it sends.

## What it does

- It listens on 2 m and 70 cm with an RTL-SDR, a USB receiver with its own antenna on the roof.
- It logs every repeater you pass as heard or silent, with its GPS position. Each trip adds to every listing's record.
- It shows the repeaters ahead on your phone, over the Pi's own Wi-Fi hotspot. It needs no internet.
- When you tap a repeater and press **Tune**, it sets your radio's frequency, offset and tone, or a D-STAR repeater's routing.

A radio is optional. With only the SDR and GPS, Repeater Scout still finds and logs repeaters, and you tune by hand.

Repeater Scout never transmits. It changes only one band on your radio, Sub unless you choose Main, and never touches the other. It waits while that band receives a signal, while you transmit, and for 10 seconds after.

## What the phone shows

On the road, join the Pi's open Wi-Fi network, `scout`, and open `http://10.42.0.1/`. The page shows:

- An offline map with your vehicle as an arrow, and the repeaters ahead as pins. The best one is amber.
- Every other repeater in range as a dot, which turns green once Repeater Scout has heard it.
- The repeaters ahead in a list, with frequency, offset, distance and the date each was last heard.

Tap a pin, a dot or a row, then press **Tune Sub**. Each phone pairs once, with a code from the Pi, before it can tune.

## What you need

- A Raspberry Pi 5 with an Active Cooler, an NVMe drive on the M.2 HAT+, and a case.
- An RTL-SDR Blog V4 with an RF limiter, on a 2 m/70 cm mag-mount antenna of its own.
- A USB GPS.
- A fused 12 V plug and a 12 V to 5 V converter, powered by a portable power station or your vehicle.
- One month of RepeaterBook Plus ($2.99), for your repeater listings.
- Optional: a radio Repeater Scout can tune.

The [shopping list](docs/shopping-list.md) has links, prices, and what has been tested.

## Build it

The [build guide](docs/build-guide.md) goes from parts to your first drive:

1. [Get the parts](docs/build-guide.md#1-get-the-parts)
2. [Assemble the Pi](docs/build-guide.md#2-assemble-the-pi)
3. [Install Raspberry Pi OS](docs/build-guide.md#3-install-raspberry-pi-os)
4. [Plug in the SDR and GPS](docs/build-guide.md#4-plug-in-the-sdr-and-gps)
5. [Install Repeater Scout](docs/build-guide.md#5-install-repeater-scout)
6. [Set up your radio](docs/build-guide.md#6-set-up-your-radio)
7. [Load your route and repeaters](docs/build-guide.md#7-load-your-route-and-repeaters)
8. [Check it on the bench](docs/build-guide.md#8-check-it-on-the-bench)
9. [Pair your phone](docs/build-guide.md#9-pair-your-phone)
10. [Go for a drive](docs/build-guide.md#10-go-for-a-drive)

## Radios

- **Icom ID-52A PLUS** over Bluetooth, FM repeaters: tested.
- **Icom ID-5100A** over a CI-V cable, FM and D-STAR: its own driver, tested against a simulator built from Icom's manual but not yet on a real radio.
- **Other radios** that [Hamlib](https://hamlib.github.io) can tune, named in the config, FM repeaters: untested.

Repeater Scout has no callsign setting, because it never transmits. Set your callsign in your radio. [Connecting your radio](docs/radios.md) lists what works on which radio.

## Repeater data

Repeater Scout ships no repeater data. RepeaterBook declined API access, and its terms don't allow anyone to pass its data on. So you export the listings for your own routes from your own RepeaterBook Plus account, and they stay on your Pi. [Setting up your routes](docs/data-setup.md) walks through it.

Repeater listings: data courtesy of [RepeaterBook.com](https://www.repeaterbook.com). Map data: © OpenStreetMap contributors.

## More

- [The phone view](docs/phoneview.md): the page, pairing, and what pairing doesn't protect.
- [The software](docs/software.md): how it fits together, for developers.
- [ID-5100A CI-V reference](docs/civ.md) and the [D-STAR header decoder](docs/dstar.md).

## Status

Repeater Scout runs on the bench and on simulated drives, and it has tuned an ID-52A PLUS from a phone. It hasn't been on a long drive yet. It was inspired by [AE4JC's VHF travel project](https://x.com/AE4JC/status/2126860555306598897), a phone, an SDR and an IC-705 working through a 630-mile trip.

## License

MIT. See [`LICENSE`](LICENSE). The license covers Repeater Scout's code and docs, not RepeaterBook's data, which stays under RepeaterBook's terms.

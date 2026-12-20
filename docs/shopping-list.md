# Repeater Scout shopping list

Researched 2026-11-29. The RTL-SDR row was redone on 2026-12-04 after RTL-SDR Blog discontinued the V4; its Amazon ID comes from Nooelec's support FAQ as shown in web search results, because the FAQ page itself refused automated loads. Every other Amazon link below appeared in Amazon search results, but Amazon blocks automated page loads, so none of those pages were opened. Confirm the seller, connector type and specs on the page before buying. The raspberrypi.com product page was opened and its specs read. Specs for the other non-Amazon parts come from search results. Prices are only listed where a page showed them, and they change.

## Radio and RF

| Part | Pick | Link | Check before buying |
|------|------|------|---------------------|
| CI-V cable | NEWASHAN USB CI-V cable, CT-17 / OPC-I17 compatible; the listing names the ID-5100 | [B0BGMG7HMV](https://www.amazon.com/dp/B0BGMG7HMV) | The ID-5100 support is the seller's claim only. **Corrected 2026-12-04:** the SP2 jack carries CI-V on its *ring* and speaker audio on its tip, so a mono CT-17 plug doesn't work there as is. It needs a stereo plug wired data to ring, ground to sleeve, tip unconnected (see [build guide step 9](build-guide.md#step-9-after-january-the-radio)). Not needed for the January drive. |
| CI-V cable, alternative | Valley Enterprises FTDI USB CI-V cable, CT-17 compatible | [B004L0T4UM](https://www.amazon.com/dp/B004L0T4UM) | Genuine FTDI chip, which is reliable on Linux. The listing doesn't name the ID-5100. Same plug caveat as above. |
| RTL-SDR | Nooelec NESDR SMArt v5, SDR only (not the antenna bundle): RTL2832U with an R860 (R820T2) tuner, 0.5 ppm TCXO, SMA input, aluminum case | [B01HA642SW](https://www.amazon.com/dp/B01HA642SW) | **Received 2026-12-06.** Buy from Nooelec's own Amazon store. The seller should be Nooelec and the title should say v5, because other sellers can list on the same page. Skip no-name "RTL-SDR V5" dongles: RTL-SDR Blog hasn't released a V5. The RTL-SDR Blog V4 is discontinued and many of its listings are fakes. A genuine RTL-SDR Blog V3 from a seller on [RTL-SDR Blog's reseller list](https://www.rtl-sdr.com/buy-rtl-sdr-dvb-t-dongles/) is an equal alternative. |
| RF limiter | Mini-Circuits VLM-33-S+: metal coaxial limiter, 30 to 3000 MHz, about 0.23 dB loss, 2 W (+33 dBm) maximum input, output held to about +11.5 dBm. SMA female in, SMA male out. | [Digi-Key](https://www.digikey.com/en/products/detail/mini-circuits/VLM-33-S/21727704) | **Ordered 2026-12-12 from Digi-Key, $76.34 plus $8.49 shipping.** The specs come from Mini-Circuits' product table in search results. Their datasheet refused automated loads, so check it when the part arrives. The female end faces the antenna and the male end screws straight onto the SDR, so no male-to-male jumper is needed. At the full 2 W input its output is a little above the SDR's +10 dBm limit, but the step 0 isolation keeps the real input far below that. |
| RF limiter, first one (failed) | Acxico (also sold as JMT) PIN diode SMA limiter, 10 MHz to 6 GHz, 0 dBm limit | [B09KN5LZB1](https://www.amazon.com/dp/B09KN5LZB1) | **Received 2026-12-11. Failed its bench test 2026-12-12; return it.** It passed signal in one direction only. The other way it cut everything by 29 to 44 dB, and the loss changed each time it was reconnected, which points to a bad joint inside. Its rated maximum input was also only +20 dBm (100 mW). |
| Short USB extension | StarTech 6 in USB-A male to female | [B000E5CYW8](https://www.amazon.com/dp/B000E5CYW8) | **Ordered 2026-12-19.** Moves the dongle away from the Pi's noise. Don't use the extension cable that came with the Nooelec: on 2026-12-19 an SDR failed to start on it, both in the hub and straight into the Pi, and started at once without it. |
| Flat coax pass-through | 30 cm SMA male to SMA female flat window cable, 2-pack | [B0BZ74VKWR](https://www.amazon.com/dp/B0BZ74VKWR) | Only if the door seal would pinch the mag mount's cable. Most flat cables are RP-SMA, which is the wrong connector, so check for plain SMA. |
| Clip-on ferrites | Snap-on ferrite kit, 3.5 to 13 mm, 30 pieces | [B0C9QNNR63](https://www.amazon.com/dp/B0C9QNNR63) | Measure your USB and power cables (usually 3.5 to 5 mm) and the Icom's antenna coax, which gets two or three of its own (build guide step 7). |

## Pi, storage and power

| Part | Pick | Link | Check before buying |
|------|------|------|---------------------|
| NVMe storage | Raspberry Pi SSD Kit, 256 GB (official M.2 HAT+ plus Raspberry Pi SSD) | [raspberrypi.com product page](https://www.raspberrypi.com/products/ssd-kit/) | **M.2 HAT+ received 2026-12-08; 2230 drive received 2026-12-09** from Amazon (cheaper than the kit). The first drive was a 2280, which the standard HAT+ can't hold (2230 and 2242 only), so it went back. Use "Buy now" on that page to pick an approved US reseller. The kit includes a 16 mm stacking header, so the GPIO pins stay usable, and the HAT+ fits over the Active Cooler. Don't buy the "Compact" HAT+, which has no stacking header. |
| NVMe storage, on Amazon | Raspberry Pi SSD Kit, 512 GB | [B0DKNZQJDV](https://www.amazon.com/dp/B0DKNZQJDV) | The only Raspberry Pi-branded kit seen on Amazon. Skip the "Generic"-brand 256 GB kit listings. |
| Active Cooler | Official Raspberry Pi Active Cooler | [B0CNW52ZMC](https://www.amazon.com/dp/B0CNW52ZMC) | **Received 2026-12-08.** Many third-party sellers use "Official" in the title. Needed even with a case fan: Raspberry Pi's docs say the M.2 HAT+ fits the official Pi 5 case only with the lid and the case fan removed, so the Active Cooler under the HAT+ does the cooling. |
| Pi case | GeeekPi metal case for Raspberry Pi 5 (fits PCIe-to-M.2 boards and the Active Cooler), $12.50 | [B0CYNX2P9Z](https://www.amazon.com/dp/B0CYNX2P9Z) | **Bought 2026-12-11; the Pi 5, Active Cooler and M.2 HAT+ stack fits.** The listing names only GeeekPi's own M.2 boards (N04, N05, X1000, X1001), but the official M.2 HAT+ fit fine. The metal also weakens the Pi's Wi-Fi, so check the phone view's hotspot from the driver's seat. |
| Raspberry Pi 5 (if you need one) | Pi 5, 8 GB | Approved reseller via raspberrypi.com | **Received 2026-12-08** (CanaKit). It was showing out of stock on Amazon. |
| 12 V to 5 V/5 A, USB-C | PlusRoc waterproof 12/24 V to 5 V 5 A buck converter, USB-C out | [B0FD735LFG](https://www.amazon.com/dp/B0FD735LFG) | **Received 2026-12-06.** Sealed case suits a truck. Fed from the Jackery's 12 V car port through the plug below. |
| 12 V to 5 V, alternative | 3-pack 12/24 V to 5 V 5 A USB-C step-down, listed for Pi 4/Pi 5 | [B0HG7XDGXF](https://www.amazon.com/dp/B0HG7XDGXF) | |
| 12 V car-port plug | Fused cigarette-lighter male plug with bare-wire pigtail, 3-pack | [B08TWNDRMQ](https://www.amazon.com/dp/B08TWNDRMQ) | **Received 2026-12-06.** It ships with a 15 A fuse. The converter draws only about 2.5 to 3 A at 12 V, so swap in a 5 A fuse of the same type. |
| microSD | Any card of 8 GB or more | | For the headless setup in build guide step 1: the OS boots from it once, then gets copied to the NVMe. Repeater Scout runs from the NVMe. |

**Jackery checks:** make sure the car port doesn't turn itself off under a light load, and don't leave the Jackery in a parked cab in an Arizona summer.

**Halted power draw:** set `POWER_OFF_ON_HALT=1` with `sudo rpi-eeprom-config --edit`, and a halted Pi drops from about 1.2 W to about 0.01 W.

**Power note:** the Pi 5 limits its USB ports to 600 mA total unless its supply negotiates 5 V/5 A over USB-C PD. With the SDR, GPS and head unit together, the USB devices can reach that limit, so set `PSU_MAX_CURRENT=5000` in the EEPROM ([build guide step 2](build-guide.md#step-2-power-from-the-jackery)). That's safe because the converter really can supply 5 A. The head unit draws well under 1 W, so it can run from a Pi USB port.

## Dash head unit

A small unit you build: a Pico 2 W drives a 2-inch screen and reads big buttons, all in a 3D-printed enclosure, with one USB cable to the Pi. Under 1 W total. The final button count and screen layout come out of the G1 design pack.

| Part | Pick | Link | Check before buying |
|------|------|------|---------------------|
| Microcontroller | Raspberry Pi Pico 2 with headers pre-soldered | [SparkFun DEV-29127](https://www.sparkfun.com/raspberry-pi-pico-2-with-headers.html) | **Received 2026-12-06: a Pico 2 W.** It's the same RP2350 board plus a wireless chip that Repeater Scout leaves off, so it needs the `pico2_w` firmware build (build guide step 5). Get the Pico 2 (RP2350), not the older RP2040 "Pico H". |
| Screen | Pimoroni Pico Display Pack 2.0: 320×240 IPS, 4 small buttons, RGB LED | [shop.pimoroni.com](https://shop.pimoroni.com/en-us/products/pico-display-pack-2-0) | The Pico plugs into its back. The Pico 2 has the same footprint, and Pimoroni's MicroPython release v1.29.0-2 includes a Pico 2 build. The big buttons get wired to free Pico pins (see the [build guide's pin plan](build-guide.md#step-5-the-head-unit-on-the-bench)). |
| Buttons | Adafruit 30 mm arcade button with LED, translucent clear | [adafruit.com/products/3491](https://www.adafruit.com/products/3491) | Buy one per function (4 to 6 is likely). Get **clear** (3491): its two LEDs are in parallel with their own resistors, so a Pico pin drives them directly at 3.3 V (about 2 mA, dimmer than at 5 V). Avoid red (3489) and yellow: their LEDs are in series and need 5 V plus a transistor. |
| Pico expander | Pimoroni Pico Omnibus (Dual Expander) | [shop.pimoroni.com](https://shop.pimoroni.com/products/pico-omnibus) | **Bought 2026-12-18.** It holds the Pico, the Display Pack and the button wires side by side, with no soldering. Needs female jumper wires. |
| Head unit cable | Ailun 10 ft USB-A to micro-USB, USB 2.0 data, 3-pack | [B06XYH75NQ](https://www.amazon.com/dp/B06XYH75NQ) | Must be a data cable, not charge-only. The Pico 2 has a micro-USB port. **Still needed:** the 6 ft braided USB-C to micro-USB cable received 2026-12-06 suits flashing the Pico from a Mac, but it can't connect the head unit to the Pi 5. The Pi's USB-C port is power in only, and the head unit goes in a USB-A port. |
| Alert buzzer | Piezo buzzer | | **Have.** Every alert is a buzzer pattern you can hear over music, then a glance at the screen. Build guide step 5 wires it through a 2N3904. |
| Enclosure filament | PETG, 1.75 mm | | **Have.** For the head unit enclosure. It comes out of the truck when it is parked, and the truck parks in a garage, so it doesn't need a high-heat filament such as ASA. |
| Power button lead | Red and black leads soldered straight to J2, a 2-pin inline connector, and two-conductor wire to a momentary normally-open button | Any | Solder the leads directly to the Pi 5's J2 pads (next to the RTC battery connector). A header's connector doesn't fit under the M.2 HAT+. It carries only a signal, no power. |

## ⚠️ Limiter warning: measure before the first drive

The limiter protects the RTL-SDR, whose maximum input is about +10 dBm, but the limiter has a maximum input of its own. The cheap 0 dBm limiters are rated for only +20 dBm. The VLM-33-S+ is rated for 2 W (+33 dBm). My rough estimate for a 50 W transmission 8 ft away is +17 to +27 dBm at the roof antenna. That's at or past the cheap limiters' limit, and inside the VLM-33-S+'s.

The SDR is part of the build from day one, so this measurement comes before the first drive:

1. **Measure the isolation without transmitting.** With your NanoVNA, connect port 1 to the Icom's antenna and port 2 to the roof antenna, then read S21 at 146 and 446 MHz.
2. **Do the math.** The power reaching the SDR is 47 dBm (50 W) minus the measured isolation.
3. **Choose the protection.**
   - If the result is at least 6 dB under the limiter's rating (+27 dBm or less for the VLM-33-S+), the limiter is enough.
   - If it's higher, there are three options: move the roof antenna farther from the Icom's antenna, use a higher-power limiter, or add a coax relay that disconnects the SDR when you transmit.

Don't add a 2 m / 70 cm bandpass filter as protection. It passes the Icom's own transmissions.

## Not picked yet

Found while writing the [build guide](build-guide.md) on 2026-12-04:

- **USB-A inline power meter**, to prove the head unit stays under 1 W (ISC-46).
- **Small parts:** a 2-pin inline connector for the J2 leads, butt splices and heat-shrink for the 12 V leads, and 22 AWG hookup wire. One 2N3904 transistor and one 1 kΩ resistor drive the buzzer. You'd need more of each only if the clear buttons' LEDs turn out too dim by day.
- **After January:** a solderable 3.5 mm stereo plug for the CI-V cable.

## Repeater data

**RepeaterBook Plus, one month, $2.99** at [repeaterbook.com/rbplus](https://www.repeaterbook.com/rbplus/). It renews monthly until you cancel. Subscribe once the software is ready to load listings, in December. One month leaves time to export again just before the drive. Download every export (CSV and Icom Repeater Group List), then cancel. See the README's [Repeater data](../README.md#repeater-data) section.

## Still open

- **Digirig.** A Digirig Mobile bought from [digirig.net](https://digirig.net/product/digirig-mobile/) can do CI-V, but there's no ready-made ID-5100 cable kit. The [ID-5100 thread on the Digirig forum](https://forum.digirig.net/t/cables-for-icom-id-5100/441) describes custom wiring to the SP2 jack. It's only worth it if you later want audio into the Pi as well.

## Already have

Icom ID-5100A, USB GPS dongle, dual-band mag mount (SMA), NanoVNA (for the isolation measurement), Jackery Explorer, HackRF One (parked surveys only), piezo buzzer (head unit alerts).

Received 2026-12-06: Pico 2 W, 12 V to 5 V converters, Nooelec NESDR SMArt v5 with a USB-A extension cable, fused 12 V plug, and a 6 ft braided USB-C to micro-USB cable (for the Mac, not the Pi).

Received 2026-12-08: Raspberry Pi 5 (CanaKit, no case), M.2 HAT+, and the Active Cooler. The Pi goes in a GeeekPi metal case, bought 2026-12-11.

Received 2026-12-09: the 2230 NVMe drive.

Received 2026-12-11: the RF limiter. It failed its bench test on 2026-12-12.

Ordered 2026-12-12: Mini-Circuits VLM-33-S+ limiter from Digi-Key, to replace it.

Received 2026-12-18: the clear arcade buttons (Adafruit 3491).

Received 2026-12-19: the Pimoroni Display Pack 2.0.

Ordered 2026-12-19: a transistor assortment that includes the 2N3904 for the buzzer (the 1 kΩ resistor is on hand), and the StarTech 6 in USB extension for the SDR.

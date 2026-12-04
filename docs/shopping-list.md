# Repeater Scout shopping list

Researched 2026-11-29. The RTL-SDR row was redone on 2026-12-04 after RTL-SDR Blog discontinued the V4; its Amazon ID comes from Nooelec's support FAQ as shown in web search results, because the FAQ page itself refused automated loads. Every other Amazon link below appeared in Amazon search results, but Amazon blocks automated page loads, so none of those pages were opened. Confirm the seller, connector type and specs on the page before buying. The raspberrypi.com product page was opened and its specs read. Specs for the other non-Amazon parts come from search results. Prices are only listed where a page showed them, and they change.

## Radio and RF

| Part | Pick | Link | Check before buying |
|------|------|------|---------------------|
| CI-V cable | NEWASHAN USB CI-V cable, CT-17 / OPC-I17 compatible; the listing names the ID-5100 | [B0BGMG7HMV](https://www.amazon.com/dp/B0BGMG7HMV) | The ID-5100 support is the seller's claim only. Confirm the plug is a 3.5 mm mono plug for the SP2 jack. |
| CI-V cable, alternative | Valley Enterprises FTDI USB CI-V cable, CT-17 compatible | [B004L0T4UM](https://www.amazon.com/dp/B004L0T4UM) | Genuine FTDI chip, which is reliable on Linux. The listing doesn't name the ID-5100. |
| RTL-SDR | Nooelec NESDR SMArt v5, SDR only (not the antenna bundle): RTL2832U with an R860 (R820T2) tuner, 0.5 ppm TCXO, SMA input, aluminum case | [B01HA642SW](https://www.amazon.com/dp/B01HA642SW) | Buy from Nooelec's own Amazon store. The seller should be Nooelec and the title should say v5, because other sellers can list on the same page. Skip no-name "RTL-SDR V5" dongles: RTL-SDR Blog hasn't released a V5. The RTL-SDR Blog V4 is discontinued and many of its listings are fakes. A genuine RTL-SDR Blog V3 from a seller on [RTL-SDR Blog's reseller list](https://www.rtl-sdr.com/buy-rtl-sdr-dvb-t-dongles/) is an equal alternative. |
| RF limiter | Acxico (also sold as JMT) PIN diode SMA limiter, 10 MHz to 6 GHz, 0 dBm limit | [B09KN5LZB1](https://www.amazon.com/dp/B09KN5LZB1) | **Its own rated maximum input is only +20 dBm (100 mW).** Read the warning below before relying on it. |
| Short USB extension | StarTech 6 in USB-A male to female | [B000E5CYW8](https://www.amazon.com/dp/B000E5CYW8) | Moves the dongle away from the Pi's noise. |
| Flat coax pass-through | 30 cm SMA male to SMA female flat window cable, 2-pack | [B0BZ74VKWR](https://www.amazon.com/dp/B0BZ74VKWR) | Only if the door seal would pinch the mag mount's cable. Most flat cables are RP-SMA, which is the wrong connector, so check for plain SMA. |
| Clip-on ferrites | Snap-on ferrite kit, 3.5 to 13 mm, 30 pieces | [B0C9QNNR63](https://www.amazon.com/dp/B0C9QNNR63) | Measure your USB and power cables (usually 3.5 to 5 mm). |

## Pi, storage and power

| Part | Pick | Link | Check before buying |
|------|------|------|---------------------|
| NVMe storage | Raspberry Pi SSD Kit, 256 GB (official M.2 HAT+ plus Raspberry Pi SSD) | [raspberrypi.com product page](https://www.raspberrypi.com/products/ssd-kit/) | Use "Buy now" on that page to pick an approved US reseller. The kit includes a 16 mm stacking header, so the GPIO pins stay usable, and the HAT+ fits over the Active Cooler. Don't buy the "Compact" HAT+, which has no stacking header. |
| NVMe storage, on Amazon | Raspberry Pi SSD Kit, 512 GB | [B0DKNZQJDV](https://www.amazon.com/dp/B0DKNZQJDV) | The only Raspberry Pi-branded kit seen on Amazon. Skip the "Generic"-brand 256 GB kit listings. |
| Active Cooler | Official Raspberry Pi Active Cooler | [B0CNW52ZMC](https://www.amazon.com/dp/B0CNW52ZMC) | Many third-party sellers use "Official" in the title. |
| Raspberry Pi 5 (if you need one) | Pi 5, 8 GB | Approved reseller via raspberrypi.com | It was showing out of stock on Amazon. |
| 12 V to 5 V/5 A, USB-C | PlusRoc waterproof 12/24 V to 5 V 5 A buck converter, USB-C out | [B0FD735LFG](https://www.amazon.com/dp/B0FD735LFG) | Sealed case suits a truck. Fed from the Jackery's 12 V car port through the plug below. |
| 12 V to 5 V, alternative | 3-pack 12/24 V to 5 V 5 A USB-C step-down, listed for Pi 4/Pi 5 | [B0HG7XDGXF](https://www.amazon.com/dp/B0HG7XDGXF) | |
| 12 V car-port plug | Fused cigarette-lighter male plug with bare-wire pigtail, 3-pack | [B08TWNDRMQ](https://www.amazon.com/dp/B08TWNDRMQ) | It ships with a 15 A fuse. The converter draws only about 2.5 to 3 A at 12 V, so swap in a 5 A fuse of the same type. |
| microSD (optional) | Any card you have | | Only needed for first setup if you flash the NVMe through the Pi. Repeater Scout runs from the NVMe. |

**Jackery checks:** make sure the car port doesn't turn itself off under a light load, and don't leave the Jackery in a parked cab in an Arizona summer.

**Halted power draw:** set `POWER_OFF_ON_HALT=1` with `sudo rpi-eeprom-config --edit`, and a halted Pi drops from about 1.2 W to about 0.01 W.

**Power note:** the Pi 5 limits its USB ports to 600 mA total unless its supply negotiates 5 V/5 A over USB-C PD. The RTL-SDR, GPS and CI-V cable together should fit under that limit. If they don't, the `usb_max_current_enable=1` setting in `config.txt` lifts it, which is safe because the converter really can supply 5 A. The head unit draws well under 1 W, so it can run from a Pi USB port.

## Dash head unit

A small unit you build: a Pico 2 drives a 2-inch screen and reads big buttons, all in a 3D-printed enclosure, with one USB cable to the Pi. Under 1 W total. The final button count and screen layout come out of the G1 design pack.

| Part | Pick | Link | Check before buying |
|------|------|------|---------------------|
| Microcontroller | Raspberry Pi Pico 2 with headers pre-soldered | [SparkFun DEV-29127](https://www.sparkfun.com/raspberry-pi-pico-2-with-headers.html) | Get the Pico 2 (RP2350), not the older RP2040 "Pico H". |
| Screen | Pimoroni Pico Display Pack 2.0: 320×240 IPS, 4 small buttons, RGB LED | [shop.pimoroni.com](https://shop.pimoroni.com/en-us/products/pico-display-pack-2-0) | The Pico plugs into its back. It's listed for Pico/Pico W; the Pico 2 has the same footprint, but confirm Pimoroni's firmware supports the RP2350 before ordering. The big buttons get wired to free Pico pins. |
| Buttons | Adafruit 30 mm arcade button with LED | [adafruit.com/products/3489](https://www.adafruit.com/products/3489) | Buy one per function (4 to 6 is likely). Check the LED voltage against the Pico's 3.3 V, or skip the LEDs. |
| Head unit cable | Ailun 10 ft USB-A to micro-USB, USB 2.0 data, 3-pack | [B06XYH75NQ](https://www.amazon.com/dp/B06XYH75NQ) | Must be a data cable, not charge-only. The Pico 2 has a micro-USB port. |
| Enclosure filament | Polymaker ASA, 1.75 mm, black, 1 kg | [B09DKPYYBP](https://www.amazon.com/dp/B09DKPYYBP) | PLA warps on a summer dash and PETG is marginal. ASA needs about 250 °C at the nozzle, a 90 °C bed and, ideally, an enclosed printer. |
| Power button lead | 2-pin header plus two-conductor wire to a momentary normally-open button | Any | Solder the header to the Pi 5's J2 pads (next to the RTC battery connector). It carries only a signal, no power. |

## ⚠️ Limiter warning: measure before the first drive

The cheap 0 dBm limiters do protect the RTL-SDR, whose maximum input is about +10 dBm. But the limiter itself is only rated to survive +20 dBm. My rough estimate for a 50 W transmission 8 ft away is +17 to +27 dBm at the roof antenna, which puts the limiter at or past its own limit.

The SDR is part of the build from day one, so this measurement comes before the first drive:

1. **Measure the isolation without transmitting.** With your NanoVNA, connect port 1 to the Icom's antenna and port 2 to the roof antenna, then read S21 at 146 and 446 MHz.
2. **Do the math.** The power reaching the SDR is 47 dBm (50 W) minus the measured isolation.
3. **Choose the protection.**
   - If the result is under +20 dBm with margin, the cheap limiter is enough.
   - If it's higher, there are three options: move the roof antenna farther from the Icom's antenna, use a higher-power limiter, or add a coax relay that disconnects the SDR when you transmit.

Don't add a 2 m / 70 cm bandpass filter as protection. It passes the Icom's own transmissions.

## Still open

- **Digirig.** A Digirig Mobile bought from [digirig.net](https://digirig.net/product/digirig-mobile/) can do CI-V, but there's no ready-made ID-5100 cable kit. The [ID-5100 thread on the Digirig forum](https://forum.digirig.net/t/cables-for-icom-id-5100/441) describes custom wiring to the SP2 jack. It's only worth it if you later want audio into the Pi as well.

## Already have

Icom ID-5100A, USB GPS dongle, dual-band mag mount (SMA), NanoVNA (for the isolation measurement), Jackery Explorer, HackRF One (parked surveys only).

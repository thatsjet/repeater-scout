# Shopping list

These are the parts the [build guide](build-guide.md) uses. "Tested" means the part has run with Repeater Scout. Prices are rough, in US dollars, and they change. The Amazon links came from search results in late 2026, so check the seller, the connector and the specs on the page before you buy.

## Required

| Part | Why | About | Link | Tested |
|------|-----|-------|------|--------|
| Raspberry Pi 5, 8 GB | Runs Repeater Scout | $80 to $100 | [raspberrypi.com](https://www.raspberrypi.com/products/raspberry-pi-5/) (pick an approved reseller) | Yes |
| Raspberry Pi Active Cooler | Cools the Pi under the M.2 HAT+ | $5 | [B0CNW52ZMC](https://www.amazon.com/dp/B0CNW52ZMC) | Yes |
| Raspberry Pi SSD Kit, 256 GB: the M.2 HAT+ and a 2230 NVMe drive | Storage that survives constant logging, which wears out a microSD card | $40 | [raspberrypi.com](https://www.raspberrypi.com/products/ssd-kit/), or the 512 GB kit, [B0DKNZQJDV](https://www.amazon.com/dp/B0DKNZQJDV) | Yes |
| GeeekPi metal case for the Pi 5 | Holds the Pi, the Active Cooler and the M.2 HAT+ | $13 | [B0CYNX2P9Z](https://www.amazon.com/dp/B0CYNX2P9Z) | Yes |
| microSD card, 8 GB or more | Boots the Pi once, before the system moves to the NVMe drive | $8 | Any | Yes |
| RTL-SDR Blog V4, dongle only | The receiver that listens for repeaters | $40 | [B0CD745394](https://www.amazon.com/dp/B0CD745394) | Yes |
| Mini-Circuits VLM-33-S+ RF limiter | Protects the SDR from your own transmitter. Rated for 2 W (+33 dBm) in, with SMA female in and SMA male out | $76 plus shipping | [Digi-Key](https://www.digikey.com/en/products/detail/mini-circuits/VLM-33-S/21727704) | Not yet |
| Dual-band 2 m/70 cm mag-mount antenna, SMA male | The SDR's own antenna on the roof | $30 | Any | Yes |
| USB GPS with a u-blox 7 chip | Position for every observation, and the clock on the road | $15 | Any | Yes |
| PlusRoc 12 V to 5 V 5 A converter, USB-C out | Powers the Pi from 12 V | $15 | [B0FD735LFG](https://www.amazon.com/dp/B0FD735LFG) | Yes |
| Fused 12 V plug with bare wires, 3-pack | Takes 12 V from a car port to the converter | $10 | [B08TWNDRMQ](https://www.amazon.com/dp/B08TWNDRMQ) | Yes |
| A 12 V source | A portable power station's 12 V car port, or your vehicle's 12 V socket | Varies | | Yes, a Jackery Explorer 550 |
| RepeaterBook Plus, one month | Your repeater listings, exported from your own account | $2.99 | [repeaterbook.com/rbplus](https://www.repeaterbook.com/rbplus/) | Yes |

Notes on the required parts:

- **RTL-SDR Blog V4.** Fakes are common. Buy from RTL-SDR Blog's own store or a seller on [its reseller list](https://www.rtl-sdr.com/buy-rtl-sdr-dvb-t-dongles/), and skip the "V4 Lite" models.
- **SSD kit.** The standard M.2 HAT+ holds 2230 and 2242 drives only, not 2280. A 2230 drive bought on its own works as well as the kit's.
- **Case.** The GeeekPi listing names only GeeekPi's own M.2 boards, but the official M.2 HAT+ fits. The metal weakens the Pi's Wi-Fi, so the build guide checks the hotspot from the driver's seat.
- **Limiter.** Its female end faces the antenna, and its male end screws straight onto the SDR. The first limiter tried in this build, a cheap PIN diode limiter rated for +20 dBm, passed signal one way round only.
- **GPS.** The setup script finds a GPS whose name under `/dev/serial/by-id/` contains "GPS", which u-blox 7 dongles do. Another GPS that gpsd supports works if you give the script its path.
- **Fused plug.** It ships with a 15 A fuse. The converter draws only about 2.5 to 3 A at 12 V, so swap in a 5 A fuse of the same type.
- **RepeaterBook Plus.** It renews monthly until you cancel. Download every export, then cancel. Another month later refreshes your listings.

## Connect your radio (pick one)

A radio is optional. Without one, Repeater Scout still finds and logs repeaters, and the phone shows each one's frequency, offset and tone so you tune by hand.

| Radio | What to buy | About | Link | Tested |
|-------|-------------|-------|------|--------|
| No radio | Nothing | | | Yes |
| Icom ID-52A PLUS, over Bluetooth | Nothing: the radio has Bluetooth | | | Yes |
| Icom ID-5100A, over CI-V | A USB CI-V cable, CT-17 compatible, such as the NEWASHAN | $20 | [B0BGMG7HMV](https://www.amazon.com/dp/B0BGMG7HMV) | No |
| | Or the Valley Enterprises FTDI cable, which is reliable on Linux but doesn't name the ID-5100 | $30 | [B004L0T4UM](https://www.amazon.com/dp/B004L0T4UM) | No |
| | A solderable 3.5 mm stereo (TRS) plug | $5 | Any | No |
| Another radio that Hamlib can tune | The radio's own computer cable | Varies | [radios.md](radios.md) | No |

The ID-5100A's SP2 jack carries CI-V on the plug's ring, not its tip, so a CT-17 cable's mono plug doesn't work there as is. [Build guide step 6](build-guide.md#icom-id-5100a) rewires it. The ID-5100A has its own driver, tested against a simulator built from Icom's manual but not yet on a real radio.

## Optional

| Part | Why | About | Link | Tested |
|------|-----|-------|------|--------|
| StarTech 6 in USB-A extension | Moves the SDR away from the Pi's own noise | $5 | [B000E5CYW8](https://www.amazon.com/dp/B000E5CYW8) | No |
| Clip-on ferrite kit, 3.5 to 13 mm | Chokes noise on USB and power cables, and RF on your radio's coax | $10 | [B0C9QNNR63](https://www.amazon.com/dp/B0C9QNNR63) | No |
| Flat SMA pass-through, 30 cm | Takes the coax through a door seal that would pinch it | $12 | [B0BZ74VKWR](https://www.amazon.com/dp/B0BZ74VKWR) | No |
| NanoVNA | Measures how well your transmit antenna and the SDR's antenna are isolated | $60 and up | Any | No |

Use a good short extension for the SDR. In this build, an SDR failed to start on the extension cable that came with it, and started at once without it. Most flat coax cables are RP-SMA, which is the wrong connector, so check for plain SMA.

## Tools

- A computer with a web browser and SSH.
- A multimeter.
- A crimper and insulated butt splices, or a soldering iron and heat-shrink, for the 12 V leads.
- For an ID-5100A, a soldering iron for the stereo plug.
- Velcro and zip ties for the install, and a strap for a power station.

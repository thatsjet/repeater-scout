# Connecting your radio

Repeater Scout tunes your radio when you press Accept. The Icom ID-5100A has a driver of its own ([civ.md](civ.md)). Every other radio goes through one shared driver, built on [Hamlib](https://hamlib.github.io), a library that knows how to talk to a few hundred radios. You name your radio's model in the config, and no code is written for it.

**Only one radio has been tried this way: the Icom ID-52A PLUS, over Bluetooth.** For every other radio, this page goes by what Hamlib says the radio can do. If you try one, please say how it went.

No radio, or one no computer can control? Repeater Scout runs in collect mode. It still finds repeaters and shows the frequency, offset and tone, and you tune by hand.

## Set it up

1. On the Pi, build Hamlib. Debian's own copy is too old for the newest radios.

	```bash
	cd ~/repeater-scout/pi
	./hamlib-setup.sh
	```

2. Find your radio's name.

	```bash
	~/hamlib/4.7.2/bin/rigctl -l | grep -i v71
	```

	The third column is the name: here, `TM-V71(A)`. Copy all of it. Capitals don't matter. The number in the first column works too.

3. Connect the radio with its computer cable, or pair it over Bluetooth ([below](#the-id-52a-plus-over-bluetooth)). Find the cable's path with `ls -l /dev/serial/by-id/`.

4. Put both in `~/.config/repeater-scout/config.toml`:

	```toml
	[radio]
	model = "TM-V71(A)"
	device = "/dev/serial/by-id/usb-..."
	```

5. Restart Repeater Scout and read its log.

	```bash
	sudo systemctl restart repeater-scout
	journalctl -u repeater-scout -f
	```

	The log says when the radio connects, and names anything it can't do. A wrong model name stops the service with a message that lists close matches.

If Hamlib is somewhere else, set `hamlib_bin` under `[paths]` to the folder that holds `rigctl` and `rigctld`.

Set `baud` only if you changed the radio's speed from Hamlib's usual one for that model, and `civ_address` only if you changed an Icom's CI-V address.

## Which band Accept tunes

`accept_tunes` under `[radio]` picks the band. It works the same for every radio, the ID-5100A included.

- **`"second"`**, the default, tunes the band you aren't talking on. Yours is left alone: keep it on the national calling frequency, say, and let Repeater Scout move the other one.
- **`"main"`** tunes the band you talk on. Accept then changes where you transmit.

A radio with one receiver has that one channel tuned, whichever you set.

The same checks hold back a tune either way. It waits while the band about to be tuned is receiving, while you transmit, and for 10 seconds after.

Most two-band radios obey commands only on the band that's selected. To tune the second band, Repeater Scout selects it, tunes it, selects yours again and checks that yours didn't change. On the ID-52 over Bluetooth that should take one to two seconds. **If you press PTT in that moment, you transmit on the second band.** If the link drops in the middle, Repeater Scout selects your band again as soon as the radio answers and you aren't transmitting.

Some radios can't say which band is selected. For those, the two bands must differ in something: frequency, mode, offset or tone. If both are set exactly alike, Repeater Scout refuses to tune rather than guess. Change one of them.

## What works on which radio

By Hamlib 4.7.2's own account, these can be set to a 2 m, 1.25 m or 70 cm repeater:

| Radios | What Accept can tune |
|---|---|
| Icom IC-2730, ID-4100, ID-51, ID-52A/E PLUS, IC-910, IC-9100, IC-9700; Kenwood TM-V71(A), TM-D710(G), TH-D72A, TH-D74; Yaesu FTX-1 | the second band, or main |
| Icom ID-31, IC-705, IC-905, IC-7000, IC-7100, IC-746PRO; Yaesu FT-736R, FT-817, FT-818, FT-847, FT-857, FT-897, FT-991; Xiegu X108G, G90, X5105, X6200 | its one channel |

Hamlib doesn't say how many receivers a radio has, so Repeater Scout works it out from the radio's band names. If it gets yours wrong, please report it.

A radio that Hamlib can't give a frequency, an offset direction, an offset or a tone isn't supported. The log names what's missing, and Repeater Scout runs in collect mode. The Kenwood TM-D700, TM-V7, TH-D7A, TH-F6A and TS-2000 are in this group.

Limits to know about:

- **No D-STAR.** Hamlib can't set D-STAR call signs, so a radio driven through it is offered FM repeaters only. The ID-5100A's own driver does both.
- **DCS works on few radios.** Hamlib can send a DCS code on the ID-4100, ID-51, ID-31 and ID-52 and on the FT-991. Those radios then stay silent unless the repeater sends the code back. On any other radio, a DCS repeater is refused rather than tuned without its code.
- **Transmitting isn't always visible.** Kenwood's radios in the table can't say when they're transmitting, and neither can the FT-736R. Repeater Scout can't wait for you to finish talking on those, so don't press Accept while you transmit. In the same way, the TH-D72A, TH-D74 and FT-991 can't report their squelch. The log says so when the radio connects.
- **Some settings can't be read back.** Every setting the radio can report is checked after a tune, and a difference counts as a failure. The log names the ones it can't report. The FT-818 can't report its offset or tone. Icoms can't report through Hamlib whether FM is wide or narrow.
- **One program at a time.** Close any other program that uses the radio's serial port.

## The ID-52A PLUS over Bluetooth

The plain ID-52A isn't in Hamlib 4.7.2's list. These steps are for the PLUS.

1. On the radio, turn Bluetooth on: **MENU > SET > Bluetooth Set > Bluetooth**, then **ON**.

2. On the Pi, find the radio's address. Put the radio in pairing mode first: **Bluetooth Set > <<Pairing Reception>>**.

	```
	$ bluetoothctl
	[bluetooth]# agent DisplayYesNo
	[bluetooth]# default-agent
	[bluetooth]# scan bredr
	[NEW] Device AA:BB:CC:DD:EE:FF ID-52
	[bluetooth]# scan off
	```

3. Pair. Both ends show a code. Choose **CONFIRM** on the radio, and answer `yes` on the Pi.

	```
	[bluetooth]# pair AA:BB:CC:DD:EE:FF
	[bluetooth]# trust AA:BB:CC:DD:EE:FF
	[bluetooth]# quit
	```

4. Put the radio in the config, with your radio's address:

	```toml
	[radio]
	model = "ID-52A/E PLUS"
	device = "bluetooth:AA:BB:CC:DD:EE:FF"
	```

Don't set up `/dev/rfcomm0`. Linux's serial device for Bluetooth was unreliable with this radio. Repeater Scout opens the link itself.

What to expect:

- **Connecting can take a few tries.** The first one after the radio has been idle often fails with "Host is down". Repeater Scout tries again after 2, 4 and then every 8 seconds.
- **"Connection refused" that won't go away** means the radio's Bluetooth serial service has jammed. Too many quick connections cause it. Turn the radio off and on. Repeater Scout holds one link for the whole session to keep this from happening, so don't let another program connect to the radio too.
- **Turning the radio off and on loses the tone.** The radio comes back on the same frequency with its tone switched off. Once the link is back, Repeater Scout puts the last repeater back in full. With `accept_tunes = "main"` it does so only if you haven't moved off that frequency.

Every command on its way to a Bluetooth Icom is checked against a short list of allowed ones. Anything that could key the transmitter is stopped there ([civ.md](civ.md#commands-the-driver-never-sends) has the list of what that covers).

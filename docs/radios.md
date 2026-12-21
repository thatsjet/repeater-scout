# Connecting your radio

Repeater Scout tunes your radio when you press Tune radio on your phone. It does so through [Hamlib](https://hamlib.github.io), a library that knows how to talk to a few hundred radios. You name your radio's model in the config, and no code is written for it. Hamlib can't set D-STAR routing, so Repeater Scout tunes FM repeaters only.

No radio, or one no computer can control? Repeater Scout runs in collect mode. It still finds repeaters and shows the frequency, offset and tone, and you tune by hand.

## Tested with

For every radio not in this table, this page goes by what Hamlib says the radio can do. If you try one, open an issue on GitHub to say how it went.

| Radio | Connection | Result |
|---|---|---|
| Icom ID-52A/E PLUS | Bluetooth | Tunes FM repeaters from the phone. |
| Icom ID-5100 | | Refused: Hamlib 4.7.2 selects the other band and back to set its frequency, and can leave the other band selected. |

## Set it up

1. On the Pi, build Hamlib. Debian's own copy is too old for the newest radios.

	```bash
	cd ~/repeater-scout/pi
	./hamlib-setup.sh
	```

2. Find your radio's name. Search Hamlib's list for part of its model name:

	```bash
	~/hamlib/4.7.2/bin/rigctl -l | grep -i "part of the name"
	```

	The third column is the name. Copy all of it. Capitals don't matter. The number in the first column works too.

3. Connect the radio by its computer cable, and find the cable's path with `ls -l /dev/serial/by-id/`. An Icom radio that carries CI-V over Bluetooth can connect that way instead ([below](#over-bluetooth)).

4. Put both in `~/.config/repeater-scout/config.toml`:

	```toml
	[radio]
	model = "the name from rigctl -l"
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

## Which band Tune changes

Tune changes the band selected on your radio, and nothing else. Repeater Scout never selects a band. To tune a band, select it on the radio, then press **Tune radio** on the phone. On a radio with one receiver, Tune changes its one channel.

Repeater Scout waits while that band is receiving, while you transmit, and for 10 seconds after.

Don't select another band while the phone says "Tuning…". The radio would take the rest of the settings on the band you selected.

## What to expect from a radio

A radio that Hamlib can't give a frequency, an offset direction, an offset or a tone isn't supported. The log names what's missing, and Repeater Scout runs in collect mode.

Limits to know about:

- **No D-STAR.** Hamlib can't set D-STAR call signs, so every radio is offered FM repeaters only.
- **DCS works on few radios.** On a radio Hamlib can't send a DCS code to, a DCS repeater is refused rather than tuned without its code. The radios that can take one then stay silent unless the repeater sends the code back.
- **Transmitting isn't always visible.** Some radios can't say when they're transmitting. Repeater Scout can't wait for you to finish talking on those, so don't press Tune while you transmit. In the same way, some can't report their squelch. The log says so when the radio connects.
- **Some settings can't be read back.** Every setting the radio can report is checked after a tune, and a difference counts as a failure. The log names the ones it can't report. Icoms can't report through Hamlib whether FM is wide or narrow.
- **Some radios change bands when they connect.** Hamlib selects a band itself when it opens some radios, and it opens the radio again after every lost link. Check which band is selected after the log says the radio is connected. Over Bluetooth, Repeater Scout refuses every band select on its way to a radio that speaks CI-V, so those radios keep their band.
- **One program at a time.** Close any other program that uses the radio's serial port.

## Over Bluetooth

An Icom radio that carries CI-V over Bluetooth needs no cable. Its manual says how to turn Bluetooth on and put it in pairing mode.

1. Turn the radio's Bluetooth on, and put it in pairing mode.

2. On the Pi, find the radio's address:

	```
	$ bluetoothctl
	[bluetooth]# agent DisplayYesNo
	[bluetooth]# default-agent
	[bluetooth]# scan bredr
	[NEW] Device AA:BB:CC:DD:EE:FF your radio's name
	[bluetooth]# scan off
	```

3. Pair. Both ends show a code. Confirm it on the radio, and answer `yes` on the Pi.

	```
	[bluetooth]# pair AA:BB:CC:DD:EE:FF
	[bluetooth]# trust AA:BB:CC:DD:EE:FF
	[bluetooth]# quit
	```

4. Put the radio in the config, with its address:

	```toml
	[radio]
	model = "the name from rigctl -l"
	device = "bluetooth:AA:BB:CC:DD:EE:FF"
	```

Don't set up `/dev/rfcomm0`. Repeater Scout opens the link itself.

What to expect:

- **Connecting can take a few tries.** The first one after the radio has been idle often fails with "Host is down". Repeater Scout tries again after 2, 4 and then every 8 seconds.
- **"Connection refused" that won't go away** means the radio's Bluetooth serial service has jammed. Too many quick connections cause it. Turn the radio off and on. Repeater Scout holds one link for the whole session to keep this from happening, so don't let another program connect to the radio too.
- **Turning the radio off and on can lose the tone.** A radio can come back on the same frequency with its tone switched off. Once the link is back, Repeater Scout sends the last repeater's mode, offset and tone again, if the selected band is still on its frequency.

Every command on its way to a Bluetooth Icom is checked against a short list of allowed ones, in `scout/radio/bluetooth.py`. Anything that could key the transmitter or select a band is stopped there.

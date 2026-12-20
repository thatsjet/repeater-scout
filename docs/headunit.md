# The head unit's firmware and protocol

The head unit is a Pico 2 W with a Pimoroni Display Pack 2.0, four lit 30 mm arcade buttons and a piezo buzzer. It talks to the Pi over its one USB cable. The Pi decides everything, and the head unit draws, lights, beeps and reports presses.

| File | Runs on | Does |
|------|---------|------|
| `scout/headunit.py` | Pi | Turns a `ScoutState` into the screen, the button lights and the brightness. Holds the buzzer rhythms. Decides what each press does. Encodes and parses the protocol. |
| `headunit/main.py` | Pico | Draws screens, drives the button LEDs and the buzzer, and reports presses. |
| `headunit/logic.py` | Pico | Everything in the firmware that doesn't touch hardware, so the tests can run it on a Mac. Holds the pin plan. |
| `headunit/buzzer_test.py` | Pico | Plays the five buzzer rhythms for judging by ear. |

The screens follow the big-text layout Jet approved on the real screen on 2026-12-19. The tests check each one word for word, and check that no text is smaller than 34 px (ISC-80).

![The screen with the first layout's small text, next to a pair of reading glasses for scale](photos/head-unit-small-text.jpg)

*The first layout on the real screen, next to a pair of glasses for scale. Most of it was too small to read.*

![The screen with large text: Accept, 12 mi, 147.250, Grants Pass, Skip, + 136.5](photos/head-unit-big-text.jpg)

*The mockup that replaced it. The finished version adds an arrow beside each button's label.*

## Wire the buttons

Wire the four buttons to these slots of the pin table in [build guide step 5](build-guide.md#step-5-the-head-unit-on-the-bench). Each switch goes to its GPIO and ground. Each LED goes to its GPIO and ground. The wires go on the Pico Omnibus's free landing area. Follow the GP labels printed there, because its headers mirror the Pico's.

| Button | Beside screen corner | Arcade slot | Switch | LED |
|--------|----------------------|-------------|--------|-----|
| Accept | top left | 1 | GP0 | GP9 |
| Skip | bottom left | 2 | GP1 | GP10 |
| Quiet | top right | 4 | GP3 | GP21 |
| Power | bottom right | 5 | GP4 | GP22 |

The buzzer transistor's base goes to GP27 through 1 kΩ, as the build guide shows. Slots 3 and 6 stay spare.

Slots 3 and 6 are skipped because of how the RP2350 shares its PWM channels. GPIO n drives PWM channel ((n >> 1) mod 8, A or B). Slot 3's LED (GP11) would share channel 5B with the buzzer on GP27, and slot 6's LED (GP26) would share 5A with GP10. The chosen slots give every LED, the backlight (GP20) and the buzzer a channel of its own, and a test keeps it that way. GP21 still shares PWM slice 2 with the backlight, so the firmware runs the button lights at 2289 Hz, the frequency PicoGraphics gives the backlight. MicroPython lights nothing until a frequency is set.

The firmware holds the Display Pack's own RGB LED (GP6 to GP8) off as plain outputs. GP22 shares channel 3A with GP6, so GP6 must never become a PWM pin.

Set the buzzer type in `headunit/logic.py`. Leave `BUZZER_TONE_HZ = 0` for an active buzzer, which the firmware switches on and off. For a passive buzzer, set it to the buzzer's rated frequency, such as `2700`. Build guide step 5 says how to tell the two apart.

## Load the firmware

1. Flash Pimoroni MicroPython v1.29.0-2 for the Pico 2 W, as build guide step 5 describes.
2. On the Mac, install `mpremote`:

	```
	pip install mpremote
	```

3. Download Atkinson Hyperlegible Bold from [Google Fonts](https://fonts.google.com/specimen/Atkinson+Hyperlegible) and unzip it.
4. Clone the `feature/port-to-c17` branch of [lowfatcode/alright-fonts](https://github.com/lowfatcode/alright-fonts) and install the two packages it needs. The `main` branch writes an older file layout that this Pimoroni release can't read.

	```
	git clone -b feature/port-to-c17 https://github.com/lowfatcode/alright-fonts.git
	pip install freetype-py simplification
	```

	From its folder, convert the font with the characters the screens use. Its `--corpus` option crashes, so pass the characters themselves:

	```
	./afinate --characters "$(cat ~/repeater-scout/headunit/font-characters.txt)" --font AtkinsonHyperlegible-Bold.ttf AtkinsonHyperlegible-Bold.af
	```

5. With the Pico plugged into the Mac, copy the firmware and the font to the board's root:

	```
	mpremote cp headunit/logic.py headunit/main.py :
	mpremote cp AtkinsonHyperlegible-Bold.af :
	mpremote reset
	```

The screen shows "Repeater Scout" with "Starting" under it. The head unit keeps that screen until the Pi sends one.

Without the `.af` file, or if it can't read it, the firmware draws with PicoGraphics' built-in bitmap font. That font has ASCII only, so `−` shows as `-`. Use it for bench work only.

To update the firmware, run the same `mpremote cp` and `mpremote reset` commands. Always finish with `mpremote reset`, a full reset, and not Ctrl-D, a soft one that can freeze the font engine. `mpremote` stops the running `main.py` with Ctrl-C before it copies.

## Judge the buzzer rhythms

The five rhythms are provisional until you judge them by ear (ISC-40).

1. Play music in the cab at your usual volume.
2. With `logic.py` and `main.py` on the board, run the test from the repo folder:

	```
	mpremote reset
	sleep 3
	mpremote resume run headunit/buzzer_test.py
	```

	Run all three each time, and keep `resume`. Without it, `mpremote run` soft-resets the board, and Pimoroni's font engine can freeze the board when it starts again without a full reset. If that happens, unplug the Pico and plug it back in.

The screen names each rhythm while it plays three times. Then the next one starts. Press Ctrl-C to stop, then run `mpremote reset` to start the head unit again.

To try a different rhythm, edit its numbers in `BENCH` in `headunit/logic.py`, copy `logic.py` to the board, and run the three commands again. When you keep a change, copy the numbers into `RHYTHMS` in `scout/headunit.py` as well. A test fails until the two match, because the Pi sends `RHYTHMS` during a drive.

## Connect it to the Pi

Plug the head unit into a blue USB 3 port. It shows up as `/dev/serial/by-id/usb-MicroPython_Board_in_FS_mode_<serial>-if00`. USB serial ignores the baud rate.

To watch it by hand, put the port in raw mode and read it:

```
stty -F /dev/serial/by-id/usb-MicroPython* raw -echo
cat /dev/serial/by-id/usb-MicroPython*
```

You should see a hello line every 2 s. Each button press prints a press line. In a second terminal, send it a brightness change:

```
printf '{"type":"brightness","level":0.3}\n' > /dev/serial/by-id/usb-MicroPython*
```

The backlight dims, and the hello lines stop, because the head unit has now heard from the Pi.

On the Pi, `scout/headunit_link.py` opens this port. It sends the messages `scout/headunit.py` builds, and reads the presses.

## Protocol reference

Each message is one JSON object on one line, in UTF-8, ending in a newline. The `type` field names the message.

The head unit ignores any line it can't use: bad JSON, an unknown `type`, a field of the wrong type or range, or a line over 8 KB. The Pi refuses any line from the head unit that isn't one of the three messages below, including any line over 256 bytes. That covers the MicroPython banner and tracebacks.

### Pi to head unit

| `type` | Fields | Example |
|--------|--------|---------|
| `screen` | `corners`: an object from button name to label. `texts`: a list of lines of text. | See below. |
| `lights` | One mode per button: `off`, `steady`, `dim`, `pulse` or `blink`. | `{"type":"lights","accept":"pulse","skip":"steady","quiet":"off","power":"dim"}` |
| `buzz` | `name`, and `ms`: milliseconds on, off, on and so on. Up to 16 values, each 1 to 5000. A new rhythm replaces one that is playing. | `{"type":"buzz","name":"ahead","ms":[120,100,120]}` |
| `brightness` | `level`, 0 to 1. It sets the backlight and scales every button light. | `{"type":"brightness","level":0.45}` |

A line of text is `{"text", "y", "size", "colour", "align"}`. `y` is its baseline, in pixels from the top of the 320x240 screen. `size` is the font size in pixels, 34 to 160. `colour` is `#RRGGBB`. `align` is `left`, `right` or `center`. A label is `{"text", "colour"}`, always drawn at 34 px.

The firmware does the parts that need the font's real widths:

- It shrinks a line that's too wide for the screen, down to 34 px. If the line still doesn't fit, it drops whole words from the end.
- It puts each label in its button's corner, with an arrow pointing out at the button.
- While a rhythm plays, a new screen waits until it ends, because a redraw would stretch a beep.

The proposal screen:

```
{"type":"screen",
 "corners":{"accept":{"text":"ACCEPT","colour":"#FFB000"},"skip":{"text":"SKIP","colour":"#FFFFFF"}},
 "texts":[{"text":"12 mi","y":30,"size":34,"colour":"#FFB000","align":"right"},
          {"text":"147.250","y":101,"size":78,"colour":"#FFFFFF","align":"left"},
          {"text":"Grants Pass","y":154,"size":46,"colour":"#FFFFFF","align":"left"},
          {"text":"+ 136.5","y":228,"size":34,"colour":"#FFFFFF","align":"right"}]}
```

### Head unit to Pi

| `type` | When | Example |
|--------|------|---------|
| `hello` | At boot, then every 2 s until the first message from the Pi arrives. The Pi answers with the screen, the lights and the brightness. | `{"type": "hello", "firmware": "0.2.0"}` |
| `press` | Once per press: when the button is released, or when it has been held 3 s. A press held past 3 s sends nothing more at release. `ms` is how long it was held. | `{"type": "press", "button": "power", "ms": 3004}` |
| `error` | When the firmware's loop raises an exception, at most once a second. The loop keeps running. | `{"type": "error", "message": "OSError(5,)"}` |

### What a press does

`scout.headunit.action_for()` decides. Skip's and Quiet's effects on proposals and alerts belong to the rest of the program.

| State | Accept | Skip | Quiet | Power |
|-------|--------|------|-------|-------|
| Proposing, radio connected | tunes Sub, or Main if `accept_tunes` says so | next candidate, if one is waiting | silences alerts, or brings them back | shuts down if held 3 s or more |
| Proposing, no radio | nothing | next candidate, if one is waiting | the same | the same |
| Not yet | nothing | cancels the tune | the same | the same |
| Starting, watching, tuned, no position | nothing | nothing | the same | the same |
| Countdown | cancels it | cancels it | cancels it | cancels it, at any length |
| Shutting down | nothing | nothing | nothing | nothing |

A Power press shorter than 3 s does nothing except during the countdown (ISC-37, ISC-38).

A label with an arrow names the button beside it. Text in a corner with no arrow, such as the distance, is only information. Accept and Skip have no label exactly when they do nothing (ISC-71). Quiet and Power have their names printed on the panel, so they get a label only during the countdown, where every button says "CANCEL".

GPS, SDR and radio trouble shows by name, worst first, and nothing shows when all is well (ISC-36).

### Lights and rhythms

| Light | Mode |
|-------|------|
| Accept | `pulse` while it can tune the radio, otherwise `off` |
| Skip | `steady` while it can step to another candidate or cancel a tune |
| Quiet | `steady` while alerts are silenced |
| Power | `dim` while Repeater Scout runs, `blink` during the countdown, `off` while shutting down |

`dim` is 15 % brightness. `pulse` breathes between 10 % and full every 1.6 s. `blink` is on for 0.5 s and off for 0.5 s. At night the Pi sends brightness 0.45, which dims the backlight and every light without changing a colour.

| Rhythm | `name` | ms |
|--------|--------|----|
| Two short: a repeater ahead | `ahead` | 120 on, 100 off, 120 on |
| One short: tuned | `tuned` | 120 |
| One long: not yet | `not_yet` | 600 |
| Four quick: look at the screen | `look` | 80 on and 80 off, four times |
| Long, short, long: shutting down | `shutdown` | 400, 150, 120, 150, 400. It repeats every 15 s during the countdown. |

## What only the real hardware can check

The tests run on a Mac. They cover the Pi side, the firmware's logic under CPython and MicroPython 1.29.0, and `main.py` on fake hardware. These checks need the built head unit:

- **Reading distance.** Read every screen from the driver's seat, by day and at night (ISC-80).
- **Colours and night brightness.** Check that amber and red read apart on the IPS panel, and that a backlight of 0.45 is comfortable at night.
- **Button light levels.** All four LEDs light and pulse at 3.3 V (checked 2026-12-19). Check `dim` and night brightness by eye, and every light in sun. Check that changing Quiet's light (GP21) doesn't flicker the backlight, which shares its PWM slice.
- **The buzzer.** Find out whether it's active or passive, then judge the five rhythms over music (ISC-40).
- **Buttons.** Checked 2026-12-19 on the Pico with jumper wires: all four switches read, 14 presses made exactly 14 reports, and Power held 2.4 s was a short press while 3 s was reported as a hold, once. Check the shutdown itself with the head unit on the Pi (ISC-37, ISC-38).
- **Draw time.** A screen takes 0.08 to 0.10 s to draw (measured 2026-12-19 on 18 screens). Check that a press during a redraw still counts. Button reading and the light animation pause while the screen draws.
- **USB serial.** Check that hello reaches the Pi, that long screen messages arrive whole, and that the buttons stay responsive while the Pi has the port open but isn't reading.
- **Power draw.** Read the inline USB meter with the backlight full and every light lit. ISC-46 needs under 1 W.

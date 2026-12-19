# The head unit's firmware and protocol

The head unit is a Pico 2 W with a Pimoroni Display Pack 2.0, four lit 30 mm arcade buttons and a piezo buzzer. It talks to the Pi over its one USB cable. The Pi decides everything, and the head unit draws, lights, beeps and reports presses.

| File | Runs on | Does |
|------|---------|------|
| `scout/headunit.py` | Pi | Turns a `ScoutState` into the screen, the button lights and the brightness. Holds the buzzer rhythms. Decides what each press does. Encodes and parses the protocol. |
| `headunit/main.py` | Pico | Draws screens, drives the button LEDs and the buzzer, and reports presses. |
| `headunit/logic.py` | Pico | Everything in the firmware that doesn't touch hardware, so the tests can run it on a Mac. Holds the pin plan. |
| `headunit/buzzer_test.py` | Pico | Plays the five buzzer rhythms for judging by ear. |

The screens follow the G1 design pack Jet approved on 2026-12-13. The tests check each one word for word.

## Wire the buttons

Wire the four buttons to these slots of the pin table in [build guide step 5](build-guide.md#step-5-the-head-unit-on-the-bench). Each switch goes to its GPIO and ground. Each LED goes to its GPIO and ground. The wires go on the Pico Omnibus's free landing area. Follow the GP labels printed there, because its headers mirror the Pico's.

| Button | Beside screen corner | Arcade slot | Switch | LED |
|--------|----------------------|-------------|--------|-----|
| Accept | top left | 1 | GP0 | GP9 |
| Skip | bottom left | 2 | GP1 | GP10 |
| Quiet | top right | 4 | GP3 | GP21 |
| Power | bottom right | 5 | GP4 | GP22 |

The buzzer transistor's base goes to GP27 through 1 kΩ, as the build guide shows. Slots 3 and 6 stay spare.

Slots 3 and 6 are skipped because of how the RP2350 shares its PWM channels. GPIO n drives PWM channel ((n >> 1) mod 8, A or B). Slot 3's LED (GP11) would share channel 5B with the buzzer on GP27, and slot 6's LED (GP26) would share 5A with GP10. The chosen slots give every LED, the backlight (GP20) and the buzzer a channel of its own, and a test keeps it that way. GP21 still shares PWM slice 2 with the backlight, so the firmware never sets that slice's frequency.

The firmware holds the Display Pack's own RGB LED (GP6 to GP8) off as plain outputs. GP22 shares channel 3A with GP6, so GP6 must never become a PWM pin.

Set the buzzer type in `headunit/logic.py`. Leave `BUZZER_TONE_HZ = 0` for an active buzzer, which the firmware switches on and off. For a passive buzzer, set it to the buzzer's rated frequency, such as `2700`. Build guide step 5 says how to tell the two apart.

## Load the firmware

1. Flash Pimoroni MicroPython v1.29.0-2 for the Pico 2 W, as build guide step 5 describes.
2. On the Mac, install `mpremote`:

	```
	pip install mpremote
	```

3. Download Atkinson Hyperlegible Regular and Bold from [Google Fonts](https://fonts.google.com/specimen/Atkinson+Hyperlegible) and unzip them.
4. Clone the `feature/port-to-c17` branch of [lowfatcode/alright-fonts](https://github.com/lowfatcode/alright-fonts) and install the two packages it needs. The `main` branch writes an older file layout that this Pimoroni release can't read.

	```
	git clone -b feature/port-to-c17 https://github.com/lowfatcode/alright-fonts.git
	pip install freetype-py simplification
	```

	From its folder, convert both fonts with the characters the screens use. Its `--corpus` option crashes, so pass the characters themselves:

	```
	./afinate --characters "$(cat ~/repeater-scout/headunit/font-characters.txt)" --font AtkinsonHyperlegible-Regular.ttf AtkinsonHyperlegible-Regular.af
	./afinate --characters "$(cat ~/repeater-scout/headunit/font-characters.txt)" --font AtkinsonHyperlegible-Bold.ttf AtkinsonHyperlegible-Bold.af
	```

5. With the Pico plugged into the Mac, copy the firmware and the two fonts to the board's root:

	```
	mpremote cp headunit/logic.py headunit/main.py :
	mpremote cp AtkinsonHyperlegible-Regular.af AtkinsonHyperlegible-Bold.af :
	mpremote reset
	```

The screen shows "Repeater Scout" with "STARTING" at the top right. The head unit keeps that screen until the Pi sends one.

Without the two `.af` files, or if it can't read them, the firmware draws with PicoGraphics' built-in bitmap font. That font has ASCII only, so `·` and `−` show as `-`. Use it for bench work only.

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

The Pi program that opens this port and sends the state isn't written yet. `scout/headunit.py` builds every message that program sends and parses every line it reads.

## Protocol reference

Each message is one JSON object on one line, in UTF-8, ending in a newline. The `type` field names the message.

The head unit ignores any line it can't use: bad JSON, an unknown `type`, a field of the wrong type or range, or a line over 8 KB. The Pi refuses any line from the head unit that isn't one of the three messages below, including any line over 256 bytes. That covers the MicroPython banner and tracebacks.

### Pi to head unit

| `type` | Fields | Example |
|--------|--------|---------|
| `screen` | `status`: a list of spans. `corners`: an object from button name to span. `body`: a list of lines, each `{"gap": px, "spans": [...]}`. `note`: a span or `null`. | See below. |
| `lights` | One mode per button: `off`, `steady`, `dim`, `pulse` or `blink`. | `{"type":"lights","accept":"pulse","skip":"steady","quiet":"off","power":"dim"}` |
| `buzz` | `name`, and `ms`: milliseconds on, off, on and so on. Up to 16 values, each 1 to 5000. A new rhythm replaces one that is playing. | `{"type":"buzz","name":"ahead","ms":[120,100,120]}` |
| `brightness` | `level`, 0 to 1. It sets the backlight and scales every button light. | `{"type":"brightness","level":0.45}` |

A span is `{"text", "size", "colour", "bold", "gap", "x"}`. `size` is the font size in pixels on the 320x240 screen. `colour` is `#RRGGBB`. `gap` is the space in pixels after the previous span on the same line. `x` is `null`, or a fixed column in pixels from the left margin. A span whose text is `✓` draws a check mark.

The firmware places the parts of a screen as the design pack does:

- The body is centred between a 30 px top bar and a 30 px bottom bar. Spans on a line share a baseline. A line of one span wraps.
- Each corner label sits beside its button, with an arrow pointing out at it.
- The status line takes the top right unless Quiet's corner has a label.
- The note takes the bottom left, or the bottom right when Skip's corner has a label.
- While a rhythm plays, a new screen waits until it ends, because a redraw would stretch a beep.

The proposal screen, shortened:

```
{"type":"screen",
 "status":[{"text":"GPS 2s","size":9,"colour":"#8F8F8F","bold":true,"gap":8,"x":null}, ...],
 "corners":{"accept":{"text":"ACCEPT","size":12,"colour":"#FFB000","bold":true,"gap":8,"x":null}, ...},
 "body":[{"gap":0,"spans":[{"text":"AHEAD · 12 MI","size":14,"colour":"#FFB000","bold":true,"gap":8,"x":null}]},
         {"gap":4,"spans":[{"text":"147.250","size":60, ...},{"text":"+","size":40,"colour":"#FFB000", ...}]}, ...],
 "note":null}
```

### Head unit to Pi

| `type` | When | Example |
|--------|------|---------|
| `hello` | At boot, then every 2 s until the first message from the Pi arrives. The Pi answers with the screen, the lights and the brightness. | `{"type": "hello", "firmware": "0.1.0"}` |
| `press` | Once per press: when the button is released, or when it has been held 3 s. A press held past 3 s sends nothing more at release. `ms` is how long it was held. | `{"type": "press", "button": "power", "ms": 3004}` |
| `error` | When the firmware's loop raises an exception, at most once a second. The loop keeps running. | `{"type": "error", "message": "OSError(5,)"}` |

### What a press does

`scout.headunit.action_for()` decides. Skip's and Quiet's effects on proposals and alerts belong to the rest of the program.

| State | Accept | Skip | Quiet | Power |
|-------|--------|------|-------|-------|
| Proposing, radio connected | tunes Sub | next candidate, if one is waiting | silences alerts, or brings them back | shuts down if held 3 s or more |
| Proposing, no radio | nothing | next candidate, if one is waiting | the same | the same |
| Not yet | nothing | cancels the tune | the same | the same |
| Starting, watching, tuned, no position | nothing | nothing | the same | the same |
| Countdown | cancels it | cancels it | cancels it | cancels it, at any length |
| Shutting down | nothing | nothing | nothing | nothing |

A Power press shorter than 3 s does nothing except during the countdown (ISC-37, ISC-38).

Quiet and Power have their names printed on the panel, so their screen corners stay free for the status line and notes. Their corners show a label only during the countdown, where both say "CANCEL". The Accept and Skip corners are blank exactly when that button does nothing (ISC-71).

### Lights and rhythms

| Light | Mode |
|-------|------|
| Accept | `pulse` while it can tune Sub, otherwise `off` |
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

- **Text position.** Checked 2026-12-19 on two proposal screens, copied back from the board: the text sits on its baselines at the design's size. Check the other screens the same way, and capture each one for ISC-71.
- **Fonts.** The converted fonts draw `·` (checked 2026-12-19). Check `−`.
- **Colours and night brightness.** Check that amber and red read apart on the IPS panel, and that a backlight of 0.45 is comfortable at night.
- **Button light levels.** Check `dim`, `pulse` and night brightness on the real LEDs at 3.3 V, and in sun. Check that changing Quiet's light (GP21) doesn't flicker the backlight, which shares its PWM slice.
- **The buzzer.** Find out whether it's active or passive, then judge the five rhythms over music (ISC-40).
- **Buttons.** Check that every switch reads, that the 20 ms debounce holds on the real switches, and that a 3 s Power hold reports once. The Pi doesn't act on that report yet, so the shutdown itself (ISC-37, ISC-38) waits for the Pi program.
- **Draw time.** A proposal screen takes 0.21 to 0.29 s to draw with `ANTIALIAS_BEST` (measured 2026-12-19). Check that a press during a redraw still counts. Button reading and the light animation pause while the screen draws.
- **USB serial.** Check that hello reaches the Pi, that long screen messages arrive whole, and that the buttons stay responsive while the Pi has the port open but isn't reading.
- **Power draw.** Read the inline USB meter with the backlight full and every light lit. ISC-46 needs under 1 W.

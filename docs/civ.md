# ID-5100A CI-V reference

This page records how Repeater Scout talks to the Icom ID-5100A over CI-V: the connection, every command the driver sends, the commands it never sends, and how it tunes the SUB band without moving the band you talk on. The driver is `scout/radio/id5100.py`. For any other radio, see [radios.md](radios.md).

Everything here comes from Icom's documents and from Hamlib, not from a radio. Every command waits for the bench in January. [Bench checks](#bench-checks) lists what to confirm, in order.

## Sources

Page numbers are the printed numbers in the Full Manual.

- **Full Manual.** Icom, *ID-5100A/E Full Manual*, 358 pages, PDF dated 2015-05-14, from [Icom America's ID-5100A page](https://www.icomamerica.com/support/manual/1525/) (`ID-5100_ENG_CD_3.pdf`). The CI-V section is pages 13-16 to 13-22. The command table on p. 13-17 says "see p. 13-18" for data formats, but in this revision they are on p. 13-19 and p. 13-20.
- **Release E2 notes.** Icom, *ID-5100A/ID-5100E Firmware update information, Release E2* (A-7115-7EX), [Icom America](https://www.icomamerica.com/support/manual/1549/). It adds commands 22 03 to 22 05 and 23 01.
- **Release E3 notes.** Icom, *ID-5100A/ID-5100E Release E3* (A7115-8EX-1), [Icom America](https://www.icomamerica.com/support/manual/1566/). It adds command 07 with no subcommand (VFO mode) and command 16 5D (tone setting). Icom released E3 on 2015-05-22.
- **Releases E4 to E7.** Icom America's firmware pages for [E4](https://www.icomamerica.com/support/firmware_driver/2433/), [E5](https://www.icomamerica.com/support/firmware_driver/2434/), [E6](https://www.icomamerica.com/support/firmware_driver/2435/) and [E7](https://www.icomamerica.com/support/firmware_driver/2589/) list no CI-V changes. E7, from 2020-01-24, is the latest.
- **Hamlib.** [`rigs/icom/id5100.c`](https://github.com/Hamlib/Hamlib/blob/master/rigs/icom/id5100.c), read 2026-12-13, and [issue #1218](https://github.com/Hamlib/Hamlib/issues/1218).

## Connection

| Item | What the documents say | Driver default | Status |
|---|---|---|---|
| Jack | [SP2]: ring is CI-V data, sleeve is ground, tip is speaker audio (Full Manual p. 13-16, ISA constraints) | | to confirm on the bench |
| CI-V address | 8Ch by default, settable from 01h to DFh (p. 12-57) | `0x8C` | to confirm on the bench (ISC-1) |
| Baud rate | Auto by default, or 4800, 9600 or 19200 bps. Auto follows the controller's rate (p. 12-57) | 19200 | to confirm on the bench (ISC-1) |
| CI-V Transceive | OFF by default (p. 12-57) | leave OFF | to confirm on the bench |
| Echo | The one-wire bus returns every frame to its sender. The driver skips its own frames | | to confirm on the bench |
| Bluetooth | With the UT-133, the Bluetooth serial port carries CI-V, with echo off by default (p. 12-70) | not used | to confirm on the bench |
| Firmware | Release E3 or later, for commands 07 and 16 5D | | to confirm on the bench |

The driver runs at 19200 bps because a faster rate shortens the time SUB is MAIN during a tune. Leave CI-V Transceive OFF. When it is ON, the radio sends frames of its own when you change a setting, and those frames can collide with the driver's.

The Bluetooth row answers part of the ISA's open question about the UT-133: the manual says it carries CI-V. Repeater Scout doesn't use it yet.

### Frame format

Every frame starts with FE FE and ends with FD (Full Manual p. 13-16):

```
FE FE 8C E0 <command> [<subcommand>] [<data>] FD     controller to radio
FE FE E0 8C FB FD                                     radio: OK
FE FE E0 8C FA FD                                     radio: NG
```

The radio answers a read with the same command and subcommand, followed by the value. Numbers are BCD, two decimal digits a byte.

## Tuning SUB without moving your band

This section answers the band-safety question in the ISA (ISC-31).

### The answer: the ID-5100A has no way to write the unselected band

Every CI-V command acts on the MAIN band. The only command that reaches the other band is 07 D0 or 07 D1, and it makes that band MAIN. The evidence:

- The command table (Full Manual p. 13-17) defines 07 D0 as "Select A band. Dualwatch: Set the Main band as the A band. Single watch: Select the A band", and 07 D1 the same way for the B band.
- The table has no command 25, 26 or 29, and no selected or unselected flag on any command. Releases E2 and E3 added no such command, and E4 to E7 list no CI-V changes.
- The MAIN band is the one you transmit on. The manual's touch screen guide says "MAIN band: Used for TX or radio's settings" (p. iii). Hamlib issue #1218 says the same: "On the ID-5100, Main is always the TX vfo."
- Hamlib's `id5100.c` sends 07 D0 for Main or A and 07 D1 for Sub or B. To read the Sub frequency, `id5100_get_split_freq` selects Sub, reads, and selects Main again. Hamlib has no other path either.

The A band is the left half of the screen and the B band the right half (Full Manual p. 2-3). Either one can be MAIN. When you touch the SUB band, it becomes MAIN (p. 2-15).

So the driver can't write SUB without making it MAIN for a moment. While SUB is MAIN, pressing PTT transmits on SUB's frequency. That moment is the cost of tuning SUB on this radio.

SUB can receive D-STAR. The manual shows MAIN in FM with SUB in DV (p. 2-15), and describes monitoring a D-STAR repeater on SUB (p. 7-20). To talk through a repeater on SUB, you make SUB your MAIN band.

### What `tune` does

`ID5100Driver.tune` makes the moment as short as it can, and checks every step.

1. With your band still MAIN, it reads only.
	- 16 59 must report Dualwatch. In single watch there is no SUB band, and 07 D0 or 07 D1 would change the band you hear.
	- 15 11, the RF power meter, must read 0, meaning the radio isn't transmitting.
	- It reads your band's settings: 03 (frequency), 04 (mode), 0F (duplex), 0C (offset), 16 5D (tone setting), 1B 00 (repeater tone), 1B 02 (DTCS code) and 1F 01 (DV call signs).
	- If your band already reads the repeater's frequency and mode, it stops. Tuning SUB there would make the two bands hard to tell apart.
2. It finds your band. The radio doesn't report which band is MAIN, but selecting the band that is already MAIN changes nothing. So it sends 07 D1 and reads MAIN again. If MAIN now reads differently, B was SUB, and your band is A. If MAIN reads the same, B was already MAIN, so it sends 07 D0 and checks again. It stops reading at the first setting that differs, so this usually costs one read. If neither selection changes what MAIN reads, the bands are set alike, and it stops without writing.
3. With SUB as MAIN, it writes.
	- 15 01 must report SUB's squelch closed. The driver never retunes SUB while it receives a signal (ISC-8).
	- 07 puts SUB in VFO mode.
	- It writes the frequency, the mode, the duplex direction, the offset, and then the tone value before the tone mode that sends it. For D-STAR it writes DSQL and CSQL off and then the call signs. The frequency goes first because the Auto Repeater function can change duplex when the frequency changes (Full Manual p. 11-6).
	- It reads every value back and stops if one differs.
4. It gives MAIN back. It sends 07 D0 or 07 D1 for your band, then reads all eight settings from step 1. If any differ, it raises a `RadioError` that tells you to check your band. Step 4 runs even when step 3 fails.

The driver writes nothing while your band is MAIN. `tests/test_civ.py` proves it against the simulator in every scenario: you on A, you on B, every kind of request, every refusal, a refused write and a link lost mid-tune.

### Tuning MAIN instead

With `accept_tunes = "main"` in the config (ISC-84), `tune` puts the repeater on your own band. It checks 15 11 and 15 01 for that band as above, writes the same settings with 07 and the commands in step 3, and reads them back. It never sends 07 D0 or 07 D1, so SUB is never selected or written, and it works in single watch too.

### How long SUB is MAIN

These numbers come from the simulator's log, from the 07 command that makes SUB MAIN through the 07 command that gives MAIN back. The wire time counts each request and reply at 10 bits a byte. It is a lower bound, because the radio's time to answer each command isn't known until the bench.

| Tune | Exchanges | Bytes | Wire time at 19200 | at 9600 | at 4800 |
|---|---|---|---|---|---|
| FM with a CTCSS tone | 16 | 269 | 140 ms | 280 ms | 560 ms |
| FM with no tone | 14 | 232 | 121 ms | 242 ms | 483 ms |
| D-STAR | 16 | 311 | 162 ms | 324 ms | 648 ms |

The count is the same whichever band you are on. When you are on B, the driver also sends one 07 D1 that changes nothing before it takes SUB.

### What can still go wrong

- **PTT while SUB is MAIN.** The radio transmits on SUB's frequency, with whatever SUB holds at that moment. The driver checks the transmitter before it starts and refuses while transmitting. The controller also waits 10 s after a transmission ends (ISC-9).
- **The link drops while SUB is MAIN.** The driver can't send the 07 command that gives MAIN back. It raises a `RadioError` that says to check which band is MAIN. It doesn't give MAIN back on its own the moment the link returns, because by then you may be talking on that band. The next tune gives it back first, once you're not transmitting. When a repeater was already on SUB, that tune comes by itself, behind the same guards as Accept (ISC-85).
- **You touch the radio during a tune.** If you turn your band's dial or touch [SUB] between step 1 and step 2, the driver can take your band for SUB. The check in step 4 then reports a changed band, but only after the writes.
- **Both bands read alike.** The driver refuses to tune, and A is MAIN at the end. If you were on B, MAIN moved to A, which reads the same as B in all eight settings.

## Commands the driver sends

Each frame is `FE FE 8C E0`, then the bytes below, then `FD`. Every command is in the Full Manual's command table on p. 13-17. Every one is to confirm on the bench.

| Purpose | Bytes | Reply | Data format |
|---|---|---|---|
| Read MAIN's frequency | `03` | `03` and 5 bytes | p. 13-19 |
| Read MAIN's mode | `04` | `04` and 2 bytes | p. 13-19 |
| Set the frequency | `05` and 5 bytes | OK | p. 13-19 |
| Set the mode | `06 05 01` FM, `06 05 02` FM-N, `06 17 01` DV | OK | p. 13-19 |
| VFO mode | `07` | OK | Release E3 |
| Make A or B the MAIN band | `07 D0` for A, `07 D1` for B | OK | p. 13-17 |
| Read the offset | `0C` | `0C` and 3 bytes | p. 13-19 |
| Set the offset | `0D` and 3 bytes | OK | p. 13-19 |
| Read the duplex direction | `0F` | `0F` and `10`, `11` or `12` | p. 13-17 |
| Set the duplex direction | `0F 10` simplex, `0F 11` DUP-, `0F 12` DUP+ | OK | p. 13-17 |
| Read the squelch | `15 01` | `15 01 00` closed, `15 01 01` open | p. 13-17 |
| Read the RF power meter | `15 11` | `15 11` and 0000 to 0255 | p. 13-17 |
| Read the watch mode | `16 59` | `16 59 00` single, `16 59 01` Dualwatch | p. 13-17 |
| Turn DSQL and CSQL off | `16 5B 00` | OK | p. 13-17 |
| Set the tone setting | `16 5D 00` off, `16 5D 01` TONE, `16 5D 06` DTCS(T) | OK | Release E3 |
| Set the repeater tone | `1B 00` and 3 bytes | OK | p. 13-19 |
| Set the DTCS code | `1B 02` and 3 bytes | OK | p. 13-19 |
| Set UR, RPT1 and RPT2 | `1F 01` and 24 characters | OK | p. 13-20 |

The driver also sends the read form of `16 5B`, `16 5D`, `1B 00`, `1B 02` and `1F 01`: the same bytes without data. The radio answers with the bytes and the value.

### Data formats

- **Frequency**, 5 bytes, least significant byte first. 147.250 MHz is `00 00 25 47 01`. The 1 Hz digit is always 0.
- **Offset**, 3 bytes, least significant byte first, in steps of 100 Hz. 600 kHz is `00 60 00` and 5 MHz is `00 00 05`. The radio accepts offsets up to 59.995 MHz (p. 12-12).
- **Repeater tone**, 3 bytes, most significant first, in tenths of a hertz. 136.5 Hz is `00 13 65`. The manual marks the first byte "Not necessary when setting a frequency". The driver sends all 3 bytes.
- **DTCS**, 3 bytes. The first byte holds the transmit and receive polarity, and the last three digits hold the code. Code 023 with normal polarity is `00 00 23`.
- **Call signs**, 24 ASCII characters: UR, then RPT1, then RPT2, 8 characters each. The driver always writes UR as `CQCQCQ` and two spaces (ISC-65). RPT1 and RPT2 put the call sign in the first 7 characters and the module letter in the 8th, such as `W7ABC  B`.

The driver chooses `16 5D 01` (TONE) for a CTCSS repeater and `16 5D 06` (DTCS(T)) for a DCS repeater. Both send the tone and leave the receiver open, so you hear the repeater whether or not it sends a tone back. For a repeater with no confirmed tone, it writes `16 5D 00` (off).

## Commands the driver never sends

The driver's command table, `Cmd` in `scout/radio/id5100.py`, holds none of these. `tests/test_civ.py` checks the table and every simulated session against this list (ISC-30).

| Bytes | What it does | Source |
|---|---|---|
| `1C 00` | `1C 00 01` switches the radio to transmit. The manual's PTT Auto REC item says recording starts "when switched to transmit by the CI-V command" | p. 13-17, p. 10-4 |
| `16 46` | Turns VOX on, so audio keys the transmitter | p. 13-17 |
| `14 16` | Sets VOX gain | p. 13-17 |
| `22 00`, `22 02` | Send DV data, and set DV data transmission to PTT or Auto. Release E2 warns that DV Data TX defaults to Auto, so data sent to the radio may be transmitted | p. 13-17, Release E2 |
| `16 5C` | Sets GPS TX mode | p. 13-17 |
| `18` | Turns the radio off or on | p. 13-17 |
| `1F 00`, `1F 02` | Set MY call sign and the DV TX message | p. 13-17 |
| `14 0A` | Sets RF power | p. 13-17 |

`1C 00` with no data reads the transmit state. The driver doesn't use it, because that read is the keying frame without its last data byte. It reads the RF power meter, `15 11`, instead.

## Squelch, S-meter and transmit state

These records answer ISC-4, ISC-5 and ISC-6 from the documents. Each one is to confirm on the bench.

- **Squelch (ISC-4).** The radio reports squelch. `15 01` reads the noise or S-meter squelch: `00` closed, `01` open. `15 05` reads the tone squelch and RF squelch status the same way (p. 13-17). The manual doesn't say which band either one reports in Dualwatch. The driver assumes MAIN, so it reads SUB's squelch only while SUB is MAIN during a tune.
- **S-meter (ISC-5).** The radio reports the S-meter. `15 02` reads 0000 to 0255, where 0000 is S0 and 0170 is S9 (p. 13-17). The manual doesn't say which band it reports. The driver doesn't read it.
- **Transmit state (ISC-6).** The driver polls `15 11`, the RF power meter, which reads 0026 at low power, 0077 at mid and 0255 at high (p. 13-17). It takes any reading above 0 to mean the radio is transmitting. The manual doesn't say what the meter reads while receiving, so that is a guess. If `15 11` answers NG, `tune` refuses to tune.

### What `poll()` reports

- `main_hz` from `03`.
- `transmitting` from `15 11`, or None if the radio answers NG.
- `tuned_hz` as SUB read back at the last tune. `poll()` doesn't read SUB, because that would make SUB MAIN.
- `squelch_open` as None, for the same reason.

With `accept_tunes = "main"`, `tuned_hz` is the same as `main_hz`, and `squelch_open` comes from `15 01`.

So ISC-2's SUB frequency comes from the read-back during each tune, not from polling. If you turn SUB's dial by hand, `tuned_hz` stays at the last tuned frequency until the next tune.

`poll()` reports `link_up` as False after the first read that gets no reply within `reply_timeout`, 0.5 s by default. A caller that polls at least every 4 s sees a lost link within 5 s (ISC-7). A caller that polls every 0.4 s sees the transmitter key within 0.5 s (ISC-6), if `15 11` behaves as the driver assumes.

## What the simulator assumes

`scout/radio/civ_sim.py` follows the Full Manual where the manual says something:

- the A and B bands, MAIN, Dualwatch, and the commands in this page
- receive coverage of 118 to 174 MHz and 375 to 550 MHz (p. 16-2, USA version)
- Auto Repeater on for duplex, the USA default, with its frequency ranges (p. 11-6)
- NG for any command it doesn't know

Where the manual is silent, the simulator guesses:

- Auto Repeater sets a 600 kHz offset on 2 m and 5 MHz on 70 cm. The manual gives 0.600 MHz as the default and says it depends on the band (p. 12-12).
- `07 D0` or `07 D1` changes nothing when that band is already MAIN.
- `15 11` reads 0000 while receiving and 0255 while transmitting.
- The radio refuses every write and band selection while it transmits.
- `15 01` reports MAIN's squelch.
- `1B 00` accepts all 3 data bytes.
- `16 42`, `16 43` and `16 4B` switch the same tone setting as `16 5D`. The driver doesn't send them; Hamlib does, when the tests run it against this simulator.
- Firmware before E3 answers NG to `07` alone and to `16 5D`.

## Bench checks

Run these on the radio in this order. Keep MAIN on a frequency nobody uses, and keep a dummy load on the antenna jack for checks that key the radio.

1. **Band safety.** This check comes first. Turn on Dualwatch with A as MAIN.
	1. Send `07 D1`. Confirm that B becomes MAIN and that nothing else changes on either band.
	2. Send `07 D1` again. Confirm that nothing changes.
	3. Send `07 D0`. Confirm that A is MAIN again, unchanged.
	4. Repeat steps 1 to 3 with B as MAIN, using `07 D0` first.
	5. Run `tune` with A as MAIN, then with B as MAIN. Confirm that SUB shows the repeater and that MAIN is your band, with its frequency, duplex, offset and tone unchanged.
	6. Turn on debug logging with timestamps for the `scout.radio.civ` logger, which logs every frame sent and received. Time the tune from the `07` that makes SUB MAIN to the `07` that gives MAIN back. Decide whether that window is acceptable.
2. **Address and baud (ISC-1).** With CI-V Baud Rate on Auto, send `03` at 19200 bps. Expect a frame from address 8C with a 5-byte frequency.
3. **Firmware.** Confirm that the radio runs Release E3 or later. Update it to E7 if not.
4. **Transmit state (ISC-6).** Key the radio into the dummy load. Confirm that `15 11` reads above 0 while transmitting and 0 while receiving. Time it against the PTT press.
5. **Squelch (ISC-4).** Open SUB's squelch with a signal while MAIN is quiet, then the other way round. Record which band `15 01` and `15 05` report.
6. **S-meter (ISC-5).** Read `15 02` on a known signal on each band. Record which band it reports.
7. **VFO mode.** Put SUB in memory mode, then in DR mode. Confirm that `07` moves SUB to VFO mode.
8. **Tones.** Confirm that `1B 00` takes 3 data bytes. If it answers NG, try 2 bytes. Confirm that `16 5D 01` and `16 5D 06` show TONE and DTCS(T) on the screen.
9. **Duplex.** Tune a 147.300 MHz repeater with a minus offset. Confirm that DUP- stays after Auto Repeater runs.
10. **D-STAR (ISC-65).** Tune a D-STAR repeater. Confirm that the screen shows DV, UR as CQCQCQ, and the repeater as RPT1 and its gateway as RPT2.
11. **Writes while transmitting.** Key the radio and send `07 D1`. Record whether the radio refuses it. The driver never sends it while transmitting, but the answer shows how much the transmit check protects.
12. **Bluetooth.** If you use the UT-133, repeat check 2 over its serial port.

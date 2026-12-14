# D-STAR header decoder

`scout/dstar.py` confirms a D-STAR repeater for ISC-66. It decodes the radio header that starts every D-STAR transmission, checks the header's CRC, and matches the repeater callsign in it to a listing. It has been tested only on synthetic signals. A recording from a real repeater still has to confirm the points in [What a real recording has to settle](#what-a-real-recording-has-to-settle).

## What it implements

The receive chain runs in this order. Each step names the part of the JARL standard it follows.

1. `dstar_audio()` shifts the listing's channel to 0 Hz, filters it to 4 kHz either side, and FM-demodulates it to 48 kHz audio. `scout.sdr.fm_audio()` output also works, with less sensitivity. See [Measured limits](#measured-limits).
2. `find_headers()` resamples the audio to 10 samples per bit at 4800 bit/s and averages over one bit.
3. It looks for the last 16 bits of the bit sync (`1010...`) followed by the 15-bit frame sync `111011001010000` (4.1.1). It uses normalized correlation, so the match ignores the signal level and the frequency offset. The best match sets the bit timing and the polarity.
4. A straight-line fit of those 31 samples against their bits gives the deviation and the frequency offset. The 660 samples after the frame sync become soft bits, clipped at the nominal level.
5. `decode()` removes the scrambler, x^7 + x^4 + 1 seeded with all ones (Ap1.1). The scrambler starts at the first bit after the frame sync (Ap1.2).
6. It undoes the interleaver, the 24-row, 28-column matrix in Ap2.2.
7. A soft-decision Viterbi decoder undoes the rate 1/2, constraint length 3 convolutional code, with G1 = 1 + D + D^2 and G2 = 1 + D^2 and two zero tail bits (Ap2.1 figure). The result is 41 bytes, least significant bit first (Ap1.4).
8. `Header.from_bytes()` splits the 41 bytes into fields in the order of 4.1.1. The fields are 3 flag bytes, the destination repeater (RPT2), the departure repeater (RPT1), the companion (UR), and the own callsign (MY), each 8 characters. A 4-character MY suffix and the 2-byte P_FCS follow.
9. `Header.crc_ok` checks P_FCS. P_FCS is CRC-CCITT, x^16 + x^12 + x^5 + 1, processed least significant bit first (0x8408), from 0xFFFF, inverted at the end, and stored low byte first.
10. `decode_header()` returns the first header whose P_FCS checks, or `None`.
11. `match_dstar()` returns the listing whose `dstar_repeater` is the header's RPT1 or RPT2, compared as base callsign and module letter. A header with a bad P_FCS matches nothing.

The transmit side exists for tests. `make_header()` builds a header with its P_FCS, `encode()` produces the 660 channel bits, and `modulate()` produces GMSK at any sample rate.

`python3 -m scout.dstar RECORDING --center HZ --freq HZ` lists the headers in an 8-bit IQ recording through both audio paths.

The header coding and `match_dstar()` use only the standard library. The demodulator needs numpy, as `scout/sdr.py` does.

## Sources

No code was copied from any project, and the source of the GPL decoders (MMDVMHost, DSD, DSDcc, OpenDV) was not opened. One web search summary quoted DSDcc's CRC parameters, which agree with RFC 1662.

- JARL, [Digitalization Technology Standard for Amateur Radio, English edition 6.0a](https://www.jarl.org/English/7_dstar/STD6_0_E.pdf). Section 4.1.1 gives the bit sync, frame sync, header fields, and P_FCS polynomial. Section 4.1.2 gives the voice frame layout. Appendix Ap1 gives the scrambler, the bit order, and the sign of the deviation. Appendix Ap2 gives the encoder figure and the interleave matrix.
- P. Loveall AE5PL, [D-STAR Uncovered](https://www.qsl.net/kb9mwr/projects/dv/dstar/DSTARUncovered.pdf). It explains how radios and gateways fill RPT1 and RPT2, and says that repeaters must not alter the header.
- [RFC 1662](https://www.rfc-editor.org/rfc/rfc1662), Appendix C. It describes the same reflected CRC-CCITT, with initial value 0xFFFF, the final inversion, the low byte sent first, and the good residue 0xF0B8.
- G. Cook, [CRC RevEng catalogue](https://reveng.sourceforge.io/crc-catalogue/16.htm), CRC-16/IBM-SDLC. Its check value, 0x906E, is a test vector in `tests/test_dstar.py`.
- The [dstar_gateway_core header module documentation](https://swiftraccoon.github.io/kenwood/dstar_gateway_core/header/index.html) states the same CRC parameters and byte order. Only its prose was read.

## Choices the spec leaves open

The standard is terse in places. Each choice below is a reading, and `tests/test_dstar.py` pins each one, so changing one fails a test.

- **Convolutional output order.** The Ap2.1 figure labels the G1 output "odd number" and the G2 output "even number". The code sends G1 first, counting outputs from 1.
- **Order of coding steps.** The spec doesn't order the coding steps. The code encodes, then interleaves, then scrambles. The scrambler range in the Ap1.2 figure is the bits on the air after the frame sync.
- **Interleave direction.** The Ap2.2 table puts coded bit k at row k mod 24, column k div 24. Rows carry times down the side and columns carry times across the top, so the code sends row 0 first, then row 1, and so on. Rows 0 to 11 have 28 bits and rows 12 to 23 have 27.
- **Scrambler.** The Ap1.1 figure feeds the XOR of stages 4 and 7 back into stage 1 and also XORs it with the data. The text says "all 1 (111111)" for a 7-stage register, so the code seeds 7 ones. The sequence starts `0000111011110010`.
- **CRC initial value, inversion, and byte order.** The spec gives the polynomial and 0x8408 only. The 0x8408 appears in a sentence placed under the convolutional code. The initial value 0xFFFF, the final inversion, and the low byte first come from RFC 1662 and the secondary description above. The bit order matches "LSB first" in Ap1.4.
- **GMSK shape.** The spec gives 4.8 kbit/s and GMSK but no BT product. The test signal uses BT 0.5 and ±1200 Hz, which is modulation index 0.5 by the definition of MSK. The decoder doesn't depend on either value.
- **Polarity.** Ap1.5 says a 1 is a positive deviation. The decoder accepts either polarity, because an SDR chain can invert it.
- **Preamble phase.** The bit sync is "1010" repeated, so the code takes its last bits before the frame sync to be `...1010`.

## Measured limits

`tools/dstar_limit.py` reproduces these numbers. It builds each transmission as 8-bit IQ at 2.4 MS/s, as `rtl_tcp` sends it. The listing sits 100 kHz off the tuned frequency, as `scout.listen` tunes it, with white noise across the capture. Eb/N0 is the signal's energy per bit over the noise density. Each row is 100 transmissions with a +500 Hz carrier offset and seed 1.

| Eb/N0 | Decoded via `dstar_audio` | Channel bit errors | Decoded via `fm_audio` at 16 kHz | Channel bit errors |
|------:|------:|------:|------:|------:|
| 6 dB | 21% | 7.8% | | |
| 7 dB | 67% | 5.5% | | |
| 8 dB | 89% | 3.1% | 0% | 15% |
| 9 dB | 96% | 1.8% | | |
| 10 dB | 100% | 0.9% | 16% | 6.7% |
| 11 dB | | | 64% | 3.9% |
| 12 dB | 100% | 0.2% | 88% | 1.9% |
| 13 dB | | | 96% | 0.8% |
| 14 dB | 100% | 0.01% | 100% | 0.3% |

"Channel bit errors" is the hard-decision error rate going into the Viterbi decoder, where a sync was found. Headers start to fail when it reaches about 3%. Through `dstar_audio`, 90% of headers decode at about 8 dB. Through `fm_audio`, 90% decode at about 12 dB. `fm_audio` keeps a channel 12.5 kHz either side for analog voice, so for a D-STAR signal about 5 kHz wide its discriminator works below the FM threshold.

For comparison, the sweep's `channel_levels()` read 9.0 dB at Eb/N0 6 dB, 10.8 dB at 8 dB, and 12.7 dB at 10 dB, from one 1-second capture each. Its 10 dB threshold trips at about 7 dB. At that level `dstar_audio` decodes 67% of headers, and 89% at 8 dB. Through `fm_audio`, carriers between about 7 and 12 dB are heard but mostly not confirmed.

The narrow filter costs tolerance of a carrier off its listed frequency. At Eb/N0 10 dB, `dstar_audio` decoded 100% at 1.5 kHz off, 96% at 2 kHz, and 74% at 2.5 kHz, from 50 transmissions each. `fm_audio` at 15 dB decoded 90% at 8 kHz off. The scout's SDR has a 0.5 ppm TCXO and settled at 0 to −1 ppm on the bench, which is under 0.5 kHz at 440 MHz.

There is no timing loop. The timing found at the frame sync holds for the header. A transmitter clock off by 500 ppm still decoded 94% at 10 dB, and 1000 ppm decoded 4%. Radio clocks are typically within tens of ppm.

An 8-second listen takes about 0.45 s in `dstar_audio` and 0.02 s in `find_headers()` on an M-series Mac. The Pi hasn't been timed. Noise alone gives about 40 false syncs in 8 seconds. Voice frames without a header give about 6. Each false sync is decoded and fails P_FCS.

## Using it in a confirmer

These notes are for integrating the decoder into `scout/listen.py`.

- `decode_header(audio, 16_000)` works on the `fm_audio` output that `scout.listen` hands its confirmers today. It is about 4 dB less sensitive than `decode_header(dstar_audio(cap.iq, rate, center, freq), DSTAR_AUDIO_RATE)`, which needs the capture's IQ.
- Run `match_dstar()` on every header from `find_headers()` whose `crc_ok` is true, not only the first. One listen can hold headers from two repeaters on the same frequency, and that is the case ISC-66's check names.
- `match_dstar()` accepts RPT1 or RPT2. A local user's header names the repeater module in RPT1, and Loveall says repeaters pass it on unchanged. Traffic the gateway sends to the repeater names the module in RPT2. A gateway callsign ("KX0ABC  G") alone confirms nothing.
- A header comes only at the start of a transmission. A listen that begins after someone keyed up hears voice frames and no header. Icom radios repeat the header in the slow data of the voice frames, but that copy has no error correction and isn't in the spec. This decoder doesn't read it.

## What a real recording has to settle

A real repeater's transmission settles every reading in [Choices the spec leaves open](#choices-the-spec-leaves-open) at once. One header with a good P_FCS proves the bit order, coding, interleaver, scrambler, and CRC together. A real recording also answers four questions that synthetic signals can't:

1. What an Icom repeater puts in RPT1 and RPT2 on its output, for local traffic and for gateway or reflector traffic.
2. Whether the real dongle chain keeps the polarity, and what deviation it shows.
3. How far real carriers sit from their listed frequencies.
4. How often an 8-second listen catches the start of a transmission.

To record one, stop Repeater Scout's services, then record 10 seconds that start before a transmission. Tune 100 kHz above the repeater's output, as `scout.listen` does.

```sh
sudo systemctl stop repeater-scout rtl-tcp
rtl_sdr -f 145.290M -s 2.4M -g 20 -n 24000000 dstar.cu8   # for a repeater on 145.190 MHz
sudo systemctl start rtl-tcp repeater-scout
python3 -m scout.dstar dstar.cu8 --center 145290000 --freq 145190000
```

Key up on the repeater, or wait for traffic, while `rtl_sdr` runs. The tool prints each header with a good P_FCS, for each audio path. If it reports syncs but no good P_FCS while a transmission was on the air, one of the readings above is probably wrong. Keep the recording, and try each alternative reading against it. Don't commit the recording, because it holds real callsigns.

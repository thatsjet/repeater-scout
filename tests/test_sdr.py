"""Tests for scout/sdr.py (ISC-20, ISC-56) on synthetic IQ. They need numpy
and skip without it."""

from __future__ import annotations

import asyncio
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import sdr  # noqa: E402
from scout.sdr import (CMD_FREQ, Discovery, RtlTcpClient, Window, channel_levels, clipped_fraction,  # noqa: E402
                       fm_audio, plan_windows)

np = sdr.np
FS = sdr.SAMPLE_RATE


def u8_iq(center_hz, carriers, seconds, noise=0.02, amplitude=0.3, clip=False, seed=1, fm=None, hump=None):
    """Synthetic rtl_tcp bytes: carriers (absolute Hz) plus noise around center_hz.
    hump is (absolute Hz, width Hz, dB): a patch of stronger noise, such as a
    switching power supply makes."""
    rng = np.random.default_rng(seed)
    n = int(FS * seconds)
    t = np.arange(n) / FS
    x = (rng.normal(0, noise, n) + 1j * rng.normal(0, noise, n)).astype(np.complex64)
    for f in carriers:
        phase = 2 * np.pi * (f - center_hz) * t
        if fm is not None:  # (audio Hz, deviation Hz)
            phase += fm[1] / fm[0] * np.sin(2 * np.pi * fm[0] * t)
        x += amplitude * np.exp(1j * phase)
    if hump is not None:
        at, width, db = hump
        offset = np.fft.fftfreq(n, 1 / FS) - (at - center_hz)
        shape = np.sqrt(10 ** (db / 10) * np.exp(-0.5 * (offset / (width / 2.355)) ** 2))   # width at half power
        more = rng.normal(0, noise, n) + 1j * rng.normal(0, noise, n)
        x += np.fft.ifft(np.fft.fft(more) * shape).astype(np.complex64)
    if clip:
        x *= 50
    out = np.empty(2 * n, dtype=np.uint8)
    out[0::2] = np.clip(np.round(127.5 + 127.5 * x.real), 0, 255)
    out[1::2] = np.clip(np.round(127.5 + 127.5 * x.imag), 0, 255)
    return out.tobytes()


class PlanTest(unittest.TestCase):
    def test_two_metres_in_one_window(self):  # ISC-20
        w = plan_windows([145_130_000, 147_390_000, 146_940_000])
        self.assertEqual(len(w), 1)
        self.assertLessEqual(147_400_000 - w[0].center_hz, sdr.USABLE_HZ / 2)
        self.assertLessEqual(w[0].center_hz - 145_100_000, sdr.USABLE_HZ / 2)

    def test_seventy_cm_groups(self):
        w = plan_windows([442_000_000, 443_000_000, 444_200_000, 447_500_000])
        self.assertEqual([x.freqs_hz for x in w[1:]],
                         [(442_000_000, 443_000_000, 444_200_000), (447_500_000,)])

    def test_no_listing_on_the_dc_spike(self):
        w = plan_windows([146_250_000])
        self.assertGreater(abs(w[0].center_hz - 146_250_000), sdr.DC_GUARD_HZ)
        self.assertEqual(w[0].freqs_hz, (146_250_000,))

    def test_clipped_fraction(self):
        self.assertEqual(clipped_fraction(b"\x00\xff\x80\x80"), 0.5)
        self.assertEqual(clipped_fraction(b""), 0.0)


@unittest.skipIf(np is None, "needs numpy")
class SpectrumTest(unittest.TestCase):
    def test_a_carrier_stands_out_from_the_floor(self):
        center = 146_200_000
        iq = sdr.iq_from_u8(u8_iq(center, [146_940_000], 0.25))
        got = {r.freq_hz: r for r in channel_levels(iq, FS, center, [146_940_000, 145_490_000])}
        self.assertGreater(got[146_940_000].snr_db, 20)
        self.assertLess(got[145_490_000].snr_db, 6)

    # What scout heard on its bench on 2026-12-19: noise about 200 kHz wide and
    # 15 dB up, near 442.1 MHz, that it logged as four repeaters (ISC-82).
    HUMP = (442_110_000, 200_000, 15)

    def levels(self, carriers, freqs, center=442_887_500, **kw):
        iq = sdr.iq_from_u8(u8_iq(center, carriers, 0.5, noise=0.01, **kw))
        return {r.freq_hz: r.snr_db for r in channel_levels(iq, FS, center, freqs)}

    def test_a_wide_patch_of_noise_is_not_a_signal(self):  # ISC-82
        channels = range(441_800_000, 442_450_000, 12_500)
        got = self.levels([], channels, hump=self.HUMP)
        self.assertLess(max(got.values()), 8, got)

    def test_a_repeater_is_heard_inside_wide_noise(self):  # ISC-82
        for f in (442_025_000, 442_100_000, 442_175_000):
            got = self.levels([f], [f], hump=self.HUMP, fm=(700, 4000))
            self.assertGreater(got[f], 12, f)

    def test_busy_neighbours_dont_hide_a_repeater(self):  # ISC-82
        f = 146_940_000
        near = [f - 40_000, f - 20_000, f, f + 20_000, f + 40_000]
        got = self.levels(near, near, center=146_250_000, amplitude=0.1, fm=(700, 4000))
        self.assertGreater(got[f], 20, got)               # two busy channels on each side
        self.assertGreater(min(got.values()), 12, got)    # all four on one side

    def test_a_channel_at_the_window_edge_is_measured(self):
        f = 146_250_000 + sdr.USABLE_HZ // 2 - 5_000
        self.assertGreater(self.levels([f], [f], center=146_250_000)[f], 20)

    def test_fm_audio_recovers_the_modulating_tone(self):
        center, f = 146_200_000, 146_940_000
        iq = sdr.iq_from_u8(u8_iq(center, [f], 0.5, fm=(1000, 3000)))
        pcm = np.frombuffer(fm_audio(iq, FS, center, f), dtype="<i2").astype(np.float32)
        spectrum = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))
        peak_hz = np.argmax(spectrum[10:]) + 10
        self.assertAlmostEqual(peak_hz * 16000 / len(pcm), 1000, delta=15)


class FakeRtlTcp:
    """Streams synthetic IQ for whatever centre frequency it was last told."""

    def __init__(self, carriers, clip=False):
        self.carriers, self.clip, self.center, self.commands = carriers, clip, 100_000_000, []

    async def handle(self, reader, writer):
        writer.write(b"RTL0" + struct.pack(">II", 5, 29))
        stop = asyncio.Event()

        async def commands():
            try:
                while True:
                    cmd = await reader.readexactly(5)
                    op, value = struct.unpack(">BI", cmd)
                    self.commands.append((op, value))
                    if op == CMD_FREQ:
                        self.center = value
            except (asyncio.IncompleteReadError, ConnectionError):
                stop.set()

        task = asyncio.create_task(commands())
        try:
            while not stop.is_set():
                in_band = [f for f in self.carriers if abs(f - self.center) < 1_100_000]  # the tuner filters the rest
                writer.write(u8_iq(self.center, in_band, 0.05, clip=self.clip))
                await writer.drain()
                await asyncio.sleep(0.05)       # real time, as rtl_tcp streams
        except ConnectionError:
            pass
        finally:
            task.cancel()
            writer.close()


@unittest.skipIf(np is None, "needs numpy")
class RtlTcpTest(unittest.TestCase):
    def serve(self, fake, body):
        async def go():
            server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            client = RtlTcpClient(port=port)
            try:
                return await body(client)
            finally:
                await client.close()
                server.close()
        return asyncio.run(go())

    def test_capture_tunes_and_finds_the_carrier(self):
        fake = FakeRtlTcp([146_940_000])

        async def body(client):
            return await client.capture(Window(146_250_000, (146_940_000, 145_490_000)), 0.2)
        cap = self.serve(fake, body)
        self.assertFalse(cap.blinded)
        snr = {r.freq_hz: r.snr_db for r in cap.readings}
        self.assertGreater(snr[146_940_000], 20)
        self.assertIn((CMD_FREQ, 146_250_000), fake.commands)

    def test_clipping_means_blinded_and_no_readings(self):  # ISC-56
        fake = FakeRtlTcp([146_940_000], clip=True)

        async def body(client):
            return await client.capture(Window(146_250_000, (146_940_000,)), 0.1)
        cap = self.serve(fake, body)
        self.assertTrue(cap.blinded)
        self.assertEqual(cap.readings, [])

    def test_a_sweep_reports_what_was_heard_across_windows(self):
        fake = FakeRtlTcp([146_940_000, 444_500_000])

        async def body(client):
            return await Discovery(client, dwell_s=0.1).sweep([146_940_000, 145_490_000, 444_500_000, 442_100_000])
        heard, blinded, listened = self.serve(fake, body)
        self.assertFalse(blinded)
        self.assertEqual(set(heard), {146_940_000, 444_500_000})
        self.assertEqual(listened, dict.fromkeys([146_940_000, 145_490_000, 444_500_000, 442_100_000], 0.1))


class QueueingRtlTcp:
    """Behaves like the real rtl_tcp: the dongle keeps producing samples in
    real time into a queue (rtl_tcp keeps up to 500 buffers) whether or not
    the client reads, and a retune never flushes it."""

    def __init__(self, carrier):
        import collections
        self.carrier, self.center, self.q = carrier, 100_000_000, collections.deque(maxlen=500)

    async def handle(self, reader, writer):
        writer.write(b"RTL0" + struct.pack(">II", 5, 29))

        async def commands():
            while True:
                op, value = struct.unpack(">BI", await reader.readexactly(5))
                if op == CMD_FREQ:
                    self.center = value

        async def dongle():
            while True:
                carriers = [self.carrier] if abs(self.carrier - self.center) < 1_100_000 else []
                self.q.append(u8_iq(self.center, carriers, 0.05))
                await asyncio.sleep(0.05)

        tasks = [asyncio.create_task(commands()), asyncio.create_task(dongle())]
        try:
            while True:
                if self.q:
                    writer.write(self.q.popleft())
                    await writer.drain()
                else:
                    await asyncio.sleep(0.005)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            for task in tasks:
                task.cancel()


@unittest.skipIf(np is None, "needs numpy")
class NoGhostTest(unittest.TestCase):  # review finding 5
    def test_samples_from_before_a_retune_never_reach_the_next_window(self):
        import time as _time
        carrier = 146_940_000
        a = Window(146_250_000, (carrier,))
        ghost = 441_000_000 + (carrier - a.center_hz)    # where the 2 m carrier would land if read as window b
        b = Window(441_000_000, (ghost, 442_000_000))

        async def go(gap_s, block_s):
            fake = QueueingRtlTcp(carrier)
            server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
            client = RtlTcpClient(port=server.sockets[0].getsockname()[1])
            try:
                first = await client.capture(a, 0.5)
                await asyncio.sleep(gap_s)
                _time.sleep(block_s)                        # the event loop blocked, as by heavy work
                second = await client.capture(b, 0.5)
                return first, second
            finally:
                await client.close()
                server.close()

        for gap_s, block_s in ((0.25, 0.0), (1.5, 0.0), (0.1, 0.08)):
            first, second = asyncio.run(go(gap_s, block_s))
            self.assertGreater({r.freq_hz: r.snr_db for r in first.readings}[carrier], 20)
            self.assertLess({r.freq_hz: r.snr_db for r in second.readings}[ghost], 6, (gap_s, block_s))


if __name__ == "__main__":
    unittest.main()

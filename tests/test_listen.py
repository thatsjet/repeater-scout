"""Tests for scout/listen.py through the fake rtl_tcp server. Need numpy."""

from __future__ import annotations

import asyncio
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import sdr  # noqa: E402
from scout.listen import AUDIO_RATE, Listener  # noqa: E402
from scout.sdr import ChannelReading, RtlTcpClient  # noqa: E402

np = sdr.np


@dataclass(frozen=True)
class L:
    id: int
    output_hz: int


@unittest.skipIf(np is None, "needs numpy")
class ListenerTest(unittest.TestCase):
    def run_listener(self, heard, candidates, confirmed, clock_values):
        from tests.test_sdr import FakeRtlTcp
        fake = FakeRtlTcp([146_940_000])
        calls = []

        async def confirmer(audio, rate, cands):
            calls.append((len(audio), rate, [c.id for c in cands]))
            return [(cands[0].id, "ctcss", "100.0")]

        clock = iter(clock_values)

        async def go():
            server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
            client = RtlTcpClient(port=server.sockets[0].getsockname()[1])
            listener = Listener(client, confirmer, listen_s=0.2, clock=lambda: next(clock))
            try:
                results = [await listener.after_sweep(heard, candidates, confirmed) for _ in clock_values]
            finally:
                await client.close()
                server.close()
            return results

        return asyncio.run(go()), calls, fake

    def test_listens_once_and_hands_over_audio(self):
        heard = {146_940_000: ChannelReading(146_940_000, -20.0, 30.0)}
        results, calls, fake = self.run_listener(heard, {146_940_000: [L(7, 146_940_000)]}, set(), [0.0, 30.0])
        self.assertEqual(results, [[(7, "ctcss", "100.0")], []])          # the second sweep is within 2 minutes
        self.assertEqual(len(calls), 1)
        n_bytes, rate, ids = calls[0]
        self.assertEqual((rate, ids), (AUDIO_RATE, [7]))
        self.assertAlmostEqual(n_bytes / 2 / AUDIO_RATE, 0.2, delta=0.02)
        self.assertIn((sdr.CMD_FREQ, 146_940_000 + 100_000), fake.commands)

    def test_skips_listings_already_confirmed(self):
        heard = {146_940_000: ChannelReading(146_940_000, -20.0, 30.0)}
        results, calls, _ = self.run_listener(heard, {146_940_000: [L(7, 146_940_000)]}, {7}, [0.0])
        self.assertEqual((results, calls), ([[]], []))


if __name__ == "__main__":
    unittest.main()

"""Tests for scout/radio/bluetooth.py: the held link and the CI-V go-between,
with a socket pair where the radio's Bluetooth link would be."""

from __future__ import annotations

import asyncio
import errno
import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.radio import models  # noqa: E402
from scout.radio.bluetooth import (CIV_ALLOWED, CIV_ALLOWED_ALONE, NG, BluetoothLink, Frame, civ_allowed,  # noqa: E402
                                   decode)
from tests.civ_sim import Band, CivSimulator, freq_bytes  # noqa: E402
from scout.listings import Ctcss  # noqa: E402
from scout.radio.driver import TuneRequest  # noqa: E402
from scout.radio.hamlib import HamlibDriver  # noqa: E402
from tests.serial_port import SerialPort  # noqa: E402
from tests.test_hamlib import real_hamlib, until  # noqa: E402
from scout.config import Config  # noqa: E402

RADIO, ME = 0xB4, 0xE0
TX_FRAMES = [bytes.fromhex(h) for h in ("1c0001", "1c000101", "1800", "1801", "164601", "14160255", "2200414243", "1f004b",
                                        "1700", "1a0500", "165900", "165901", "150101", "2501", "2601")]
BAND_SELECTS = [bytes.fromhex(h) for h in ("07", "0700", "0701", "07d0", "07d1", "07b0", "07a0", "07c0", "07c1", "07c2")]


def frame(payload: bytes) -> bytes:
    return Frame(RADIO, ME, payload).encode()


class FakeRadio:
    """The far end of the link. Counts the connections it was asked for and
    when, and keeps every byte that reached it."""

    def __init__(self, refusals: int = 0):
        self.refusals = refusals
        self.asked: list[float] = []
        self.opened = 0
        self.got = bytearray()
        self.sock: socket.socket | None = None

    async def connect(self) -> socket.socket:
        self.asked.append(asyncio.get_running_loop().time())
        if len(self.asked) <= self.refusals:
            raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        ours, self.sock = socket.socketpair()
        for s in (ours, self.sock):
            s.setblocking(False)
        self.opened += 1
        return ours

    async def read(self, count: int) -> bytes:
        """Waits until `count` bytes in all have arrived."""
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(2):
            while len(self.got) < count:
                self.got += await loop.sock_recv(self.sock, 1024)
        return bytes(self.got)

    def drop(self) -> None:
        self.sock.close()


def linked(scenario, refusals: int = 0, civ_radio: bool = True, **settings):
    """Runs scenario(link, radio, dial), where dial() connects as rigctld would."""
    async def go():
        radio = FakeRadio(refusals)
        link = BluetoothLink(radio.connect, civ_radio, **({"retry_s": (0.05, 0.1, 0.2)} | settings))

        writers: list[asyncio.StreamWriter] = []

        async def dial():
            host, port = (await link.address_for_hamlib()).split(":")
            reader, writer = await asyncio.open_connection(host, int(port))
            writers.append(writer)
            return reader, writer
        try:
            return await scenario(link, radio, dial)
        finally:
            for writer in writers:
                writer.close()
            await link.close()
            if radio.sock is not None:
                radio.sock.close()
    return asyncio.run(go())


class AllowListTest(unittest.TestCase):
    def test_nothing_that_transmits_or_moves_a_band_is_allowed(self):
        for payload in TX_FRAMES:
            self.assertEqual(civ_allowed(payload), payload in (b"\x25\x01", b"\x26\x01"), payload.hex())
        for data in range(256):
            self.assertFalse(civ_allowed(b"\x07" + bytes((data,))), data)
        self.assertFalse(civ_allowed(b"\x07"))
        self.assertFalse(civ_allowed(b"\x25\x01" + freq_bytes(146_520_000)))
        self.assertFalse(civ_allowed(b""))

    def test_reads_that_would_key_or_switch_with_data_are_allowed_only_bare(self):
        for payload in (b"\x1c\x00", b"\x15\x01", b"\x16\x59"):
            self.assertTrue(civ_allowed(payload))
            for data in range(256):
                self.assertFalse(civ_allowed(payload + bytes((data,))))

    def test_everything_a_tune_needs_is(self):
        for text in ("03", "050000324701", "060501", "0f12", "0d006000", "1b00001000", "164201"):
            self.assertTrue(civ_allowed(bytes.fromhex(text)), text)
        self.assertFalse({b"\x1c", b"\x18", b"\x17", b"\x22"} & {c[:1] for c in CIV_ALLOWED})
        self.assertEqual({c for c in CIV_ALLOWED_ALONE if c[:1] == b"\x1c"}, {b"\x1c\x00"})


class FrameTest(unittest.TestCase):
    def test_a_frame_is_read_past_extra_preambles_and_noise(self):
        self.assertEqual(decode(b"\xfe" * 7 + bytes.fromhex("fefe8ce01801fd")), Frame(0x8C, 0xE0, b"\x18\x01"))
        self.assertEqual(decode(b"\xfc\xfc\x00" + bytes.fromhex("fefee08c0f12fd")), Frame(0xE0, 0x8C, b"\x0f\x12"))

    def test_a_fragment_is_no_frame(self):
        for chunk in (b"\xfd", b"\x12\x34\xfd", bytes.fromhex("fefe8ce0fd"), bytes.fromhex("fefe8ce003")):
            self.assertIsNone(decode(chunk), chunk.hex())


class GoBetweenTest(unittest.TestCase):
    def test_allowed_frames_pass_both_ways(self):
        async def scenario(link, radio, dial):
            reader, writer = await dial()
            ask = frame(b"\x03")
            writer.write(ask[:4])                      # in two pieces, as a serial port may send them
            await writer.drain()
            await asyncio.sleep(0.02)
            writer.write(ask[4:])
            got = await radio.read(len(ask))
            said = Frame(ME, RADIO, b"\x03" + freq_bytes(146_520_000)).encode()
            radio.sock.send(said)
            return got == ask, await asyncio.wait_for(reader.readexactly(len(said)), 2) == said

        self.assertEqual(linked(scenario), (True, True))

    def test_transmit_frames_and_band_selects_are_answered_ng_and_never_forwarded(self):
        blocked = [p for p in TX_FRAMES + BAND_SELECTS if not civ_allowed(p)]
        ng = Frame(ME, RADIO, NG).encode()

        async def scenario(link, radio, dial):
            reader, writer = await dial()
            for payload in blocked:
                writer.write(frame(payload))
                self.assertEqual(await asyncio.wait_for(reader.readexactly(len(ng)), 2), ng, payload.hex())
            # Hidden behind noise, and in one write with a frame that may pass
            writer.write(b"\x00\xfe" + frame(b"\x1c\x00\x01") + frame(b"\x04"))
            self.assertEqual(await asyncio.wait_for(reader.readexactly(len(ng)), 2), ng)
            return await radio.read(len(frame(b"\x04")))

        with self.assertLogs("scout.radio.bluetooth", "INFO") as logs:
            self.assertEqual(linked(scenario), frame(b"\x04"))
        self.assertEqual(sum("1c 00 01" in line and "1c 00 01 01" not in line for line in logs.output), 1)

    def test_a_radio_that_doesnt_speak_civ_gets_its_bytes_as_they_are(self):
        async def scenario(link, radio, dial):
            _, writer = await dial()
            writer.write(b"FO 0\r")
            return await radio.read(5)

        self.assertEqual(linked(scenario, civ_radio=False), b"FO 0\r")


class HeldLinkTest(unittest.TestCase):
    def test_one_link_serves_every_rigctld(self):
        async def scenario(link, radio, dial):
            sent = 0
            for _ in range(5):
                _, writer = await dial()
                writer.write(frame(b"\x03"))
                sent += len(frame(b"\x03"))
                await radio.read(sent)
                writer.close()
            return radio.opened, link.up

        self.assertEqual(linked(scenario), (1, True))

    def test_a_new_rigctld_takes_over_from_a_hung_one(self):
        async def scenario(link, radio, dial):
            old, _ = await dial()
            new, writer = await dial()
            writer.write(frame(b"\x03"))
            await radio.read(1)
            radio.sock.send(b"answer")
            return await asyncio.wait_for(old.read(), 2), await asyncio.wait_for(new.readexactly(6), 2)

        self.assertEqual(linked(scenario), (b"", b"answer"))

    def test_each_failed_try_waits_longer(self):
        async def scenario(link, radio, dial):
            await dial()
            return [b - a for a, b in zip(radio.asked, radio.asked[1:])]

        waits = linked(scenario, refusals=4)
        for waited, least in zip(waits, (0.05, 0.1, 0.2, 0.2), strict=True):
            self.assertGreaterEqual(waited, least * 0.95)

    def test_a_link_that_keeps_dropping_isnt_reopened_in_a_hurry(self):
        """Quick connects and disconnects are what jammed the radio."""
        async def scenario(link, radio, dial):
            for _ in range(4):
                await dial()
                radio.drop()
                while link.up:
                    await asyncio.sleep(0.005)
            await dial()
            return [b - a for a, b in zip(radio.asked, radio.asked[1:])]

        self.assertGreaterEqual(linked(scenario)[-1], 0.19)
        self.assertLess(linked(scenario, steady_s=0.0)[-1], 0.19)

    def test_a_dropped_link_shows_at_once_and_comes_back(self):
        async def scenario(link, radio, dial):
            reader, _ = await dial()
            radio.drop()
            ended = await asyncio.wait_for(reader.read(), 2)
            down = link.up
            await dial()
            return ended, down, link.up, radio.opened

        self.assertEqual(linked(scenario), (b"", False, True, 2))


@unittest.skipUnless(real_hamlib(), "needs Hamlib 4.7 or later")
class RealHamlibOverTheLinkTest(unittest.TestCase):
    """The whole path but the air: driver, real rigctld, go-between, and a simulated Icom."""

    def test_a_tune_a_lost_link_and_the_tune_after_it(self):
        request = TuneRequest(147_320_000, 147_920_000, "FM", Ctcss(100.0))

        async def go():
            async with CivSimulator(address=RADIO, echo=False, selected="Sub",
                                    bands={"Main": Band(146_520_000), "Sub": Band(446_000_000, mode="DV")}) as sim:
                ends: list[socket.socket] = []

                async def connect():
                    ours, theirs = socket.socketpair()
                    ours.setblocking(False)
                    theirs.setblocking(False)
                    ends.append(theirs)
                    sim.serve_on(SerialPort(theirs.detach()))
                    return ours

                hamlib_bin = Config().paths.hamlib_bin
                link = BluetoothLink(connect, civ_radio=True, retry_s=(0.1,))
                driver = HamlibDriver(models.look_up(hamlib_bin, "ID-52A/E PLUS"),
                                      models.program(hamlib_bin, "rigctld"), link, retry_s=(0.1,))
                try:
                    await until(driver)
                    await driver.tune(request)
                    sim.unplug()
                    down = await until(driver, up=False)
                    sim.bands["Sub"].tone = 0
                    await until(driver)
                    await driver.tune(request)
                    return sim, down, len(ends)
                finally:
                    await driver.close()

        sim, down, opened = asyncio.run(go())
        self.assertEqual((down.link_up, opened), (False, 2))
        self.assertEqual((sim.selected, sim.bands["Main"]), ("Sub", Band(146_520_000)))
        b = sim.bands["Sub"]
        self.assertEqual((b.hz, b.mode, b.duplex, b.tone, b.ctcss_hz), (147_320_000, "FM", "DUP+", 1, 100.0))
        self.assertFalse([r for r in sim.log if not civ_allowed(r.payload)])


if __name__ == "__main__":
    unittest.main()

"""A simulated Icom radio that speaks CI-V over a pseudo-terminal or a socket,
so tests drive a real rigctld through a real serial port.

It follows an Icom mobile's manual: a Main band and a Sub band, one of them
selected in Dualwatch, every command acting on that one, NG for any command
it doesn't know, the echo of every frame on the one-wire bus, and the USA
version's Auto Repeater function, which sets duplex when the frequency
changes (on for duplex by default). Where the manual is silent it guesses: it refuses writes
while transmitting, and reports an RF power meter reading above 0 only while
transmitting. It also answers the older tone switches (16 42, 16 43, 16 4B)
and the ID read that Hamlib uses, so a real rigctld can drive it as any Icom
at that radio's address.

It logs every frame it receives with the band that was selected when the
frame arrived, so a test can prove what reached which band.
"""

from __future__ import annotations

import asyncio
import os
import tty
from dataclasses import dataclass, field

from scout.radio.bluetooth import END, NG, Frame, decode
from scout.radio.driver import RadioError
from tests.serial_port import SerialPort

MODES = {b"\x05\x01": "FM", b"\x05\x02": "FM-N", b"\x17\x01": "DV"}
MODE_BYTES = {name: code for code, name in MODES.items()}
DUPLEX = {0x10: "simplex", 0x11: "DUP-", 0x12: "DUP+"}
DUPLEX_CODES = {name: code for code, name in DUPLEX.items()}
RX_HZ = ((118_000_000, 174_000_000), (375_000_000, 550_000_000))
AUTO_REPEATER = ((145_200_000, 145_495_000, "DUP-"), (146_610_000, 146_995_000, "DUP-"),
                 (147_000_000, 147_395_000, "DUP+"), (442_000_000, 444_995_000, "DUP+"),
                 (447_000_000, 449_995_000, "DUP-"))
TONE_SWITCHES = {0x42: 1, 0x43: 2, 0x4B: 3}     # 16 42, 16 43 and 16 4B: one on-off switch per tone setting

READ, WRITE, SELECT, REFUSED = "read", "write", "select", "refused"
OK = b"\xfb"


def bcd(value: int, digits: int) -> bytes:
    """value as big-endian BCD, two decimal digits a byte: bcd(1365, 6) is 00 13 65."""
    return bytes.fromhex(f"{value:0{digits}d}")


def from_bcd(data: bytes) -> int:
    if not data.hex().isdigit():
        raise ValueError(f"{data.hex(' ')} isn't BCD")
    return int(data.hex())


def freq_bytes(hz: int) -> bytes:
    """A frequency as commands 00, 03 and 05 carry it: 10 digits, least significant byte first."""
    return bcd(hz, 10)[::-1]


def freq_from(data: bytes) -> int:
    return from_bcd(data[::-1])


def offset_bytes(hz: int) -> bytes:
    """A duplex offset as commands 0C and 0D carry it: 100 Hz steps in 6 digits, least significant byte first."""
    return bcd(hz // 100, 6)[::-1]


def offset_from(data: bytes) -> int:
    return from_bcd(data[::-1]) * 100


def tone_bytes(hz: float) -> bytes:
    """A CTCSS tone as command 1B 00 carries it: tenths of a hertz in 6 digits, most significant first."""
    return bcd(round(hz * 10), 6)


@dataclass
class Band:
    hz: int
    mode: str = "FM"
    duplex: str = "simplex"
    offset_hz: int = 600_000
    tone: int = 0                 # the 16 5D tone setting: 0 off, 1 TONE, 2 TSQL, 3 DTCS, 6 DTCS(T)...
    ctcss_hz: float = 88.5
    dtcs: str = "023"
    dtcs_polarity: int = 0        # the first byte of 1B 02: transmit and receive polarity
    dv_squelch: int = 0           # 16 5B: 0 off, 1 DSQL, 2 CSQL
    ur: str = "CQCQCQ  "
    rpt1: str = " " * 8
    rpt2: str = " " * 8
    vfo: bool = True
    squelch_open: bool = False


@dataclass(frozen=True)
class Received:
    payload: bytes   # command, subcommand and data
    selected: str    # the band selected when the frame arrived: "Main" or "Sub"
    kind: str        # READ, WRITE (changes a setting), SELECT (selects a band) or REFUSED


@dataclass
class CivSimulator:
    address: int = 0x8C
    echo: bool = True             # a CT-17 or USB cable echoes; Bluetooth doesn't by default
    selected: str = "Main"
    dualwatch: bool = True
    transmitting: bool = False
    answering: bool = True        # False: the radio is off or its end of the cable is out
    firmware_e3: bool = True      # False: before Release E3, which added 07 alone and 16 5D
    silent_from: bytes | None = None    # stop answering when a command starting with these bytes arrives
    missing: frozenset[bytes] = frozenset()   # answer NG to any command starting with these bytes
    bands: dict[str, Band] = field(default_factory=lambda: {"Main": Band(146_520_000), "Sub": Band(446_000_000)})
    log: list[Received] = field(default_factory=list)
    path: str = ""
    _task: asyncio.Task | None = None

    async def __aenter__(self) -> CivSimulator:
        master, self._slave = os.openpty()
        tty.setraw(self._slave)
        os.set_blocking(master, False)
        self.path = os.ttyname(self._slave)
        self.serve_on(SerialPort(master))
        return self

    def serve_on(self, port: SerialPort) -> None:
        """Answers on this port, in place of the one before it."""
        if self._task is not None:
            self.unplug()
        self._port = port
        self._task = asyncio.create_task(self._serve())

    async def __aexit__(self, *exc: object) -> None:
        self.unplug()
        await asyncio.gather(self._task, return_exceptions=True)
        os.close(self._slave)

    def unplug(self) -> None:
        """Pulls the cable at the Pi's end: the serial device stops working."""
        self._task.cancel()
        self._port.close()

    async def _serve(self) -> None:
        while True:
            try:
                chunk = await self._port.read_until(END, None)
                if self.echo:
                    await self._port.write(chunk)
            except OSError:
                return
            frame = decode(chunk)
            if frame is None or frame.to != self.address:
                continue
            if self.silent_from is not None and frame.payload.startswith(self.silent_from):
                self.answering = False
            if not self.answering:
                continue
            selected = self.selected
            try:
                kind, reply = self._handle(frame.payload)
            except (RadioError, ValueError):
                kind, reply = REFUSED, NG
            self.log.append(Received(frame.payload, selected, kind))
            await self._port.write(Frame(frame.sender, self.address, reply).encode())

    def _handle(self, p: bytes) -> tuple[str, bytes]:
        if any(p.startswith(m) for m in self.missing):
            return REFUSED, NG
        if not self.firmware_e3 and (p == b"\x07" or p.startswith(b"\x16\x5d")):
            return REFUSED, NG
        band = self.bands[self.selected]
        reply = self._read(band, p)
        if reply is not None:
            return READ, p + reply
        if self.transmitting and p != b"\x1c\x00\x00":
            return REFUSED, NG
        match p[:1], p[1:]:
            case b"\x05", data if len(data) == 5 and any(lo <= freq_from(data) <= hi for lo, hi in RX_HZ):
                band.hz = freq_from(data)
                self._auto_repeater(band)
            case b"\x06", data if data in MODES:
                band.mode = MODES[data]
            case b"\x07", b"":
                band.vfo = True
            case b"\x07", b"\xd0" | b"\xd1" as data:
                self.selected = "Main" if data == b"\xd0" else "Sub"
                return SELECT, OK
            case b"\x0d", data if len(data) == 3:
                band.offset_hz = offset_from(data)
            case b"\x0f", data if len(data) == 1 and data[0] in DUPLEX:
                band.duplex = DUPLEX[data[0]]
            case b"\x16", data if len(data) == 2 and data[0] == 0x59 and data[1] < 2:
                self.dualwatch = bool(data[1])
            case b"\x16", data if len(data) == 2 and data[0] == 0x5B and data[1] < 3:
                band.dv_squelch = data[1]
            case b"\x16", data if len(data) == 2 and data[0] == 0x5D and data[1] < 10:
                band.tone = data[1]
            case b"\x16", data if len(data) == 2 and data[0] in TONE_SWITCHES and data[1] < 2:
                setting = TONE_SWITCHES[data[0]]
                if data[1] or band.tone == setting:
                    band.tone = setting if data[1] else 0
            case b"\x1b", data if len(data) == 4 and data[0] == 0x00:
                band.ctcss_hz = from_bcd(data[1:]) / 10
            case b"\x1b", data if len(data) == 4 and data[0] == 0x02:
                text = data[1:].hex()
                band.dtcs_polarity, band.dtcs = int(text[:2], 16), text[3:]
            case b"\x1c", b"\x00\x00" | b"\x00\x01" as data:
                self.transmitting = data == b"\x00\x01"
            case b"\x1f", data if len(data) == 25 and data[0] == 0x01:
                calls = data[1:].decode("ascii")
                band.ur, band.rpt1, band.rpt2 = calls[:8], calls[8:16], calls[16:]
            case _:
                return REFUSED, NG
        return WRITE, OK

    def _read(self, band: Band, p: bytes) -> bytes | None:
        """The value a read command returns, or None if p isn't a read."""
        match p:
            case b"\x03":
                return freq_bytes(band.hz)
            case b"\x04":
                return MODE_BYTES[band.mode]
            case b"\x0c":
                return offset_bytes(band.offset_hz)
            case b"\x0f":
                return bytes((DUPLEX_CODES[band.duplex],))
            case b"\x15\x01":
                return b"\x01" if band.squelch_open else b"\x00"
            case b"\x15\x11":
                return bcd(255 if self.transmitting else 0, 4)
            case b"\x16\x59":
                return bytes((self.dualwatch,))
            case b"\x16\x5b":
                return bytes((band.dv_squelch,))
            case b"\x16\x5d":
                return bytes((band.tone,))
            case b"\x16\x42" | b"\x16\x43" | b"\x16\x4b":
                return bytes((band.tone == TONE_SWITCHES[p[1]],))
            case b"\x19\x00":
                return bytes((self.address,))
            case b"\x1b\x00":
                return tone_bytes(band.ctcss_hz)
            case b"\x1b\x02":
                return bytes.fromhex(f"{band.dtcs_polarity:02x}0{band.dtcs}")
            case b"\x1c\x00":
                return bytes((self.transmitting,))
            case b"\x1f\x01":
                return (band.ur + band.rpt1 + band.rpt2).encode("ascii")
        return None

    @staticmethod
    def _auto_repeater(band: Band) -> None:
        duplex = next((d for lo, hi, d in AUTO_REPEATER if lo <= band.hz <= hi), "simplex")
        band.duplex = duplex
        if duplex != "simplex":
            band.offset_hz = 600_000 if band.hz < 300_000_000 else 5_000_000

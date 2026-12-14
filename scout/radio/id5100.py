"""The Icom ID-5100A's driver, over CI-V through the radio's [SP2] jack.
docs/civ.md lists every command it sends, the manual page for each, and what
waits for the bench.

The ID-5100A has an A band (left) and a B band (right). In Dualwatch one of
them is MAIN, the band you transmit on, and the other is SUB. Every CI-V read
and write acts on MAIN. The only way to reach SUB is command 07 D0 or 07 D1,
which makes A or B the MAIN band. So to tune SUB, the driver makes SUB the
MAIN band for the length of the tune. Then it gives MAIN back to your band and
checks that your band reads exactly as it did before. It writes nothing while
your band is MAIN (ISC-31), and it has no command that keys the transmitter
(ISC-30).

The radio doesn't report which band is MAIN, so the driver finds out by
selecting. Selecting the band that is already MAIN changes nothing, so the
first selection that changes what MAIN reads has just moved MAIN off your band.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from enum import Enum

from scout.radio import civ
from scout.radio.civ import NoReply, Rejected
from scout.radio.driver import RadioBusy, RadioError, RadioState, TuneRequest
from scout.radio.profile import ID_5100A
from scout.radio.serial_port import SerialPort


class Cmd(Enum):
    """Every command the driver sends: a command number and any fixed
    subcommand, from the Full Manual's command table (p. 13-17). Nothing else
    reaches the radio."""
    READ_FREQ = b"\x03"
    READ_MODE = b"\x04"
    SET_FREQ = b"\x05"
    SET_MODE = b"\x06"
    SELECT = b"\x07"            # alone: VFO mode. With D0 or D1: make A or B the MAIN band
    READ_OFFSET = b"\x0c"
    SET_OFFSET = b"\x0d"
    DUPLEX = b"\x0f"            # alone reads it. 10 simplex, 11 DUP-, 12 DUP+ set it
    SQUELCH = b"\x15\x01"       # 00 closed, 01 open
    RF_METER = b"\x15\x11"      # 0000 to 0255
    WATCH = b"\x16\x59"         # 00 single watch, 01 Dualwatch
    DV_SQUELCH = b"\x16\x5b"    # 00 DSQL and CSQL off
    TONE = b"\x16\x5d"          # 00 off, 01 TONE, 06 DTCS(T)
    REPEATER_TONE = b"\x1b\x00"
    DTCS_CODE = b"\x1b\x02"
    DV_CALLS = b"\x1f\x01"      # UR, RPT1 and RPT2, 8 characters each


A_BAND, B_BAND = b"\xd0", b"\xd1"
BAND_NAMES = {A_BAND: "A", B_BAND: "B"}
DUALWATCH = b"\x01"
OPEN = b"\x01"
MODES = {"FM": b"\x05\x01", "FM-N": b"\x05\x02", "DV": b"\x17\x01"}
SIMPLEX, DUP_MINUS, DUP_PLUS = b"\x10", b"\x11", b"\x12"
TONE_OFF, TONE_ENCODE, DTCS_ENCODE = b"\x00", b"\x01", b"\x06"
UR_CQCQCQ = b"CQCQCQ  "   # the only UR the driver writes (ISC-65)
BAUD_RATES = (4800, 9600, 19200)
MAX_OFFSET_HZ = 59_995_000

# What MAIN reads like, for telling your band from SUB and for checking that
# your band came back unchanged.
FINGERPRINT = (Cmd.READ_FREQ, Cmd.READ_MODE, Cmd.DUPLEX, Cmd.READ_OFFSET, Cmd.TONE,
               Cmd.REPEATER_TONE, Cmd.DTCS_CODE, Cmd.DV_CALLS)
Reading = tuple[bytes | None, ...]   # one reply per FINGERPRINT command; None where the radio said NG


@dataclass(frozen=True)
class Setting:
    """One value the driver writes to SUB, and the command that reads it back."""
    write: Cmd
    read: Cmd
    value: bytes


def dstar_field(callsign: str | None) -> bytes:
    """An 8-character D-STAR call sign field with any module letter last:
    "W7ABC  B", "W7ABC B" and "w7abc b" all give b"W7ABC  B"."""
    parts = (callsign or "").upper().split()
    if len(parts) == 2 and len(parts[1]) == 1:
        text = parts[0].ljust(7) + parts[1]
    else:
        text = " ".join(parts).ljust(8)
    if not re.fullmatch(r"[A-Z0-9/ ]{8}", text):
        raise ValueError(f"not a D-STAR call sign: {callsign!r}")
    return text.encode("ascii")


def plan(request: TuneRequest) -> tuple[Setting, ...]:
    """What SUB must hold for the request, in the order to write it. The
    frequency goes first because the radio's Auto Repeater function resets
    duplex when the frequency changes. A tone value goes before the tone mode
    that sends it, so the radio never sends a stale tone."""
    if request.mode not in MODES:
        raise ValueError(f"the ID-5100A can't tune {request.mode}")
    offset = request.offset_hz
    if abs(offset) > MAX_OFFSET_HZ:
        raise ValueError(f"the ID-5100A's duplex offset stops at 59.995 MHz, not {abs(offset)} Hz")
    settings = [
        Setting(Cmd.SET_FREQ, Cmd.READ_FREQ, civ.freq_bytes(request.output_hz)),
        Setting(Cmd.SET_MODE, Cmd.READ_MODE, MODES[request.mode]),
        Setting(Cmd.DUPLEX, Cmd.DUPLEX, DUP_PLUS if offset > 0 else DUP_MINUS if offset < 0 else SIMPLEX),
    ]
    if offset:
        settings.append(Setting(Cmd.SET_OFFSET, Cmd.READ_OFFSET, civ.offset_bytes(abs(offset))))
    if request.mode == "DV":
        calls = UR_CQCQCQ + dstar_field(request.dv_rpt1) + dstar_field(request.dv_rpt2)
        settings += [Setting(Cmd.DV_SQUELCH, Cmd.DV_SQUELCH, b"\x00"),
                     Setting(Cmd.DV_CALLS, Cmd.DV_CALLS, calls)]
    elif request.ctcss_hz is not None:
        settings += [Setting(Cmd.REPEATER_TONE, Cmd.REPEATER_TONE, civ.tone_bytes(request.ctcss_hz)),
                     Setting(Cmd.TONE, Cmd.TONE, TONE_ENCODE)]
    elif request.dcs_code is not None:
        settings += [Setting(Cmd.DTCS_CODE, Cmd.DTCS_CODE, civ.dtcs_bytes(request.dcs_code)),
                     Setting(Cmd.TONE, Cmd.TONE, DTCS_ENCODE)]
    else:
        settings.append(Setting(Cmd.TONE, Cmd.TONE, TONE_OFF))
    return tuple(settings)


class ID5100Driver:
    """RadioDriver for the ID-5100A on the CI-V serial device at `path`.

    poll() bails out at the first unanswered read, so it reports a lost link
    within reply_timeout. Poll at least every 4 s to see a lost link within
    5 s (ISC-7), and every 0.4 s to see the transmitter key within 0.5 s
    (ISC-6).
    """

    profile = ID_5100A
    checks_sub_squelch = True   # SUB can only be read during a tune; tune_sub refuses while it receives (ISC-8)

    def __init__(self, path: str, baud: int = 19200, address: int = 0x8C, reply_timeout: float = 0.5):
        if baud not in BAUD_RATES:
            raise ValueError(f"the ID-5100A's CI-V runs at {BAUD_RATES} bps, not {baud}")
        if not 0x01 <= address <= 0xDF:
            raise ValueError(f"a CI-V address is 01h to DFh, not {address:02X}h")
        self.path = path
        self.baud = baud
        self.address = address
        self.reply_timeout = reply_timeout
        self._port: SerialPort | None = None
        self._lock = asyncio.Lock()
        self._sub_hz: int | None = None

    async def poll(self) -> RadioState:
        """MAIN's frequency and whether the radio is transmitting. Reading SUB
        would take MAIN off your band, so sub_hz is what SUB read back at the
        last tune, and SUB's squelch is unknown (tune_sub checks it)."""
        async with self._lock:
            try:
                main = await self._ask(Cmd.READ_FREQ)
                meter = await self._read_or_none(Cmd.RF_METER)
            except NoReply:
                return RadioState(link_up=False)
        return RadioState(True, sub_hz=self._sub_hz, main_hz=civ.freq_from(main),
                          transmitting=None if meter is None else civ.from_bcd(meter) > 0)

    async def tune_sub(self, request: TuneRequest) -> None:
        """Puts SUB on the request's repeater, or raises RadioError. Refuses
        while the radio transmits, while SUB receives a signal, and when MAIN
        is already on the repeater. A failure after the first write to SUB can
        leave SUB partly tuned; your band is given back either way."""
        if not self.profile.covers(request.output_hz):
            raise ValueError(f"{request.output_hz} Hz is outside the ID-5100A's bands")
        settings = plan(request)
        target = (civ.freq_bytes(request.output_hz), MODES[request.mode])
        async with self._lock:
            if await self._ask(Cmd.WATCH) != DUALWATCH:
                raise RadioError("the radio is in single watch, so it has no SUB band")
            if civ.from_bcd(await self._ask(Cmd.RF_METER)):
                raise RadioBusy("the radio is transmitting", reason="transmitting")
            yours = tuple([await self._read_or_none(cmd) for cmd in FINGERPRINT])
            if yours[:2] == target:
                raise RadioError("MAIN is already on this repeater")
            your_band = await self._take_sub(yours)
            try:
                if await self._ask(Cmd.SQUELCH) == OPEN:
                    raise RadioBusy("SUB is receiving a signal")
                self._sub_hz = None
                await self._ask(Cmd.SELECT)
                for s in settings:
                    await self._ask(s.write, s.value)
                for s in settings:
                    if (got := await self._ask(s.read)) != s.value:
                        raise RadioError(f"SUB read back {s.read.name} as {got.hex(' ')}, not {s.value.hex(' ')}")
            finally:
                await self._give_back(your_band, yours)
            self._sub_hz = request.output_hz

    async def close(self) -> None:
        self._drop_port()

    async def _take_sub(self, yours: Reading) -> bytes:
        """Makes SUB the MAIN band, and returns the 07 subcommand that gives
        MAIN back to your band."""
        try:
            for band, other in ((B_BAND, A_BAND), (A_BAND, B_BAND)):
                await self._ask(Cmd.SELECT, band)
                if not await self._reads_as(yours):
                    return other
        except RadioError as e:
            raise RadioError("failed while finding your band, so MAIN may have moved: check it") from e
        raise RadioError("both bands read the same, so the driver can't tell which one is yours. "
                         "The A band is now MAIN: check it")

    async def _give_back(self, band: bytes, yours: Reading) -> None:
        """Makes your band MAIN again and checks that it reads as it did before the tune."""
        name = BAND_NAMES[band]
        try:
            await self._ask(Cmd.SELECT, band)
            same = await self._reads_as(yours)
        except RadioError as e:
            raise RadioError(f"couldn't make the {name} band MAIN again: check which band is MAIN") from e
        if not same:
            raise RadioError(f"the {name} band, your MAIN, doesn't read as it did before the tune: check it")

    async def _reads_as(self, reading: Reading) -> bool:
        """Whether MAIN reads like `reading`, stopping at the first difference."""
        for cmd, value in zip(FINGERPRINT, reading):
            if await self._read_or_none(cmd) != value:
                return False
        return True

    async def _read_or_none(self, cmd: Cmd) -> bytes | None:
        try:
            return await self._ask(cmd)
        except Rejected:
            return None

    async def _ask(self, cmd: Cmd, data: bytes = b"") -> bytes:
        try:
            if self._port is None:
                self._port = SerialPort.open(self.path, self.baud)
            return await civ.request(self._port, self.address, cmd.value, data, timeout=self.reply_timeout)
        except OSError as e:
            self._drop_port()
            raise NoReply(f"{self.path}: {e}") from e

    def _drop_port(self) -> None:
        if self._port is not None:
            self._port.close()
            self._port = None

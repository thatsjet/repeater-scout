"""The driver for every radio that has none of its own, through Hamlib's
rigctld (ISC-83). Nothing here is about one radio: what each can do comes from
scout/radio/models.py, and docs/radios.md says what that means for operators.

Every setting the radio can report is read back after a tune, and a difference
is a RadioError. A setting it can't report is written and logged as unchecked.

Hamlib answers from memory for half a second after each read or write, so a
read-back would only repeat what was just written. Each run is told to stop
that with set_cache, because its cache_timeout option does nothing (4.7.2).
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from enum import Enum

from scout.radio.bands import SecondBand
from scout.radio.bluetooth import BluetoothLink
from scout.radio.driver import NoReply, RadioBusy, RadioError, RadioState, Rejected, TuneRequest, Tunes
from scout.radio.models import Capabilities
from scout.radio.rigctld import Command, NotThere, Rigctld

REPLY_TIMEOUT_S = 1.5       # Hamlib asks again after 1 s without a reply, so this allows one lost frame
FIRST_REPLY_TIMEOUT_S = 5.0    # the first request after a Bluetooth link opens can go unanswered
ABOVE_NORMAL_HZ = 15_000
RETRY_S = (1.0, 2.0, 4.0)   # between tries to reach the radio; the last one repeats

log = logging.getLogger(__name__)


class Vfo(Enum):
    MAIN = "Main"
    SUB = "Sub"
    A = "VFOA"
    B = "VFOB"


BAND_PAIRS = ((Vfo.MAIN, Vfo.SUB), (Vfo.A, Vfo.B))


class Func(Enum):
    """The functions Scout reads or sets, by Hamlib's names."""
    TONE = "TONE"               # send the CTCSS tone
    TONE_SQUELCH = "TSQL"       # send it, and stay silent unless it comes back
    DCS = "CSQL"                # send the DCS code, and stay silent unless it comes back
    BOTH_BANDS = "DUAL_WATCH"


class Shift(Enum):
    NONE = "None"
    MINUS = "-"
    PLUS = "+"


@dataclass(frozen=True)
class Read:
    """One setting Scout can ask the radio for."""
    command: Command
    func: Func | None = None
    needs: str = ""                 # the ability, by Hamlib's name, that a radio must have to answer

    @property
    def arguments(self) -> tuple[str, ...]:
        return () if self.func is None else (self.func.value,)

    def possible(self, radio: Capabilities) -> bool:
        return self.func.value in radio.get_funcs if self.func else radio.can(self.needs)


FREQ = Read(Command.GET_FREQ, needs="get Frequency")
MODE = Read(Command.GET_MODE, needs="get Mode")
SHIFT = Read(Command.GET_SHIFT, needs="get Repeater Duplex")
OFFSET = Read(Command.GET_OFFSET, needs="get Repeater Offset")
CTCSS = Read(Command.GET_CTCSS, needs="get CTCSS")
DCS = Read(Command.GET_DCS, needs="get DCS")
TONE_ON = Read(Command.GET_FUNC, Func.TONE)
TONE_SQUELCH_ON = Read(Command.GET_FUNC, Func.TONE_SQUELCH)
DCS_ON = Read(Command.GET_FUNC, Func.DCS)
BOTH_BANDS_ON = Read(Command.GET_FUNC, Func.BOTH_BANDS)
# What a band reads like, for telling yours from the other and for checking it came back unchanged.
FINGERPRINT = (FREQ, MODE, SHIFT, OFFSET, TONE_ON, CTCSS, TONE_SQUELCH_ON, DCS_ON, DCS)


@dataclass(frozen=True)
class Setting:
    """One value a tune writes, what to read it back with, and what that
    should say. `want` may hold fewer values than the radio reports."""
    write: Command
    arguments: tuple[str | int, ...]
    read: Read
    want: tuple[str, ...]


def set_func(func: Func, on: bool) -> Setting:
    value = str(int(on))
    return Setting(Command.SET_FUNC, (func.value, value), Read(Command.GET_FUNC, func), (value,))


def mode_setting(mode: str, radio: Capabilities) -> Setting:
    """FM or narrow FM. Hamlib has a mode of its own for narrow FM on some
    radios (TM-V71) and a narrower FM passband on others.

    On Icom's FM radios (ID-52) it turns the passband into a number: above
    normal is 1, the radio's FM; normal is 2, its FM-N; and below normal is 3,
    which the radio doesn't have. It can't tell 1 from 2 when reading, so there
    and on every other CI-V radio only "FM" is checked, not how wide."""
    if "FMN" in radio.modes:
        name = "FMN" if mode == "FM-N" else "FM"
        return Setting(Command.SET_MODE, (name, 0), MODE, (name,))
    if not radio.fm_narrow_hz:
        return Setting(Command.SET_MODE, ("FM", 0), MODE, ("FM",))
    if radio.fm_or_fm_narrow:
        width = radio.fm_normal_hz if mode == "FM-N" else ABOVE_NORMAL_HZ
    else:
        width = radio.fm_narrow_hz if mode == "FM-N" else radio.fm_normal_hz
    return Setting(Command.SET_MODE, ("FM", width), MODE, ("FM",) if radio.speaks_civ else ("FM", str(width)))


def plan(request: TuneRequest, radio: Capabilities) -> tuple[Setting, ...]:
    """What the band must hold for the request, in the order to write it. The
    frequency goes first, because many radios set the offset direction
    themselves when it changes. The tone goes out only once its value is set.
    Raises RadioError for a tone this radio can't send: better no tune than
    one without its tone."""
    if not radio.profile.covers(request.output_hz) or request.mode not in radio.profile.modes:
        raise ValueError(f"the {radio.name} can't use {request.mode} on {request.output_hz} Hz")
    offset = request.offset_hz
    shift = Shift.PLUS if offset > 0 else Shift.MINUS if offset < 0 else Shift.NONE
    settings = [Setting(Command.SET_FREQ, (request.output_hz,), FREQ, (str(request.output_hz),)),
                mode_setting(request.mode, radio),
                Setting(Command.SET_SHIFT, (shift.value,), SHIFT, (shift.value,))]
    if offset:
        settings.append(Setting(Command.SET_OFFSET, (abs(offset),), OFFSET, (str(abs(offset)),)))
    if request.dcs_code is not None:
        code = int(request.dcs_code)
        if not radio.sends_dcs or code not in radio.dcs_codes:
            raise RadioError(f"Hamlib can't send DCS {request.dcs_code} on the {radio.name}, so it isn't tuned")
        return (*settings, set_func(Func.TONE, False),
                Setting(Command.SET_DCS, (code,), DCS, (str(code),)), set_func(Func.DCS, True))
    if request.ctcss_hz is None:
        return (*settings, set_func(Func.TONE, False))
    tenths = round(request.ctcss_hz * 10)
    if tenths not in radio.ctcss_tenths:
        raise RadioError(f"the {radio.name} has no {request.ctcss_hz} Hz tone, so it isn't tuned")
    return (*settings, Setting(Command.SET_CTCSS, (tenths,), CTCSS, (str(tenths),)), set_func(Func.TONE, True))


class HamlibDriver(SecondBand[Vfo, Read]):
    """RadioDriver for any radio Hamlib can set to a repeater. `device` is a
    serial device's path or a Bluetooth link. The radio is reached in the
    background: until it answers, and again after it stops, poll() says the
    link is down without waiting."""

    checks_squelch = True      # tune() refuses while the band receives (ISC-8)

    def __init__(self, radio: Capabilities, rigctld: str, device: str | BluetoothLink, tunes: Tunes = Tunes.SECOND,
                 baud: int | None = None, civ_address: int | None = None, *, reply_timeout: float = REPLY_TIMEOUT_S,
                 first_reply_timeout: float = FIRST_REPLY_TIMEOUT_S, retry_s: tuple[float, ...] = RETRY_S):
        self.radio = radio
        self.profile = radio.profile
        self.tunes = Tunes.MAIN if radio.one_band else tunes
        self.reports_tx = radio.can("get PTT")
        self.fingerprint = tuple(r for r in FINGERPRINT if r.possible(radio))
        self.bands = next((p for p in BAND_PAIRS if {v.value for v in p} <= radio.vfos), BAND_PAIRS[0])
        self._program = rigctld
        self._options = ["-m", str(radio.number)]
        if baud is not None:
            self._options += ["-s", str(baud)]
        if civ_address is not None:
            self._options += ["-c", str(civ_address)]
        self._device = device
        self._reply_timeout, self._first_reply_timeout, self._retry_s = reply_timeout, first_reply_timeout, retry_s
        self._reports_band = radio.can("get VFO")
        self._reports_squelch = radio.can("get DCD")
        self._lock = asyncio.Lock()
        self._rig: Rigctld | None = None
        self._finished: Rigctld | None = None      # missed an answer: to be closed before the next one starts
        self._connecting: asyncio.Task | None = None
        self._told_limits = False
        self._tuned_hz: int | None = None

    async def poll(self) -> RadioState:
        """The frequency you're on and whether the radio is transmitting. On a
        second band, tuned_hz is what it read back at the last tune, and its
        squelch is unknown: reading them would take you off your band.

        One missed answer ends a run of rigctld, so a tune can break off with
        the second band selected and the radio back a second later. The first
        poll then gives you your band back."""
        squelch = None
        async with self._lock:
            if not self._connected():
                return RadioState(link_up=False)
            try:
                transmitting = await self._flag(Command.GET_PTT) if self.reports_tx else None
                if transmitting is not True:
                    await self._return_owed()
                main = int((await self._ask(Command.GET_FREQ))[0])
                if self.tunes is Tunes.MAIN and self._reports_squelch:
                    squelch = await self._flag(Command.GET_SQUELCH)
            except RadioError as e:
                log.debug("poll: %s", e)
                return RadioState(link_up=False)
        return RadioState(True, tuned_hz=main if self.tunes is Tunes.MAIN else self._tuned_hz, main_hz=main,
                          squelch_open=squelch, transmitting=transmitting)

    async def tune(self, request: TuneRequest) -> None:
        """Puts the band Accept tunes on the request's repeater, or raises
        RadioError. Refuses while the radio transmits, while that band
        receives a signal, and, tuning the second band, when yours is already
        on the repeater. A failure after the first write can leave the band
        partly tuned; a second band is given back for yours either way."""
        settings = plan(request, self.radio)
        async with self._lock:
            if not self._connected():
                raise NoReply("the radio isn't connected")
            if self.reports_tx and await self._flag(Command.GET_PTT) is not False:
                raise RadioBusy("the radio is transmitting, or didn't say that it isn't", reason="transmitting")
            if self.tunes is Tunes.MAIN:
                await self._put(settings)
                return
            if await self._shows_one_band():
                raise RadioError("the radio is showing one band only, so it has no second band to tune")
            await self._return_owed()
            yours = await self._read_yours()
            if yours[0] == (str(request.output_hz),):
                raise RadioError("the band you're on is already on this repeater's frequency")
            async with self._second_band(yours):
                await self._put(settings)
            self._tuned_hz = request.output_hz

    async def close(self) -> None:
        if self._connecting is not None:
            self._connecting.cancel()
            await asyncio.gather(self._connecting, return_exceptions=True)
        for rig in (self._rig, self._finished):
            if rig is not None:
                await rig.close()
        self._rig = self._finished = None
        if isinstance(self._device, BluetoothLink):
            await self._device.close()

    async def _shows_one_band(self) -> bool:
        """Whether a radio with Main and Sub has its Sub switched off, as far
        as Hamlib can tell: for most it can't."""
        if not BOTH_BANDS_ON.possible(self.radio):
            return False
        await self._selected()       # a radio that reports A or B has no Sub to switch off
        return self.bands[0] is Vfo.MAIN and await self._read_or_none(BOTH_BANDS_ON) == ("0",)

    async def _put(self, settings: tuple[Setting, ...]) -> None:
        """Writes the settings to the selected band, and reads back each one the radio can report."""
        if self._reports_squelch and await self._flag(Command.GET_SQUELCH) is not False:
            raise RadioBusy("the band is receiving a signal, or didn't say that it isn't")
        sends_dcs = settings[-1].read == DCS_ON
        if sends_dcs and DCS_ON.possible(self.radio) and await self._read_or_none(DCS_ON) is None:
            raise RadioError(f"the {self.radio.name} refused to say whether it sends DCS, so it isn't tuned")
        settings = (*settings[:-1], *await self._other_squelches_off(sends_dcs), settings[-1])
        self._tuned_hz = None
        for s in settings:
            await self._ask(s.write, *s.arguments)
        for s in settings:
            if s.read.possible(self.radio):
                got = await self._ask(s.read.command, *s.read.arguments)
                if got[:len(s.want)] != s.want:
                    raise RadioError(f"{' '.join((s.read.command.value[1], *s.read.arguments))} read back "
                                     f"{' '.join(got)}, not {' '.join(s.want)}")

    async def _other_squelches_off(self, sends_dcs: bool) -> list[Setting]:
        """What turns off a tone or DCS squelch left on from before. With one
        on, the band would stay silent on the new repeater."""
        off = []
        for read in (TONE_SQUELCH_ON,) if sends_dcs else (TONE_SQUELCH_ON, DCS_ON):
            if read.func.value not in self.radio.set_funcs:
                continue
            if not read.possible(self.radio) or await self._read_or_none(read) == ("1",):
                off.append(set_func(read.func, False))
        return off

    async def _select(self, band: Vfo) -> None:
        await self._ask(Command.SET_VFO, band.value)

    async def _selected(self) -> Vfo | None:
        """The selected band, or None on a radio that can't say. Some that
        Hamlib lists as able to say it aren't."""
        if not self._reports_band:
            return None
        try:
            said = (await self._ask(Command.GET_VFO))[0]
        except NotThere:
            self._reports_band = False
            return None
        pair = next((p for p in BAND_PAIRS if said in (p[0].value, p[1].value)
                     and {v.value for v in p} <= self.radio.vfos), None)
        if pair is None:
            raise RadioError(f"the radio says it's on {said}, which isn't one of its two bands")
        self.bands = pair
        return Vfo(said)

    async def _read_or_none(self, what: Read) -> tuple[str, ...] | None:
        try:
            return await self._ask(what.command, *what.arguments)
        except Rejected:
            return None

    async def _flag(self, command: Command) -> bool | None:
        """A yes or no from the radio; None when it refused to say."""
        try:
            return int((await self._ask(command))[0]) != 0
        except Rejected:
            return None

    async def _ask(self, command: Command, *arguments: str | int) -> tuple[str, ...]:
        if self._rig is None:
            raise NoReply("the link to the radio is down")
        try:
            return await self._rig.ask(command, *arguments, timeout=self._reply_timeout)
        except NoReply:
            self._finished, self._rig = self._rig, None
            raise

    def _connected(self) -> bool:
        """Whether there's a radio to ask. If not, sees to it that one is being looked for."""
        if self._rig is not None and isinstance(self._device, BluetoothLink) and not self._device.up:
            self._finished, self._rig = self._rig, None
        if self._rig is None and (self._connecting is None or self._connecting.done()):
            self._connecting = asyncio.create_task(self._connect(), name="radio link")
        return self._rig is not None

    async def _connect(self) -> None:
        """Starts rigctld until the radio answers through it."""
        told = None
        tries = 0
        while self._rig is None:
            if self._finished is not None:
                await self._finished.close()
                self._finished = None
            try:
                self._rig = await self._open()
            except (RadioError, OSError) as e:
                if str(e) != told:
                    log.info("the %s isn't answering: %s", self.radio.name, e)
                    told = str(e)
                await asyncio.sleep(self._retry_s[min(tries, len(self._retry_s) - 1)])
                tries += 1
        self._tell_limits()

    async def _open(self) -> Rigctld:
        if isinstance(self._device, BluetoothLink):
            path = await self._device.address_for_hamlib()
        elif os.path.exists(self._device):
            path = self._device
        else:
            raise NoReply(f"{self._device} isn't there")
        rig = await Rigctld.start(self._program, *self._options, "-r", path)
        try:
            await rig.ask(Command.SET_CACHE, 0, timeout=self._first_reply_timeout)
            await rig.ask(Command.GET_FREQ, timeout=self._first_reply_timeout)
            self.reports_tx = self.reports_tx and await self._has(rig, Command.GET_PTT)
            self._reports_squelch = self._reports_squelch and await self._has(rig, Command.GET_SQUELCH)
        except BaseException:
            await rig.close()
            raise
        return rig

    async def _has(self, rig: Rigctld, command: Command) -> bool:
        """Whether the radio has this at all. Hamlib's list says so for some
        that don't. A radio that has it but refuses to say right now still
        has it, and every tune waits until it answers."""
        try:
            await rig.ask(command, timeout=self._reply_timeout)
        except NotThere:
            return False
        except Rejected:
            pass
        return True

    def _tell_limits(self) -> None:
        """Logs once what's different about tuning this radio."""
        log.info("%s connected", self.radio.name)
        if self._told_limits:
            return
        self._told_limits = True
        if self.radio.one_band:
            log.info("it has one receiver, so Accept tunes the channel you're on")
        if not self.reports_tx:
            log.warning("it can't report when it's transmitting, so nothing holds back a tune while you talk")
        if not self._reports_squelch:
            log.warning("it can't report its squelch, so nothing holds back a tune while the band receives")
        unread = [name for name, read in (("mode", MODE), ("offset direction", SHIFT), ("offset", OFFSET),
                                          ("tone", CTCSS), ("tone on or off", TONE_ON)) if not read.possible(self.radio)]
        if self.radio.speaks_civ and "FM-N" in self.profile.modes and "FMN" not in self.radio.modes:
            unread.append("FM width")
        if unread:
            log.warning("it can't report its %s, so that's set without checking", ", ".join(unread))

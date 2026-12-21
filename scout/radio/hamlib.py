"""The driver for every radio that has none of its own, through Hamlib's
rigctld. Nothing here is about one radio: what each can do comes from
scout/radio/models.py, and docs/radios.md says what that means for operators.

Every command goes to Hamlib's current VFO, the band selected on the radio,
and none of them selects another (scout/radio/rigctld.py).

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

from scout.listings import Ctcss, Dcs
from scout.radio.bluetooth import BluetoothLink
from scout.radio.driver import MovedOff, NoReply, RadioBusy, RadioError, RadioState, Rejected, TuneRequest
from scout.radio.models import Capabilities
from scout.radio.rigctld import Command, NotThere, Rigctld

REPLY_TIMEOUT_S = 1.5       # Hamlib asks again after 1 s without a reply, so this allows one lost frame
FIRST_REPLY_TIMEOUT_S = 5.0    # the first request after a Bluetooth link opens can go unanswered
ABOVE_NORMAL_HZ = 15_000
RETRY_S = (1.0, 2.0, 4.0)   # between tries to reach the radio; the last one repeats

log = logging.getLogger(__name__)


class Func(Enum):
    """The functions Scout reads or sets, by Hamlib's names."""
    TONE = "TONE"               # send the CTCSS tone
    TONE_SQUELCH = "TSQL"       # send it, and stay silent unless it comes back
    DCS = "CSQL"                # send the DCS code, and stay silent unless it comes back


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
    radios and a narrower FM passband on others.

    On Icom's FM radios it turns the passband into a number: above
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


def plan(request: TuneRequest, radio: Capabilities) -> tuple[tuple[Setting, ...], Setting]:
    """What the band must hold for the request, in the order to write it, and
    the switch that sends its tone or turns tones off, to write last. The
    frequency goes first, because many radios set the offset direction
    themselves when it changes. The tone goes out only once its value is set.
    Raises RadioError for a tone this radio can't send: better no tune than
    one without its tone."""
    if not radio.profile.covers(request.output_hz) or request.mode not in radio.profile.modes:
        raise ValueError(f"the {radio.name} can't use {request.mode} on {request.output_hz} Hz")
    offset = request.offset_hz
    shift = "+" if offset > 0 else "-" if offset < 0 else "None"
    settings = [Setting(Command.SET_FREQ, (request.output_hz,), FREQ, (str(request.output_hz),)),
                mode_setting(request.mode, radio),
                Setting(Command.SET_SHIFT, (shift,), SHIFT, (shift,))]
    if offset:
        settings.append(Setting(Command.SET_OFFSET, (abs(offset),), OFFSET, (str(abs(offset)),)))
    match request.tone:
        case Dcs(text):
            code = int(text)
            if not radio.sends_dcs or code not in radio.dcs_codes:
                raise RadioError(f"Hamlib can't send DCS {text} on the {radio.name}, so it isn't tuned")
            settings += [set_func(Func.TONE, False), Setting(Command.SET_DCS, (code,), DCS, (str(code),))]
            return tuple(settings), set_func(Func.DCS, True)
        case Ctcss(hz):
            tenths = round(hz * 10)
            if tenths not in radio.ctcss_tenths:
                raise RadioError(f"the {radio.name} has no {hz} Hz tone, so it isn't tuned")
            return (*settings, Setting(Command.SET_CTCSS, (tenths,), CTCSS, (str(tenths),))), set_func(Func.TONE, True)
    return tuple(settings), set_func(Func.TONE, False)


class HamlibDriver:
    """RadioDriver for any radio Hamlib can set to a repeater. `device` is a
    serial device's path or a Bluetooth link. The radio is reached in the
    background: until it answers, and again after it stops, poll() says the
    link is down without waiting."""

    def __init__(self, radio: Capabilities, rigctld: str, device: str | BluetoothLink, baud: int | None = None,
                 civ_address: int | None = None, *, reply_timeout: float = REPLY_TIMEOUT_S,
                 first_reply_timeout: float = FIRST_REPLY_TIMEOUT_S, retry_s: tuple[float, ...] = RETRY_S):
        self.radio = radio
        self.reports_tx = radio.can("get PTT")
        self._program = rigctld
        self._options = ["-m", str(radio.number)]
        if baud is not None:
            self._options += ["-s", str(baud)]
        if civ_address is not None:
            self._options += ["-c", str(civ_address)]
        self._device = device
        self._reply_timeout, self._first_reply_timeout, self._retry_s = reply_timeout, first_reply_timeout, retry_s
        self._reports_squelch = radio.can("get DCD")
        self._lock = asyncio.Lock()
        self._rig: Rigctld | None = None
        self._finished: Rigctld | None = None      # missed an answer: to be closed before the next one starts
        self._connecting: asyncio.Task | None = None
        self._told_limits = False

    async def poll(self) -> RadioState:
        """Whether the radio answers, and whether it's transmitting."""
        async with self._lock:
            try:
                transmitting = await self._transmitting()
            except RadioError as e:
                log.debug("poll: %s", e)
                return RadioState(link_up=False)
        return RadioState(True, transmitting)

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        """Puts the selected band on the request's repeater, and reads back
        each setting the radio can report, or raises RadioError. It raises
        RadioBusy, and writes nothing, while the radio transmits or won't say
        that it doesn't, and while the band receives a signal. A failure after
        the first write can leave the band partly tuned."""
        body, tone_switch = plan(request, self.radio)
        async with self._lock:
            transmitting = await self._transmitting()
            if transmitting or (transmitting is None and self.reports_tx):
                raise RadioBusy("the radio is transmitting, or didn't say that it isn't", reason="transmitting")
            if only_if_there:
                if await self._ask(FREQ.command) != body[0].want:
                    raise MovedOff("the band isn't on this repeater any more")
                body = body[1:]                 # the band is on its frequency already
            if self._reports_squelch and await self._flag(Command.GET_SQUELCH) is not False:
                raise RadioBusy("the band is receiving a signal, or didn't say that it isn't")
            sends_dcs = tone_switch.read == DCS_ON
            if sends_dcs and DCS_ON.possible(self.radio) and await self._read_or_none(DCS_ON) is None:
                raise RadioError(f"the {self.radio.name} refused to say whether it sends DCS, so it isn't tuned")
            settings = (*body, *await self._other_squelches_off(sends_dcs), tone_switch)
            for s in settings:
                await self._ask(s.write, *s.arguments)
            for s in settings:
                if s.read.possible(self.radio):
                    got = await self._ask(s.read.command, *s.read.arguments)
                    if got[:len(s.want)] != s.want:
                        raise RadioError(f"{' '.join((s.read.command.value[1], *s.read.arguments))} read back "
                                         f"{' '.join(got)}, not {' '.join(s.want)}")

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

    async def _transmitting(self) -> bool | None:
        """None when the radio can't or won't say. Raises NoReply at once
        while there's no radio to ask."""
        if not self._connected():
            raise NoReply("the radio isn't connected")
        if self.reports_tx:
            return await self._flag(Command.GET_PTT)
        await self._ask(Command.GET_FREQ)       # nothing else shows that it still answers
        return None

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
        if not self.reports_tx:
            log.warning("it can't report when it's transmitting, so nothing holds back a tune while you talk")
        if not self._reports_squelch:
            log.warning("it can't report its squelch, so nothing holds back a tune while the band receives")
        unread = [name for name, read in (("mode", MODE), ("offset direction", SHIFT), ("offset", OFFSET),
                                          ("tone", CTCSS), ("tone on or off", TONE_ON)) if not read.possible(self.radio)]
        if self.radio.speaks_civ and "FM-N" in self.radio.profile.modes and "FMN" not in self.radio.modes:
            unread.append("FM width")
        if unread:
            log.warning("it can't report its %s, so that's set without checking", ", ".join(unread))

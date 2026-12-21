"""Tuning one fixed band, whichever one you're on, and leaving you on the band
you were on. Every driver polls and tunes in the order set here.

On many two-band radios every command acts on the selected band, which is the
one you talk on. Selecting is absolute: a radio told to select B is on B,
wherever it was. So a driver selects the band Scout tunes before it writes
anything, and never writes to the other. While that band is selected, PTT
transmits on it.

Which band you were on matters only for giving your selection back. Some
radios can't say. For those, the first selection that changes what the radio
reads has just left your band.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator, Generic, TypeVar

from scout.radio.driver import Band, RadioBusy, RadioError, RadioState, TuneRequest

log = logging.getLogger(__name__)
What = TypeVar("What")                # one thing a driver can read from the selected band
Plan = TypeVar("Plan")                # what a driver writes for one request
Reading = tuple[object, ...]          # what each of `fingerprint` read; None where the radio refused


@dataclass(frozen=True)
class Owed:
    """A selection still to be given back, because the link dropped first.
    unless: what the band you were on reads, when that's all that's known of
    it. A radio that still reads like that hasn't left it."""
    band: Band
    unless: Reading | None = None


class FixedBand(Generic[What, Plan]):
    """What every driver shares: the order of a poll and a tune, and moving
    between the bands. `fingerprint` is what tells the bands apart, and what
    shows that yours came back unchanged."""

    tunes: Band | None               # None: the radio has one band, and nothing here applies
    reports_tx: bool
    fingerprint: tuple[What, ...]
    _lock: asyncio.Lock
    _owed: Owed | None = None

    async def poll(self) -> RadioState:
        """Whether the radio is transmitting. The band Scout tunes isn't read:
        reading it could take you off yours.

        A reply lost in the middle of a tune can leave that band selected, so
        PTT would transmit on it. The first poll that doesn't find the radio
        transmitting selects yours again."""
        async with self._lock:
            try:
                transmitting = await self._transmitting()
                if transmitting is not True:
                    await self._return_owed()
            except RadioError as e:
                log.debug("poll: %s", e)
                return RadioState(link_up=False)
        return RadioState(True, transmitting)

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        """Puts the band Scout tunes on the request's repeater, or raises
        RadioError. First it checks the transmitter, and raises RadioBusy
        while the radio transmits or won't say that it doesn't. _put checks
        the band's squelch, which can be read only once the band is selected.
        A failure after the first write can leave the band partly tuned; the
        band you were on is selected again either way."""
        plan = self._plan(request)
        async with self._lock:
            transmitting = await self._transmitting()
            if transmitting or (transmitting is None and self.reports_tx):
                raise RadioBusy("the radio is transmitting, or didn't say that it isn't", reason="transmitting")
            async with self._tuned_band():
                await self._put(plan, only_if_there)

    def _plan(self, request: TuneRequest) -> Plan:
        """What the band must hold for the request. Raises ValueError or
        RadioError for one this radio can't tune, before anything is sent."""
        raise NotImplementedError

    async def _transmitting(self) -> bool | None:
        """None when the radio can't or won't say. Raises NoReply when it doesn't answer."""
        raise NotImplementedError

    async def _put(self, plan: Plan, only_if_there: bool) -> None:
        """Writes the plan to the selected band and reads it back. Raises
        RadioBusy, and writes nothing, while the band receives a signal."""
        raise NotImplementedError

    async def _select(self, band: Band) -> None:
        raise NotImplementedError

    async def _read_or_none(self, what: What) -> object | None:
        raise NotImplementedError

    async def _selected(self) -> Band | None:
        """The selected band, or None on a radio that can't say."""
        return None

    @asynccontextmanager
    async def _tuned_band(self) -> AsyncIterator[None]:
        """Has the band Scout tunes selected for the length of the block,
        then selects the one you were on and checks that it reads as it did."""
        if self.tunes is None:
            yield
            return
        await self._return_owed()
        yours = await self._go_to_tuned()
        try:
            yield
        finally:
            if yours is not None:
                await self._give_back(yours)

    async def _go_to_tuned(self) -> Reading | None:
        """Selects the band Scout tunes. Returns what the other band reads if
        it's the one to select afterwards, or None if you were on this one."""
        selected = await self._selected()
        if selected is self.tunes:
            return None
        yours = tuple([await self._read_or_none(what) for what in self.fingerprint])
        owed = Owed(self.tunes.other, unless=yours if selected is None else None)
        try:
            await self._select(self.tunes)
            if selected is not None:
                if await self._selected() is not self.tunes:
                    raise RadioError("it answered, but didn't switch")
                return yours
            if await self._difference(yours) is not None:
                return yours
            owed = Owed(self.tunes)          # it read the same, so you were on this one
            await self._select(self.tunes.other)
            differs = await self._difference(yours)
            await self._select(self.tunes)
            if differs is None:
                # The bands are set alike, so yours could be either. Afterwards the other one
                # is selected: it's still on the frequency you were on, so PTT goes there.
                return yours
            if await self._read_or_none(self.fingerprint[differs]) != yours[differs]:
                raise RadioError("it answered, but didn't switch")
            return None
        except RadioError as e:
            self._owed = owed
            raise RadioError(f"couldn't select the {self.tunes.value} band: check which band you're on ({e})") from e

    async def _give_back(self, yours: Reading) -> None:
        band = self.tunes.other
        try:
            await self._select(band)
            same = await self._selected() in (None, band) and await self._difference(yours) is None
        except RadioError as e:
            self._owed = Owed(band)
            raise RadioError(f"couldn't select the {band.value} band again: check which band you're on ({e})") from e
        if not same:
            raise RadioError(f"the {band.value} band doesn't read as it did before the tune: check it")

    async def _return_owed(self) -> None:
        """Finishes giving your selection back after a link lost in the middle of a tune."""
        if self._owed is None:
            return
        if self._owed.unless is None or await self._difference(self._owed.unless) is not None:
            await self._select(self._owed.band)
        self._owed = None

    async def _difference(self, reading: Reading) -> int | None:
        """The place of the first thing the selected band reads differently from `reading`."""
        for i, (what, value) in enumerate(zip(self.fingerprint, reading)):
            if await self._read_or_none(what) != value:
                return i
        return None

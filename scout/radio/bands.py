"""Tuning the band you aren't talking on, and giving yours back (ISC-31).

On many two-band radios every command acts on the selected band, which is the
one you talk on. So a driver selects the other band, tunes it, and selects
yours again, and for that moment PTT would transmit on the other band. The
steps that keep this safe are the same for every such radio, so they live
here, and each driver supplies only how it selects and reads.

Some radios can't say which band is selected. For those the answer comes from
selecting: selecting the band that's already selected changes nothing, so the
first selection that changes what the radio reads has just left your band.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from enum import Enum
from typing import AsyncIterator, Generic, TypeVar

from scout.radio.driver import RadioError

Band = TypeVar("Band", bound=Enum)
What = TypeVar("What")                # one thing a driver can read from the selected band
Reading = tuple[object, ...]          # what each of `fingerprint` read; None where the radio refused


class SecondBand(Generic[Band, What]):
    """The band-swapping half of a driver. `bands` names the two bands with
    the one to try first last, and `fingerprint` is what tells them apart."""

    bands: tuple[Band, Band]
    fingerprint: tuple[What, ...]
    _owed: tuple[Band | None, Reading] | None = None   # your band, when the link dropped before it was given back

    async def _select(self, band: Band) -> None:
        raise NotImplementedError

    async def _read_or_none(self, what: What) -> object | None:
        raise NotImplementedError

    async def _selected(self) -> Band | None:
        """The selected band, or None on a radio that can't say."""
        return None

    def _partner(self, band: Band) -> Band:
        return self.bands[0] if band is self.bands[1] else self.bands[1]

    async def _read_yours(self) -> Reading:
        return tuple([await self._read_or_none(what) for what in self.fingerprint])

    @asynccontextmanager
    async def _second_band(self, yours: Reading) -> AsyncIterator[None]:
        """Selects the other band for the length of the block, then yours
        again, and checks that yours reads as it did: `yours`."""
        your_band = await self._leave_yours(yours)
        try:
            yield
        finally:
            await self._give_back(your_band, yours)

    async def _return_owed(self) -> None:
        """Finishes giving your band back after a link lost in the middle of a
        tune. Without this, the next tune would take the other band for yours
        and write to the one you talk on."""
        if self._owed is None:
            return
        band, yours = self._owed
        found = await self._reads_as(yours)
        for candidate in () if found else self.bands if band is None else (band,):
            await self._select(candidate)
            found = band is not None or await self._reads_as(yours)
            if found:
                break
        self._owed = None
        if not found:
            raise RadioError("the link dropped during a tune and your band has changed since, "
                             "so it can't be told from the other one: check which band you're on")

    async def _leave_yours(self, yours: Reading) -> Band:
        """Selects the band that isn't yours, and returns yours."""
        your_band = None
        try:
            your_band = await self._selected()
            if your_band is not None:
                other = self._partner(your_band)
                await self._select(other)
                if await self._selected() is other:
                    return your_band
                raise RadioError(f"the radio didn't switch to its {other.name} band")
            for band in reversed(self.bands):
                await self._select(band)
                if not await self._reads_as(yours):
                    return self._partner(band)
        except RadioError as e:
            self._owed = (your_band, yours)
            raise RadioError(f"failed while finding your band, so it may have moved: check it ({e})") from e
        raise RadioError("both bands read the same, so the driver can't tell which one is yours. "
                         f"The {self.bands[0].name} band is now selected: check it")

    async def _give_back(self, band: Band, yours: Reading) -> None:
        try:
            await self._select(band)
            same = await self._selected() in (None, band) and await self._reads_as(yours)
        except RadioError as e:
            self._owed = (band, yours)
            raise RadioError(f"couldn't select your band, {band.name}, again: check which band you're on ({e})") from e
        if not same:
            raise RadioError(f"your band, {band.name}, doesn't read as it did before the tune: check it")

    async def _reads_as(self, reading: Reading) -> bool:
        """Whether the selected band reads like `reading`, stopping at the first difference."""
        for what, value in zip(self.fingerprint, reading):
            if await self._read_or_none(what) != value:
                return False
        return True

"""What Hamlib knows about each radio: the models `rigctl -l` lists, and what
`rigctl -m N -u` says one of them can do. From that come the radio's profile
(ISC-64) and the list of what it lacks for tuning a repeater (ISC-83).

Hamlib can't set D-STAR call signs, so a radio driven through it is an FM
radio here, whatever else it does.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from difflib import get_close_matches
from functools import cached_property
from pathlib import Path

from scout.radio.profile import RadioProfile

US_BANDS_HZ = ((144_000_000, 148_000_000), (222_000_000, 225_000_000), (420_000_000, 450_000_000))
HF_BELOW_HZ = 30_000_000
CIV_MODELS = range(3000, 4000)     # Hamlib numbers a radio by the protocol it speaks: these speak Icom's CI-V
RIGCTL_TIMEOUT_S = 20.0

_LISTED = re.compile(r"\s*(\d+)\s+(\S.*?)\s{2,}(\S.*?)\s{2,}\S+\s+\w+\s+RIG_MODEL_\w+\s*")
_RANGE = re.compile(r"\t(\d+) Hz - (\d+) Hz")
_WIDTH = re.compile(r"(Normal|Narrow): ([\d.]+) (k?)Hz")


class ModelError(Exception):
    """The config's radio model can't be used: it isn't one Hamlib knows, or Hamlib isn't there to ask."""


@dataclass(frozen=True)
class Listed:
    number: int
    maker: str
    name: str

    def __str__(self) -> str:
        return f'"{self.name}" ({self.maker}, {self.number})'


def parse_list(text: str) -> tuple[Listed, ...]:
    """The radios in the output of `rigctl -l`."""
    found = (_LISTED.fullmatch(line) for line in text.splitlines())
    return tuple(Listed(int(m[1]), m[2], m[3]) for m in found if m)


def find(models: tuple[Listed, ...], wanted: str) -> Listed:
    """The radio a config names, by its model name in any case, its maker and
    model name, or its Hamlib number."""
    key = " ".join(wanted.casefold().split())
    named = [m for m in models if key in (m.name.casefold(), f"{m.maker} {m.name}".casefold(), str(m.number))]
    if len(named) == 1:
        return named[0]
    if named:
        raise ModelError(f"more than one radio is called {wanted!r}; use its number: {_some(named)}")
    by_name = {m.name.casefold(): m for m in models}
    close = [m for name, m in by_name.items() if key in name]
    close += [by_name[n] for n in get_close_matches(key, by_name, n=5, cutoff=0.6) if by_name[n] not in close]
    hint = f"Close matches: {_some(close[:5])}" if close else "`rigctl -l` lists every name"
    raise ModelError(f"no radio is called {wanted!r}. {hint}")


def _some(models: list[Listed]) -> str:
    return ", ".join(map(str, models))


@dataclass(frozen=True)
class Capabilities:
    """What one radio can do, from its `rigctl -u` page."""
    number: int
    maker: str
    model: str
    abilities: frozenset[str]          # "set Frequency", "get VFO"...: every "Can ..." line answered Y or E
    get_funcs: frozenset[str]          # TONE, TSQL, CSQL, DUAL_WATCH...
    set_funcs: frozenset[str]
    vfos: frozenset[str]               # VFOA, VFOB, Main, Sub...
    modes: frozenset[str]
    ctcss_tenths: frozenset[int]
    dcs_codes: frozenset[int]          # 23 for code 023
    fm_normal_hz: int                  # FM's passbands; 0 where Hamlib names none
    fm_narrow_hz: int
    transmits: tuple[tuple[int, int, frozenset[str]], ...]   # lowest Hz, highest Hz, modes

    def can(self, what: str) -> bool:
        return what in self.abilities

    @property
    def name(self) -> str:
        return f"{self.maker} {self.model}"

    @property
    def speaks_civ(self) -> bool:
        """Icom's radios, and Xiegu's, which copy them."""
        return self.number in CIV_MODELS

    @property
    def fm_or_fm_narrow(self) -> bool:
        """Whether this is one of Icom's FM radios (IC-2730, ID-4100, ID-31,
        ID-51, ID-52), which have two FM settings, FM and FM-N, and no filters
        to choose. Their two passbands set them apart."""
        return self.speaks_civ and "FMN" not in self.modes and (self.fm_normal_hz, self.fm_narrow_hz) == (12_000, 6_000)

    @property
    def one_band(self) -> bool:
        """Whether the radio has one receiver, so there are no A
        and B to choose from. Hamlib doesn't say, so this is worked out from its 4.7.2 list.
        Main and Sub are always two receivers. A and B are two on Kenwood's
        dual-band mobiles and handhelds, and two settings of one receiver on
        an Icom or on a radio that also covers HF."""
        if not self.can("set VFO"):
            return True
        if {"Main", "Sub"} <= self.vfos:
            return False
        return (self.speaks_civ or not {"VFOA", "VFOB"} <= self.vfos
                or any(lo < HF_BELOW_HZ for lo, _, _ in self.transmits))

    @property
    def sends_dcs(self) -> bool:
        return self.can("set DCS") and "CSQL" in self.set_funcs

    @cached_property
    def profile(self) -> RadioProfile:
        """The US 2 m, 1.25 m and 70 cm parts of what it transmits FM on."""
        merged: list[tuple[int, int]] = []
        for lo, hi in sorted((max(lo, b_lo), min(hi, b_hi)) for lo, hi, modes in self.transmits if "FM" in modes
                             for b_lo, b_hi in US_BANDS_HZ if lo < b_hi and hi > b_lo):
            if merged and lo <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
            else:
                merged.append((lo, hi))
        narrow = "FMN" in self.modes or self.fm_narrow_hz > 0
        return RadioProfile(self.name, tuple(merged), ("FM", "FM-N") if narrow else ("FM",))

    @property
    def lacks(self) -> tuple[str, ...]:
        """What's missing for tuning a repeater, in words for the log; empty when nothing is."""
        needs = (("a way to set its frequency", self.can("set Frequency")),
                 ("a way to read its frequency", self.can("get Frequency")),
                 ("a way to set its mode", self.can("set Mode")),
                 ("a way to set the offset direction", self.can("set Repeater Duplex")),
                 ("a way to set the offset", self.can("set Repeater Offset")),
                 ("a way to set a CTCSS tone", self.can("set CTCSS") and "TONE" in self.set_funcs),
                 ("FM on 2 m, 1.25 m or 70 cm", bool(self.profile.bands_hz)))
        return tuple(what for what, there in needs if not there)


def parse_capabilities(text: str) -> Capabilities:
    """The output of `rigctl -m N -u`."""
    fields: dict[str, str] = {}
    transmits: list[tuple[int, int, frozenset[str]]] = []
    widths = {"Normal": 0, "Narrow": 0}
    in_tx = False
    span: tuple[int, int] | None = None
    for line in text.splitlines():
        key, colon, value = line.partition(":")
        if colon and not line.startswith("\t"):
            fields.setdefault(key, value.strip())
            in_tx = key.startswith("TX ranges #") and "status" not in key
        elif in_tx and (m := _RANGE.fullmatch(line)):
            span = int(m[1]), int(m[2])
        elif in_tx and span and key.strip() == "Mode list":
            transmits.append((*span, frozenset(value.split())))
            span = None
        elif line.startswith("\tFM\t"):
            widths |= {m[1]: round(float(m[2]) * (1000 if m[3] else 1)) for m in _WIDTH.finditer(line)}
    try:
        number, maker, model = int(fields["Caps dump for model"]), fields["Mfg name"], fields["Model name"]
    except (KeyError, ValueError):
        raise ModelError("Hamlib's description of the radio couldn't be read") from None

    def words(key: str) -> frozenset[str]:
        return frozenset(fields.get(key, "").split())

    def numbers(key: str) -> frozenset[float]:
        return frozenset(float(w) for w in fields.get(key, "").split(",")[0].split() if re.fullmatch(r"[\d.]+", w))

    return Capabilities(
        number, maker, model,
        abilities=frozenset(k.removeprefix("Can ") for k, v in fields.items() if k.startswith("Can ") and v in ("Y", "E")),
        get_funcs=words("Get functions"), set_funcs=words("Set functions"), vfos=words("VFO list"),
        modes=words("Mode list"), ctcss_tenths=frozenset(round(hz * 10) for hz in numbers("CTCSS")),
        dcs_codes=frozenset(int(c) for c in numbers("DCS")),
        fm_normal_hz=widths["Normal"], fm_narrow_hz=widths["Narrow"], transmits=tuple(transmits))


def program(hamlib_bin: str, name: str) -> str:
    """The path of one of Hamlib's programs, in hamlib_bin or else on the PATH."""
    own = Path(hamlib_bin).expanduser() / name
    path = str(own) if own.is_file() else shutil.which(name)
    if path is None:
        raise ModelError(f"Hamlib's {name} isn't in {hamlib_bin} or on the PATH. "
                         "Install it with pi/hamlib-setup.sh (docs/radios.md)")
    return path


def look_up(hamlib_bin: str, wanted: str) -> Capabilities:
    """What the radio the config names can do. It runs rigctl twice and waits
    for it, so call it before the event loop starts."""
    rigctl = program(hamlib_bin, "rigctl")
    model = find(parse_list(_run(rigctl, "-l")), wanted)
    return parse_capabilities(_run(rigctl, "-m", str(model.number), "-u"))


def _run(*argv: str) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=RIGCTL_TIMEOUT_S,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ModelError(f"asking Hamlib about the radio failed: {e}") from None
    return done.stdout

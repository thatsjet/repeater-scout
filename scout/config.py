"""Repeater Scout's settings: defaults here, overridden by the operator's own
TOML file (~/.config/repeater-scout/config.toml by default). Every setting
the operator might want to change lives in that one file they own."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BLUETOOTH = re.compile(r"bluetooth:((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})")
DEFAULT_PATH = Path.home() / ".config" / "repeater-scout" / "config.toml"


@dataclass(frozen=True)
class RadioConfig:
    model: str = ""                 # a name or number from Hamlib's `rigctl -l`; empty: no radio, collect mode only
    device: str = ""                # /dev/serial/by-id/usb-..., or bluetooth:AA:BB:CC:DD:EE:FF; empty: collect mode only
    baud: int | None = None         # None: the model's usual rate
    civ_address: int | None = None  # Icom only. None: the model's usual address
    tune_band: str = "Sub"          # or "Main": the band a Tune puts on the repeater, whichever one you're on


@dataclass(frozen=True)
class GpsConfig:
    host: str = "127.0.0.1"
    port: int = 2947
    bench_position: tuple[float, ...] = ()   # [lat, lon] standing in until the GPS's first fix; empty in the truck


@dataclass(frozen=True)
class SdrConfig:
    enabled: bool = True
    rtl_tcp_host: str = "127.0.0.1"
    rtl_tcp_port: int = 1234
    gain_db: float = 44.5           # NOAA 162.550 rose 11 -> 24 dB over the noise from 20.7 dB; no clipping
                                    # (2026-12-14). A window that does clip is blinded, not believed.
    dwell_s: float = 1.0
    threshold_db: float = 10.0


@dataclass(frozen=True)
class ProposerSettings:
    lookahead_km: float = 80.0
    cone_deg: float = 60.0
    hold_s: float = 20.0
    propose_unconfirmed: bool = False


@dataclass(frozen=True)
class CoverageConfig:
    two_m_km: float = 40.0
    seventy_cm_km: float = 30.0
    approximate_extra_km: float = 10.0
    min_silent_dwell_s: float = 300.0


@dataclass(frozen=True)
class PhoneViewConfig:
    enabled: bool = True
    bind: str = "0.0.0.0"
    port: int = 80                  # the service gets permission to bind it; tests use other ports


@dataclass(frozen=True)
class DriveEndConfig:
    parked_min: float = 15.0
    countdown_s: float = 60.0


@dataclass(frozen=True)
class Paths:
    listings_db: str = str(REPO / "data" / "listings.sqlite")
    observations_db: str = str(REPO / "data" / "observations.sqlite")
    map_pmtiles: str = str(REPO / "data" / "map.pmtiles")
    phones: str = str(REPO / "data" / "phones")   # the phones paired to tune from the phone view (scout/pairing.py)
    hamlib_bin: str = str(Path.home() / "hamlib" / "4.7.2" / "bin")   # from pi/hamlib-setup.sh; else the PATH
    whisper_cli: str = str(Path.home() / "whisper.cpp" / "build" / "bin" / "whisper-cli")
    whisper_model: str = str(Path.home() / "whisper.cpp" / "models" / "ggml-tiny.en.bin")


@dataclass(frozen=True)
class Config:
    radio: RadioConfig = field(default_factory=RadioConfig)
    gps: GpsConfig = field(default_factory=GpsConfig)
    sdr: SdrConfig = field(default_factory=SdrConfig)
    proposer: ProposerSettings = field(default_factory=ProposerSettings)
    coverage: CoverageConfig = field(default_factory=CoverageConfig)
    phoneview: PhoneViewConfig = field(default_factory=PhoneViewConfig)
    drive_end: DriveEndConfig = field(default_factory=DriveEndConfig)
    paths: Paths = field(default_factory=Paths)


class ConfigError(Exception):
    pass


def load(path: Path = DEFAULT_PATH) -> Config:
    """The defaults, with the file's values on top. A missing file means all defaults."""
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"{path}: {e}") from None
    cfg = Config()
    for section in fields(Config):
        given = data.pop(section.name, {})
        if not isinstance(given, dict):
            raise ConfigError(f"{path}: [{section.name}] must be a table")
        current = getattr(cfg, section.name)
        if section.name == "radio" and "accept_tunes" in given:
            raise ConfigError(f'{path}: [radio] accept_tunes is now tune_band, with "Sub" for "B" and "Main" for "A"')
        known = {f.name: f.type for f in fields(current)}
        unknown = set(given) - set(known)
        if unknown:
            raise ConfigError(f"{path}: unknown setting(s) in [{section.name}]: {', '.join(sorted(unknown))}")
        cfg = replace(cfg, **{section.name: replace(current, **given)})
    if data:
        raise ConfigError(f"{path}: unknown section(s): {', '.join(sorted(data))}")
    bench = cfg.gps.bench_position
    if bench:
        if (len(bench) != 2 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in bench)
                or not (-90 <= bench[0] <= 90 and -180 <= bench[1] <= 180)):
            raise ConfigError(f"{path}: [gps] bench_position must be [latitude, longitude], such as [40.0, -105.0]")
        cfg = replace(cfg, gps=replace(cfg.gps, bench_position=(float(bench[0]), float(bench[1]))))
    if isinstance(cfg.radio.model, int) and not isinstance(cfg.radio.model, bool):
        cfg = replace(cfg, radio=replace(cfg.radio, model=str(cfg.radio.model)))   # a Hamlib number without quotes
    if problem := _radio_problem(cfg.radio):
        raise ConfigError(f"{path}: [radio] {problem}")
    return replace(cfg, radio=replace(cfg.radio, tune_band=cfg.radio.tune_band.capitalize()))


def _radio_problem(radio: RadioConfig) -> str | None:
    """What's wrong with the radio's settings, as far as the file alone tells.
    Whether the model exists is up to scout.radio.choose."""
    def whole(value: object) -> bool:
        return value is None or isinstance(value, int) and not isinstance(value, bool)

    if not isinstance(radio.model, str) or (radio.device and not radio.model.strip()):
        return "model must name the radio on device: its name or number in Hamlib's list, `rigctl -l`"
    if not isinstance(radio.device, str) or (
            radio.device.startswith("bluetooth:") and not BLUETOOTH.fullmatch(radio.device)):
        return f'device must be a serial path or "bluetooth:AA:BB:CC:DD:EE:FF", not {radio.device!r}'
    if not whole(radio.baud) or (radio.baud is not None and radio.baud <= 0):
        return f"baud must be a speed such as 19200, not {radio.baud!r}"
    if not whole(radio.civ_address) or not (radio.civ_address is None or 0x01 <= radio.civ_address <= 0xDF):
        return f"civ_address must be 0x01 to 0xDF, not {radio.civ_address!r}"
    if not isinstance(radio.tune_band, str) or radio.tune_band.capitalize() not in ("Main", "Sub"):
        return (f'tune_band must be "Sub" or "Main", the band a Tune puts on the repeater, not {radio.tune_band!r}. '
                'Use "Sub" where it said "B", and "Main" where it said "A"')
    return None

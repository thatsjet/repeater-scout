"""Repeater Scout's settings: defaults here, overridden by the operator's own
TOML file (~/.config/repeater-scout/config.toml by default). Every setting
the operator might want to change lives in that one file they own."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_PATH = Path.home() / ".config" / "repeater-scout" / "config.toml"


@dataclass(frozen=True)
class RadioConfig:
    profile: str = "id-5100a"
    civ_device: str = ""            # e.g. /dev/serial/by-id/usb-...; empty means collect mode only
    civ_address: int = 0x8C
    civ_baud: int = 19200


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
                                    # (2026-12-14). A window that does clip is blinded, not believed (ISC-56).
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
class HeadUnitConfig:
    device: str = ""                # empty: the first /dev/serial/by-id/ entry naming a Pico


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
    pair_code: str = str(REPO / "data" / "pair_code")   # the phone view's tuning code (scout/pairing.py)
    whisper_cli: str = str(Path.home() / "whisper.cpp" / "build" / "bin" / "whisper-cli")
    whisper_model: str = str(Path.home() / "whisper.cpp" / "models" / "ggml-tiny.en.bin")


@dataclass(frozen=True)
class Config:
    radio: RadioConfig = field(default_factory=RadioConfig)
    gps: GpsConfig = field(default_factory=GpsConfig)
    sdr: SdrConfig = field(default_factory=SdrConfig)
    proposer: ProposerSettings = field(default_factory=ProposerSettings)
    coverage: CoverageConfig = field(default_factory=CoverageConfig)
    headunit: HeadUnitConfig = field(default_factory=HeadUnitConfig)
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
    from scout.radio.profile import PROFILES
    if cfg.radio.profile not in PROFILES:
        raise ConfigError(f"{path}: [radio] profile {cfg.radio.profile!r} isn't one of {', '.join(sorted(PROFILES))}")
    return cfg

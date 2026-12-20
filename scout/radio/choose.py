"""From the config's [radio] section to the radio Scout works with: its profile,
and its driver when there's one to connect to. The one place that knows which
drivers exist (ISC-67)."""

from __future__ import annotations

from scout.config import BLUETOOTH, Config, ConfigError
from scout.radio.driver import RadioDriver, Tunes
from scout.radio.id5100 import ID5100Driver
from scout.radio.profile import ID_5100A, RadioProfile

OWN_DRIVER = "id-5100a"


def radio(cfg: Config) -> tuple[RadioProfile, RadioDriver | None]:
    """The configured radio's profile, which decides what's proposed even with
    no radio connected (ISC-64), and its driver. The driver is None in collect
    mode, when no device is set. Raises ConfigError."""
    r = cfg.radio
    if r.model.casefold() != OWN_DRIVER:
        raise ConfigError(f"[radio] model {r.model!r} isn't {OWN_DRIVER}")
    if BLUETOOTH.fullmatch(r.device):
        raise ConfigError("[radio] the ID-5100A's driver needs the CI-V cable's serial path, not Bluetooth")
    if not r.device:
        return ID_5100A, None
    try:
        return ID_5100A, ID5100Driver(r.device, tunes=Tunes(r.accept_tunes), **{
            k: v for k, v in (("baud", r.baud), ("address", r.civ_address)) if v is not None})
    except ValueError as e:
        raise ConfigError(f"[radio] {e}") from None

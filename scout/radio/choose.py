"""From the config's [radio] section to the radio Scout works with: its profile,
and its driver when there's one to connect to. The one place that knows which
drivers exist (ISC-67)."""

from __future__ import annotations

import logging

from scout.config import BLUETOOTH, Config, ConfigError
from scout.radio import models
from scout.radio.bluetooth import BluetoothLink, Rfcomm
from scout.radio.driver import RadioDriver, Tunes
from scout.radio.hamlib import HamlibDriver
from scout.radio.id5100 import ID5100Driver
from scout.radio.profile import ID_5100A, RadioProfile

log = logging.getLogger(__name__)
OWN_DRIVER = "id-5100a"
HAS_OWN_DRIVER = {"ID-5100"}       # by Hamlib's names


def radio(cfg: Config) -> tuple[RadioProfile, RadioDriver | None]:
    """The configured radio's profile, which decides what's proposed even with
    no radio connected (ISC-64), and its driver. The driver is None in collect
    mode: no device is set, or the radio can't be tuned. Raises ConfigError.
    Asks Hamlib and waits for it, so call it before the event loop starts."""
    r = cfg.radio
    tunes = Tunes(r.accept_tunes)
    bluetooth = BLUETOOTH.fullmatch(r.device)
    if r.model.casefold() == OWN_DRIVER:
        if bluetooth:
            raise ConfigError("[radio] the ID-5100A's driver needs the CI-V cable's serial path, not Bluetooth")
        if not r.device:
            return ID_5100A, None
        try:
            return ID_5100A, ID5100Driver(r.device, tunes=tunes, **{
                k: v for k, v in (("baud", r.baud), ("address", r.civ_address)) if v is not None})
        except ValueError as e:
            raise ConfigError(f"[radio] {e}") from None
    try:
        about = models.look_up(cfg.paths.hamlib_bin, r.model)
        rigctld = models.program(cfg.paths.hamlib_bin, "rigctld")
    except models.ModelError as e:
        raise ConfigError(f"[radio] model: {e}") from None
    if about.model in HAS_OWN_DRIVER:
        # Through Hamlib 4.7.2, reading its frequency moves MAIN, and selecting a band turns Dualwatch off.
        raise ConfigError(f'[radio] the {about.name} has a driver of its own: set model = "{OWN_DRIVER}"')
    if r.civ_address is not None and not about.speaks_civ:
        raise ConfigError(f"[radio] civ_address is for Icom radios, and the {about.name} isn't one")
    if about.lacks:
        log.warning("the %s isn't supported: Hamlib gives it no way to be tuned to a repeater. It lacks %s. Scout runs "
                    "in collect mode, and you tune by hand.", about.name, "; ".join(about.lacks))
        return about.profile, None
    if not r.device:
        return about.profile, None
    device = BluetoothLink(Rfcomm(bluetooth[1].upper()), civ_radio=about.speaks_civ) if bluetooth else r.device
    return about.profile, HamlibDriver(about, rigctld, device, tunes, r.baud, r.civ_address)

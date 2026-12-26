"""From the config's [radio] section to the radio Scout works with: its profile,
and its driver when there's one to connect to."""

from __future__ import annotations

import logging

from scout.config import BLUETOOTH, Config, ConfigError
from scout.radio import models
from scout.radio.bluetooth import BluetoothLink, Rfcomm
from scout.radio.driver import RadioDriver
from scout.radio.hamlib import HamlibDriver
from scout.radio.profile import ANY_FM, RadioProfile

log = logging.getLogger(__name__)
# Radios Hamlib knows but Scout refuses, by Hamlib's model name, with why and what to set instead.
REFUSED = {"ID-5100": "through Hamlib 4.7.2, setting its frequency selects the other band and back, and can "
                      "leave you on the other band. Set model = \"ID-4100\" and civ_address = 0x8C instead: that "
                      "tunes it and never selects a band"}


def radio(cfg: Config) -> tuple[RadioProfile, RadioDriver | None]:
    """The configured radio's profile, which decides what's proposed even with
    no radio connected, and its driver. The driver is None in collect
    mode: no device is set, or the radio can't be tuned. With no model named,
    the profile is any FM radio's. Raises ConfigError. Asks Hamlib and waits
    for it, so call it before the event loop starts."""
    r = cfg.radio
    if not r.model:
        return ANY_FM, None
    bluetooth = BLUETOOTH.fullmatch(r.device)
    try:
        about = models.look_up(cfg.paths.hamlib_bin, r.model)
        rigctld = models.program(cfg.paths.hamlib_bin, "rigctld")
    except models.ModelError as e:
        raise ConfigError(f"[radio] model: {e}") from None
    if about.model in REFUSED:
        raise ConfigError(f"[radio] the {about.name} can't be used by that name: {REFUSED[about.model]}")
    if r.civ_address is not None and not about.speaks_civ:
        raise ConfigError(f"[radio] civ_address is for Icom radios, and the {about.name} isn't one")
    if about.lacks:
        log.warning("the %s isn't supported: Hamlib gives it no way to be tuned to a repeater. It lacks %s. Scout runs "
                    "in collect mode, and you tune by hand.", about.name, "; ".join(about.lacks))
        return about.profile, None
    if not r.device:
        return about.profile, None
    device = BluetoothLink(Rfcomm(bluetooth[1].upper()), civ_radio=about.speaks_civ) if bluetooth else r.device
    return about.profile, HamlibDriver(about, rigctld, device, r.baud, r.civ_address)

"""The phone view (ISC-60, ISC-61, ISC-78): a web page the Pi serves over its
open `scout` hotspot, showing an offline map of where the truck is, which way
it's heading, and the target repeaters ahead. See docs/phoneview.md."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from scout.pairing import Pairing, load_or_create
from scout.phoneview.server import PhoneViewServer

log = logging.getLogger(__name__)


def attach(scout) -> PhoneViewServer | None:
    """Starts the phone view for the daemon (scout/daemon.py) on its own thread,
    serving the state in scout.latest on the [phoneview] bind address and port.
    The daemon swaps scout.latest for a new immutable Output each step, so the
    server reads it without a lock. Returns None, after logging why, when it
    can't listen: the scout runs the same without a phone view (ISC-62)."""
    cfg = scout.cfg

    def current():
        out = scout.latest
        return None if out is None else out.state

    try:
        pairing = Pairing(load_or_create(Path(cfg.paths.pair_code)))
    except OSError as e:
        log.warning("no pairing code at %s (%s): the phone view can't tune", cfg.paths.pair_code, e)
        pairing = None
    try:
        server = PhoneViewServer(current, cfg.phoneview.bind, cfg.phoneview.port,
                                 map_path=Path(cfg.paths.map_pmtiles),
                                 tuner=getattr(scout, "request_tune", None), pairing=pairing)
    except OSError as e:
        log.warning("phone view can't listen on %s:%d (%s); running without it",
                    cfg.phoneview.bind, cfg.phoneview.port, e)
        return None
    threading.Thread(target=server.serve_forever, name="phoneview", daemon=True).start()
    return server

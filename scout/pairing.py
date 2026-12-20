"""Pairing (ISC-78): the code a phone needs before the phone view will tune the radio.

The hotspot is open, so anyone who joins can look; only a phone that knows the
code can tune. The code is made once, six digits, and kept on the Pi in
data/pair_code, never in the repo. The head unit shows it, and so does:

  python3 -m scout.pairing

Five wrong codes within ten minutes lock tuning for ten minutes, so nobody on
the hotspot can guess it.
"""

from __future__ import annotations

import hmac
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

WRONG_TRIES = 5
LOCK_S = 600.0


def load_or_create(path: Path) -> str:
    """The code kept at path, made the first time it's needed."""
    if path.exists():
        code = path.read_text().strip()
        if len(code) == 6 and code.isdigit():
            return code
    code = f"{secrets.randbelow(10 ** 6):06d}"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(code + "\n")
    os.replace(part, path)
    return code


class Pairing:
    """Checks a code a phone offers. Safe to call from the phone view's threads."""

    def __init__(self, code: str, clock: Callable[[], float] = time.monotonic):
        self._code = code.encode()
        self._clock = clock
        self._wrong: list[float] = []
        self._locked_until = 0.0
        self._lock = threading.Lock()

    def check(self, offered: str | None) -> str:
        """"ok", "wrong", or "locked" (then even the right code is refused)."""
        now = self._clock()
        with self._lock:
            if now < self._locked_until:
                return "locked"
            if offered is not None and hmac.compare_digest(offered.encode(), self._code):
                self._wrong.clear()
                return "ok"
            self._wrong = [t for t in self._wrong if now - t < LOCK_S] + [now]
            if len(self._wrong) >= WRONG_TRIES:
                self._locked_until, self._wrong = now + LOCK_S, []
            return "wrong"

    def locked_for(self) -> float:
        """Seconds until tuning unlocks; 0 when it isn't locked."""
        return max(0.0, self._locked_until - self._clock())


def main() -> int:
    from scout import config
    print(load_or_create(Path(config.load().paths.pair_code)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

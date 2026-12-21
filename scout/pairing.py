"""Pairing: which phones may tune the radio from the phone view.

The hotspot is open, so anyone who joins can look; only a paired phone can
tune. Each phone pairs once, with a code made for it on the Pi:

  python3 -m scout.pairing new NAME      a code for one phone, good once, for 10 minutes
  python3 -m scout.pairing list          the paired phones, and codes not used yet
  python3 -m scout.pairing remove NAME   that phone can't tune any more

A phone that gives its code gets a key of its own, which it sends with every
tune. The Pi keeps one file per phone in data/phones, never in the repo, holding
only a hash of the key. Removing a phone deletes its file, so its next tune is
refused. Five wrong codes within ten minutes lock pairing for ten minutes;
phones already paired still tune.

The hotspot has no password and the page is plain HTTP, so a phone's key
crosses the air with every tune. Someone nearby who captures it can tune until
that phone is removed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Literal

log = logging.getLogger(__name__)

OFFER_S = 600.0
WRONG_TRIES = 5
LOCK_S = 600.0
MAX_NAME = 40
_CODE = re.compile(r"\d{6}")


@dataclass(frozen=True)
class Paired:
    """A phone that just gave its code: its name, and the key it keeps."""
    name: str
    key: str


@dataclass(frozen=True)
class Phone:
    name: str
    paired: str        # the Pi's date when it paired; the Pi has no clock battery, so it can be off
    key_sha256: str
    path: Path


class Phones:
    """The phones folder. The daemon's phone view pairs phones and checks keys,
    from its threads; `python3 -m scout.pairing` makes codes and removes phones,
    from its own process. Each code and each phone is a file of its own, made or
    taken whole, so neither side ever rewrites what the other reads."""

    def __init__(self, folder: Path, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time):
        self.folder = Path(folder)
        self._offers = self.folder / "offers"     # one file per code, named for it, holding the phone's name
        self._clock = clock
        self._wall = wall                         # the codes' 10 minutes, from their files' times
        self._mutex = threading.Lock()
        self._wrong: list[float] = []
        self._locked_until = 0.0

    # From the phone view.

    def pair(self, code: str | None) -> Paired | Literal["wrong", "locked"]:
        """Trades a code for a new phone's key. A code works once, within 10 minutes."""
        now = self._clock()
        with self._mutex:
            if now < self._locked_until:
                return "locked"
            name = self._take(code) if code is not None and _CODE.fullmatch(code) else None
            if name is None:
                self._wrong = [t for t in self._wrong if now - t < LOCK_S] + [now]
                if len(self._wrong) >= WRONG_TRIES:
                    self._locked_until, self._wrong = now + LOCK_S, []
                return "wrong"
            self._wrong.clear()
        key = secrets.token_urlsafe(32)
        path = self.folder / f"{secrets.token_hex(8)}.json"
        part = path.with_suffix(".part")
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"name": name, "paired": date.today().isoformat(), "key_sha256": _hash(key)}, f)
        os.replace(part, path)
        return Paired(name, key)

    def knows(self, key: str | None) -> bool:
        """Whether a paired phone holds this key."""
        if not key:
            return False
        digest = _hash(key)
        return any(hmac.compare_digest(digest, phone.key_sha256) for phone in self.phones())

    def locked_for(self) -> float:
        """Seconds until pairing unlocks; 0 when it isn't locked."""
        return max(0.0, self._locked_until - self._clock())

    # From the command line.

    def offer(self, name: str) -> str:
        """A new code for the phone to be called name. A code still waiting for that name stops working."""
        name = " ".join(name.split())
        if not 0 < len(name) <= MAX_NAME or not name.isprintable():
            raise ValueError(f"A phone's name is 1 to {MAX_NAME} letters, digits, spaces or marks.")
        if self._find(name):
            raise ValueError(f"{name} is already paired. To pair it again, remove it first: "
                             f"python3 -m scout.pairing remove {name}")
        self._offers.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.folder, 0o700)
        self._drop_codes(name)
        while True:
            code = f"{secrets.randbelow(10 ** 6):06d}"
            try:
                fd = os.open(self._offers / code, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w") as f:
                f.write(name)
            return code

    def phones(self) -> list[Phone]:
        """The paired phones, oldest first. A file that can't be read pairs nothing."""
        found = []
        for path in sorted(self.folder.glob("*.json"), key=_mtime):
            try:
                data = json.loads(path.read_text())
                found.append(Phone(str(data["name"]), str(data["paired"]), str(data["key_sha256"]), path))
            except (OSError, ValueError, KeyError, TypeError) as e:
                log.warning("phone file %s can't be read (%s): that phone can't tune", path, e)
        return found

    def waiting(self) -> list[tuple[str, str, float]]:
        """Codes not used yet, as (code, name, seconds left). Expired ones are deleted."""
        found = []
        for path in sorted(self._offers.glob("[0-9]" * 6), key=_mtime):
            try:
                age = self._wall() - path.stat().st_mtime
                name = path.read_text()
            except FileNotFoundError:
                continue
            if _fresh(age):
                found.append((path.name, name, OFFER_S - age))
            else:
                path.unlink(missing_ok=True)
        return found

    def remove(self, name: str) -> bool:
        """Unpairs the phone called name, and drops any code waiting for it. Whether there was either."""
        name = " ".join(name.split())
        if phone := self._find(name):
            phone.path.unlink(missing_ok=True)
        return self._drop_codes(name) or phone is not None

    def _drop_codes(self, name: str) -> bool:
        """Deletes the codes waiting for the phone called name. Whether there were any."""
        waiting = [code for code, for_name, _ in self.waiting() if for_name.casefold() == name.casefold()]
        for code in waiting:
            (self._offers / code).unlink(missing_ok=True)
        return bool(waiting)

    def _find(self, name: str) -> Phone | None:
        return next((p for p in self.phones() if p.name.casefold() == name.casefold()), None)

    def _take(self, code: str) -> str | None:
        """The name a waiting code was made for, deleting the code so it can't be used again."""
        path = self._offers / code
        try:
            age = self._wall() - path.stat().st_mtime
            name = path.read_text()
            path.unlink()
        except FileNotFoundError:
            return None
        return name if _fresh(age) else None


def _fresh(age: float) -> bool:
    """Whether a code this old still works. One from the future does not: the Pi's clock can go back."""
    return 0 <= age < OFFER_S


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return 0.0


USAGE = """\
usage: python3 -m scout.pairing new NAME      a code for one phone, good once, for 10 minutes
       python3 -m scout.pairing list          the paired phones, and codes not used yet
       python3 -m scout.pairing remove NAME   that phone can't tune any more"""


def main(argv: list[str] | None = None, phones: Phones | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if phones is None:
        from scout import config
        phones = Phones(Path(config.load().paths.phones))
    match args:
        case ["new", *words] if words:
            try:
                code = phones.offer(" ".join(words))
            except ValueError as e:
                print(e, file=sys.stderr)
                return 1
            print(f"{code}\nOn the phone, press Tune and enter this code within {OFFER_S / 60:.0f} minutes. "
                  "It works once.")
        case ["list"]:
            paired, waiting = phones.phones(), phones.waiting()
            print("Paired phones:" if paired else "No phones are paired.")
            for p in paired:
                print(f"  {p.name}, paired {p.paired}")
            if waiting:
                print("Codes not used yet:")
                for _, name, left in waiting:
                    print(f"  {name}, {max(1, round(left / 60))} min left")
        case ["remove", *words] if words:
            name = " ".join(words)
            if not phones.remove(name):
                print(f"No phone called {name} is paired.", file=sys.stderr)
                return 1
            print(f"{name} can't tune any more.")
        case _:
            print(USAGE, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

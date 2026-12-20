"""One run of Hamlib's rigctld, and the few commands Scout may send it.

rigctld takes any line of text, and what it doesn't know it can misread: one
unknown word came back as "send Morse code". So everything sent is a Command
below with checked arguments. None of them keys the transmitter, sends Morse,
DTMF or a voice memory, switches the radio off, or passes raw bytes through
(ISC-30).

A rigctld whose radio is gone neither exits nor answers. So every command has
a time limit, and after a miss this run is finished: the late answer would be
taken for the next command's. The driver closes it and starts another.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
from enum import Enum

from scout.radio.driver import NoReply, RadioError, Rejected

START_TIMEOUT_S = 8.0     # opening a radio that doesn't answer can take Hamlib several seconds
STOP_TIMEOUT_S = 2.0

log = logging.getLogger(__name__)
_ARGUMENT = re.compile(r"[A-Za-z0-9_]+|[+-]")
_RPRT = re.compile(r"RPRT (-?\d+)")
_NO_ANSWER = {-5: "the radio didn't answer", -6: "the link to the radio failed"}
_REFUSED = {-1: "invalid for this radio", -4: "not something Hamlib can do on this radio",
            -9: "refused by the radio", -11: "not something this radio has"}
_ABSENT = (-4, -11)


class Command(Enum):
    """What goes on the wire, and the name rigctld answers with."""
    SET_CACHE = "\\set_cache", "set_cache"     # how long Hamlib may answer from memory, in ms
    GET_FREQ = "f", "get_freq"
    SET_FREQ = "F", "set_freq"
    GET_MODE = "m", "get_mode"
    SET_MODE = "M", "set_mode"
    GET_VFO = "v", "get_vfo"
    SET_VFO = "V", "set_vfo"
    GET_SHIFT = "r", "get_rptr_shift"
    SET_SHIFT = "R", "set_rptr_shift"
    GET_OFFSET = "o", "get_rptr_offs"
    SET_OFFSET = "O", "set_rptr_offs"
    GET_CTCSS = "c", "get_ctcss_tone"
    SET_CTCSS = "C", "set_ctcss_tone"
    GET_DCS = "d", "get_dcs_code"
    SET_DCS = "D", "set_dcs_code"
    GET_FUNC = "u", "get_func"
    SET_FUNC = "U", "set_func"
    GET_PTT = "t", "get_ptt"
    GET_SQUELCH = "\\get_dcd", "get_dcd"


class NotThere(Rejected):
    """The radio, or Hamlib's support for it, doesn't have this at all."""


class Rigctld:
    """A running rigctld and the connection to it. One command at a time."""

    def __init__(self, process: asyncio.subprocess.Process):
        self._process = process
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._in_step = True      # False once an answer went missing

    @classmethod
    async def start(cls, program: str, *options: str, timeout: float = START_TIMEOUT_S) -> Rigctld:
        """Starts rigctld with its model and radio options, on a free port of
        this machine only, and connects to it. Raises NoReply if it won't."""
        port = _free_port()
        argv = (program, *options, "-T", "127.0.0.1", "-t", str(port))
        log.debug("starting %s", " ".join(argv))
        nowhere = asyncio.subprocess.DEVNULL
        self = cls(await asyncio.create_subprocess_exec(*argv, stdin=nowhere, stdout=nowhere, stderr=nowhere))
        try:
            async with asyncio.timeout(timeout):
                while self._writer is None:
                    if self._process.returncode is not None:
                        raise NoReply(f"rigctld stopped at once, with exit code {self._process.returncode}")
                    try:
                        self._reader, self._writer = await asyncio.open_connection("127.0.0.1", port)
                    except ConnectionError:
                        await asyncio.sleep(0.05)
        except TimeoutError:
            await self.close()
            raise NoReply(f"rigctld didn't start within {timeout:g} s") from None
        except BaseException:
            await self.close()
            raise
        return self

    async def ask(self, command: Command, *arguments: str | int, timeout: float) -> tuple[str, ...]:
        """Sends one command and returns the values in its answer. Raises
        NotThere or Rejected when the radio won't, and NoReply when nothing
        answers in time, after which this rigctld must be closed."""
        words = [str(a) for a in arguments]
        if not all(_ARGUMENT.fullmatch(w) for w in words):
            raise ValueError(f"not an argument for rigctld: {words}")
        if not self._in_step:
            raise NoReply("rigctld missed an answer and has to be started again")
        wire, name = command.value
        said = " ".join((name, *words))
        self._in_step = False
        try:
            async with asyncio.timeout(timeout):
                self._writer.write(f"+{' '.join((wire, *words))}\n".encode("ascii"))
                await self._writer.drain()
                lines = []
                while not (done := _RPRT.fullmatch(line := await self._line())):
                    lines.append(line)
        except TimeoutError:
            raise NoReply(f"no answer to {said} within {timeout:g} s") from None
        except OSError as e:
            raise NoReply(f"rigctld's connection failed: {e}") from e
        code = int(done[1])
        log.debug("%s: %s, %d", said, lines[1:], code)
        if code in _NO_ANSWER:
            raise NoReply(f"{said}: {_NO_ANSWER[code]}")
        if not lines or lines[0].split(":")[0] != name:
            raise NoReply(f"rigctld answered {said} with {lines[:1]}")
        self._in_step = True
        if code in _REFUSED:
            raise (NotThere if code in _ABSENT else Rejected)(f"{said}: {_REFUSED[code]}")
        if code != 0:
            raise RadioError(f"{said}: Hamlib error {code}")
        return tuple(line.split(": ", 1)[-1] for line in lines[1:])

    async def _line(self) -> str:
        raw = await self._reader.readline()
        if not raw.endswith(b"\n"):
            raise ConnectionResetError("rigctld closed it")
        return raw.decode("ascii", "replace").strip()

    async def close(self) -> None:
        """Stops the process, by force if it hangs, and waits until it's gone,
        so the serial port is free for the next one."""
        if self._writer is not None:
            self._writer.close()
        for stop in (self._process.terminate, self._process.kill):
            if self._process.returncode is not None:
                return
            try:
                stop()
                await asyncio.wait_for(self._process.wait(), STOP_TIMEOUT_S)
            except (ProcessLookupError, TimeoutError):
                pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

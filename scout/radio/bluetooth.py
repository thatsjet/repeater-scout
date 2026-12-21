"""A radio on Bluetooth: one serial link, held for the whole session, and
offered to Hamlib as a TCP port on this machine.

rigctld is started again whenever it misses an answer, and a radio's Bluetooth
serial service can jam after many quick connections: it then refuses every one
until the radio is restarted. So this module holds the link while rigctld comes and goes,
and waits longer after each failed try.

For an Icom, or another maker's radio that speaks CI-V, it also reads every
frame on the way to the radio and passes only those on an allowed list. A CI-V
frame is FE FE, the address it goes to, the address it comes from, a command,
an optional subcommand and data, then FD; the radio answers FA for no good.
Anything else gets the radio's own "no good" from here, so no mistake in Scout
or in Hamlib can key the transmitter. Other radios' bytes pass unread, and the
fixed commands of scout/radio/rigctld.py are the guard.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import re
import socket
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

RETRY_S = (2.0, 4.0, 8.0)      # between connection tries; the last one repeats
STEADY_S = 30.0                # a link that lasted this long starts the waits over
CONNECT_TIMEOUT_S = 12.0
SDP_TIMEOUT_S = 15.0
LONGEST_FRAME = 256

# CI-V commands that may reach the radio, with any data.
CIV_ALLOWED = (b"\x03",          # read the frequency
               b"\x04",          # read the mode
               b"\x05",          # set the frequency
               b"\x06",          # set the mode
               b"\x0c",          # read the offset
               b"\x0d",          # set the offset
               b"\x0f",          # duplex
               b"\x16\x42",      # tone
               b"\x16\x43",      # tone squelch
               b"\x16\x4b",      # DCS
               b"\x16\x5d",      # tone setting
               b"\x19\x00",      # read the radio's ID
               b"\x1b\x00",      # tone frequency
               b"\x1b\x01",      # tone squelch frequency
               b"\x1b\x02",      # DCS code
               b"\x25\x00",      # the selected band's frequency, on newer radios
               b"\x26\x00")      # the selected band's mode
# CI-V commands that may reach the radio exactly as they are. With data, 1C 00
# keys the transmitter and 16 59 changes what the radio shows; 07 B0 and 07 A0
# would swap or copy the bands. 25 01 and 26 01 write the band that isn't selected.
CIV_ALLOWED_ALONE = frozenset((b"\x07", b"\x07\x00", b"\x07\x01", b"\x07\xd0", b"\x07\xd1",   # VFO mode, select a band
                               b"\x15\x01",      # read the squelch
                               b"\x16\x59",      # read Dualwatch
                               b"\x25\x01", b"\x26\x01",   # read the other band's frequency and mode
                               b"\x1c\x00"))     # read whether it's transmitting

PREAMBLE = b"\xfe\xfe"
END = b"\xfd"
NG = b"\xfa"

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Frame:
    to: int
    sender: int
    payload: bytes   # command, subcommand and data

    def encode(self) -> bytes:
        return PREAMBLE + bytes((self.to, self.sender)) + self.payload + END


def decode(chunk: bytes) -> Frame | None:
    """The frame that ends chunk, or None if chunk doesn't end in a whole
    frame. Bytes before the last preamble, such as extra FE bytes or noise
    after a collision, are skipped."""
    start = chunk.rfind(PREAMBLE)
    if start < 0 or not chunk.endswith(END) or len(chunk) - start < 6:
        return None
    return Frame(chunk[start + 2], chunk[start + 3], chunk[start + 4:-1])


def civ_allowed(payload: bytes) -> bool:
    return payload in CIV_ALLOWED_ALONE or payload.startswith(CIV_ALLOWED)


class Rfcomm:
    """Opens a Bluetooth radio's serial service. It needs Linux, and a radio
    already paired (docs/radios.md)."""

    def __init__(self, address: str):
        self.address = address
        self._channel: int | None = None

    async def __call__(self) -> socket.socket:
        """A connected, non-blocking socket. Raises OSError."""
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise OSError("this computer's Python has no Bluetooth")
        if self._channel is None:
            self._channel = await self._find_channel()
        sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        try:
            sock.setblocking(False)
            async with asyncio.timeout(CONNECT_TIMEOUT_S):
                await asyncio.get_running_loop().sock_connect(sock, (self.address, self._channel))
        except BaseException as e:
            sock.close()
            if isinstance(e, ConnectionRefusedError):
                self._channel = None      # the service may have moved: look it up again
            raise
        return sock

    async def _find_channel(self) -> int:
        """Asks the radio which channel its Serial Port service is on."""
        process = await asyncio.create_subprocess_exec(
            "sdptool", "search", "--bdaddr", self.address, "SP",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(SDP_TIMEOUT_S):
                said, _ = await process.communicate()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        channel = re.search(rb"Channel: (\d+)", said)
        if channel is None:
            raise OSError(errno.EHOSTUNREACH, "the radio isn't offering a serial service. Is it on, paired, and is "
                                              "its Bluetooth on?")
        return int(channel[1])


class BluetoothLink:
    """The held link, and the go-between that offers it to one rigctld at a time."""

    def __init__(self, connect: Callable[[], Awaitable[socket.socket]], civ_radio: bool,
                 retry_s: tuple[float, ...] = RETRY_S, steady_s: float = STEADY_S):
        self._connect = connect
        self._civ_radio = civ_radio
        self._retry_s, self._steady_s = retry_s, steady_s
        self._radio: socket.socket | None = None
        self._up = asyncio.Event()
        self._server: asyncio.Server | None = None
        self._holding: asyncio.Task | None = None
        self._client: asyncio.StreamWriter | None = None
        self._blocked: set[bytes] = set()

    @property
    def up(self) -> bool:
        return self._up.is_set()

    async def address_for_hamlib(self) -> str:
        """Where rigctld finds the radio. Waits until the link is up."""
        if self._server is None:
            self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
            self._holding = asyncio.create_task(self._hold(), name="Bluetooth link")
        await self._up.wait()
        return "127.0.0.1:%d" % self._server.sockets[0].getsockname()[1]

    async def close(self) -> None:
        if self._holding is not None:
            self._holding.cancel()
            await asyncio.gather(self._holding, return_exceptions=True)
        if self._server is not None:
            self._server.close()
        self._drop_client()

    async def _hold(self) -> None:
        """Keeps the one link open: connects, reads until it drops, waits, and connects again."""
        told = None
        tries = 0
        while True:
            try:
                self._radio = await self._connect()
            except OSError as e:
                if str(e) != told:
                    log.info("the radio's Bluetooth link isn't open yet: %s", str(e) or "no answer in time")
                    told = str(e)
            else:
                log.info("the radio's Bluetooth link is open")
                told = None
                opened = time.monotonic()
                self._up.set()
                try:
                    await self._from_radio()
                finally:
                    self._up.clear()
                    self._radio.close()
                    self._radio = None
                    self._drop_client()
                log.info("the radio's Bluetooth link dropped")
                if time.monotonic() - opened >= self._steady_s:
                    tries = 0
            await asyncio.sleep(self._retry_s[min(tries, len(self._retry_s) - 1)])
            tries += 1

    async def _from_radio(self) -> None:
        """Passes the radio's bytes to rigctld, until the link drops."""
        loop = asyncio.get_running_loop()
        while True:
            try:
                chunk = await loop.sock_recv(self._radio, 1024)
            except OSError as e:
                log.debug("reading from the radio failed: %s", e)
                return
            if not chunk:
                return
            if self._client is not None:
                self._client.write(chunk)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One rigctld. A new one takes over from the last: that one is being shut down."""
        self._drop_client()
        self._client = writer
        waiting = bytearray()
        try:
            while chunk := await reader.read(1024):
                if not self._civ_radio:
                    await self._to_radio(chunk)
                    continue
                waiting += chunk
                while (end := waiting.find(END)) >= 0:
                    frame = decode(bytes(waiting[:end + 1]))
                    del waiting[:end + 1]
                    if frame is not None:
                        await self._pass_or_refuse(frame, writer)
                del waiting[:-LONGEST_FRAME]
        except OSError as e:
            log.debug("passing bytes to the radio failed: %s", e)
        finally:
            if self._client is writer:
                self._client = None
            writer.close()

    async def _pass_or_refuse(self, frame: Frame, writer: asyncio.StreamWriter) -> None:
        if civ_allowed(frame.payload):
            await self._to_radio(frame.encode())
            return
        if frame.payload not in self._blocked:
            self._blocked.add(frame.payload)
            log.info("kept a command from the radio: %s", frame.payload.hex(" "))
        writer.write(Frame(frame.sender, frame.to, NG).encode())

    async def _to_radio(self, data: bytes) -> None:
        if self._radio is not None:      # with no link the bytes are lost, and rigctld hears nothing back
            await asyncio.get_running_loop().sock_sendall(self._radio, data)

    def _drop_client(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

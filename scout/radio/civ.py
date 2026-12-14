"""Icom CI-V framing: the bytes between Repeater Scout and an Icom radio, and
one request and its reply over the shared bus. docs/civ.md cites the manual
pages for every format here.

A frame is FE FE, the address it goes to, the address it comes from, a
command, an optional subcommand and data, then FD. Numbers travel as BCD, two
decimal digits a byte. A radio answers a write with FB (OK) or FA (NG), and a
read with the same command followed by the value.

CI-V is one wire shared by everything on it, so a controller hears its own
frame come back before the radio answers. request() skips that echo, along
with any frame that isn't from the radio to the controller.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Protocol

from scout.radio.driver import RadioError

PREAMBLE = b"\xfe\xfe"
END = b"\xfd"
OK = b"\xfb"
NG = b"\xfa"
CONTROLLER = 0xE0   # the address Icom radios expect a PC to use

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
    frame. Bytes before the last preamble, such as the extra FE bytes a
    controller sends at 4800 bps or noise after a collision, are skipped."""
    start = chunk.rfind(PREAMBLE)
    if start < 0 or not chunk.endswith(END) or len(chunk) - start < 6:
        return None
    return Frame(chunk[start + 2], chunk[start + 3], chunk[start + 4:-1])


def bcd(value: int, digits: int) -> bytes:
    """value as big-endian BCD: bcd(1365, 6) is 00 13 65."""
    text = f"{value:0{digits}d}"
    if value < 0 or len(text) != digits:
        raise ValueError(f"{value} doesn't fit in {digits} BCD digits")
    return bytes.fromhex(text)


def from_bcd(data: bytes) -> int:
    """The number in BCD data from the radio. Raises RadioError if it isn't BCD."""
    text = data.hex()
    if not text.isdigit():
        raise RadioError(f"the radio sent {data.hex(' ')} where a BCD number belongs")
    return int(text)


def freq_bytes(hz: int) -> bytes:
    """A frequency as commands 00, 03 and 05 carry it: 10 digits, least
    significant byte first. 147.25 MHz is 00 00 25 47 01."""
    return bcd(hz, 10)[::-1]


def freq_from(data: bytes) -> int:
    if len(data) != 5:
        raise RadioError(f"the radio sent {data.hex(' ')} where a 5-byte frequency belongs")
    return from_bcd(data[::-1])


def offset_bytes(hz: int) -> bytes:
    """A duplex offset as commands 0C and 0D carry it: 100 Hz steps in 6
    digits, least significant byte first. 600 kHz is 00 60 00."""
    if hz % 100:
        raise ValueError(f"an offset is whole 100 Hz steps, not {hz} Hz")
    return bcd(hz // 100, 6)[::-1]


def offset_from(data: bytes) -> int:
    return from_bcd(data[::-1]) * 100


def tone_bytes(hz: float) -> bytes:
    """A CTCSS tone as command 1B 00 carries it: tenths of a hertz in 6
    digits, most significant first. 136.5 Hz is 00 13 65."""
    return bcd(round(hz * 10), 6)


def dtcs_bytes(code: str, tx_reversed: bool = False, rx_reversed: bool = False) -> bytes:
    """A DTCS code and its polarity as command 1B 02 carries them. Code 023
    with normal polarity is 00 00 23."""
    if len(code) != 3 or not set(code) <= set("01234567"):
        raise ValueError(f"a DTCS code is three octal digits, not {code!r}")
    return bytes.fromhex(f"{int(tx_reversed)}{int(rx_reversed)}0{code}")


class NoReply(RadioError):
    """The radio didn't answer in time, or the serial port failed."""


class Rejected(RadioError):
    """The radio answered NG: it refused the command or doesn't have it."""


class Port(Protocol):
    def discard_input(self) -> None: ...
    async def write(self, data: bytes) -> None: ...
    async def read_until(self, end: bytes, timeout: float | None) -> bytes: ...


async def request(port: Port, radio: int, command: bytes, data: bytes = b"", *,
                  timeout: float, controller: int = CONTROLLER) -> bytes:
    """Sends command and data to the radio at address `radio`, and returns
    the data after command in its reply, or b"" when it answers OK. Raises
    Rejected on NG, and NoReply if the radio stays quiet for `timeout` seconds.

    Callers must not overlap requests on one port: the bus is shared, and a
    reply says which command it answers only by repeating it."""
    frame = Frame(radio, controller, command + data).encode()
    port.discard_input()
    log.debug("> %s", frame.hex(" "))
    await port.write(frame)
    deadline = time.monotonic() + timeout
    while True:
        try:
            chunk = await port.read_until(END, max(0.0, deadline - time.monotonic()))
        except TimeoutError:
            raise NoReply(f"no reply to {(command + data).hex(' ')} within {timeout} s") from None
        reply = decode(chunk)
        if reply is None or (reply.to, reply.sender) != (controller, radio):
            continue
        log.debug("< %s", chunk.hex(" "))
        if reply.payload == OK:
            return b""
        if reply.payload == NG:
            raise Rejected(f"the radio refused {(command + data).hex(' ')}")
        if reply.payload.startswith(command):
            return reply.payload[len(command):]

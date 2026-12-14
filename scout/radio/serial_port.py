"""A serial port for asyncio, from the standard library alone: raw bytes, 8N1,
no flow control, at a fixed baud rate. It opens a USB serial adapter such as
/dev/ttyUSB0, and the pseudo-terminal the CI-V simulator listens on.

Any failure of the device, such as the adapter being unplugged, surfaces as
OSError from read_until() or write().
"""

from __future__ import annotations

import asyncio
import errno
import os
import termios
import tty


class SerialPort:
    """Reads and writes one open file descriptor from the running event loop."""

    def __init__(self, fd: int):
        """Takes over fd, which must be non-blocking. Call it inside a running event loop."""
        self._fd = fd
        self._loop = asyncio.get_running_loop()
        self._buffer = bytearray()
        self._error: OSError | None = None
        self._arrived = asyncio.Event()
        self._loop.add_reader(fd, self._on_readable)

    @classmethod
    def open(cls, path: str, baud: int) -> SerialPort:
        speed = getattr(termios, f"B{baud}", None)
        if speed is None:
            raise ValueError(f"unsupported baud rate {baud}")
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            tty.setraw(fd)
            attrs = termios.tcgetattr(fd)
            attrs[2] &= ~(termios.CSTOPB | termios.PARENB | getattr(termios, "CRTSCTS", 0))
            attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
            attrs[4] = attrs[5] = speed
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIOFLUSH)
        except BaseException:
            os.close(fd)
            raise
        return cls(fd)

    def _on_readable(self) -> None:
        try:
            chunk = os.read(self._fd, 4096)
        except BlockingIOError:
            return
        except OSError as e:
            self._fail(e)
            return
        if not chunk:
            self._fail(OSError(errno.EIO, "the serial device closed"))
            return
        self._buffer += chunk
        self._arrived.set()

    def _fail(self, error: OSError) -> None:
        self._error = error
        self._loop.remove_reader(self._fd)
        self._arrived.set()

    def discard_input(self) -> None:
        self._buffer.clear()

    async def read_until(self, end: bytes, timeout: float | None) -> bytes:
        """The bytes up to and including the next `end`. Raises TimeoutError
        after `timeout` seconds without one (None waits forever)."""
        async with asyncio.timeout(timeout):
            while (i := self._buffer.find(end)) < 0:
                if self._error:
                    raise OSError(self._error.errno, self._error.strerror)
                self._arrived.clear()
                await self._arrived.wait()
        chunk = bytes(self._buffer[:i + len(end)])
        del self._buffer[:i + len(end)]
        return chunk

    async def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            try:
                view = view[os.write(self._fd, view):]
            except BlockingIOError:
                writable = self._loop.create_future()
                self._loop.add_writer(self._fd, writable.set_result, None)
                try:
                    await writable
                finally:
                    self._loop.remove_writer(self._fd)

    def close(self) -> None:
        if self._fd < 0:
            return
        self._loop.remove_reader(self._fd)
        os.close(self._fd)
        self._fd = -1

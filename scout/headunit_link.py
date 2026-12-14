"""The serial link to the head unit, between the daemon and scout/headunit.py.

It finds the head unit under /dev/serial/by-id/ (or uses the configured
device), turns each button press into an action with the head unit's own
actions() table, judged against the screen that was showing when the button
was pressed (ISC-71), and sends the screen, the lights and the brightness
whenever they change, and every buzzer pattern. When the head unit says
hello (it restarted, or the cable was just plugged in) it gets everything
again. A pulled cable is retried every few seconds.
"""

from __future__ import annotations

import asyncio
import glob
import logging
import os

from scout import headunit as hu
from scout.radio.serial_port import SerialPort

log = logging.getLogger(__name__)
BAUD = 115200            # USB CDC ignores it, but the port needs one
RETRY_S = 3.0
WRITE_TIMEOUT_S = 2.0    # a head unit that stops reading must never stall the service
PATTERNS = ("*MicroPython*", "*Pico*", "*RP2350*")


def find_device(configured: str = "") -> str | None:
    """The head unit's serial device: the configured path if it exists, else
    the first /dev/serial/by-id/ entry whose name looks like a Pico."""
    if configured:
        return configured if os.path.exists(configured) else None
    for pattern in PATTERNS:
        found = sorted(glob.glob(f"/dev/serial/by-id/{pattern}"))
        if found:
            return found[0]
    return None


class HeadUnitLink:
    def __init__(self, scout, device: str = "", stop: asyncio.Event | None = None):
        self.scout = scout
        self.device = device
        self.stop = stop or asyncio.Event()
        self.port: SerialPort | None = None
        self.firmware: str | None = None
        self._sent: dict[str, dict] = {}
        self._shown = None       # the ScoutState on the screen now

    async def run(self) -> None:
        while not self.stop.is_set():
            path = find_device(self.device)
            if path is None:
                await _sleep_or(self.stop, RETRY_S)
                continue
            try:
                self.port = SerialPort.open(path, BAUD)
            except OSError as e:
                log.warning("head unit at %s didn't open: %s", path, e)
                await _sleep_or(self.stop, RETRY_S)
                continue
            log.info("head unit connected at %s", path)
            self._sent.clear()
            try:
                await self._resend()
                await self._read_loop()
            except OSError as e:
                log.warning("head unit link lost (%s)", e)
            finally:
                self.port.close()
                self.port = None
            await _sleep_or(self.stop, RETRY_S)

    async def _read_loop(self) -> None:
        while not self.stop.is_set():
            try:
                line = await self.port.read_until(b"\n", timeout=1.0)
            except TimeoutError:
                continue
            try:
                msg = hu.parse(line)
            except hu.ProtocolError as e:
                log.debug("ignored from the head unit: %s", e)
                continue
            if isinstance(msg, hu.Hello):
                self.firmware = msg.firmware
                self._sent.clear()
                await self._resend()
            elif isinstance(msg, hu.HeadUnitError):
                log.warning("head unit error: %s", msg.message)
            elif isinstance(msg, hu.Press) and self._shown is not None:
                action = hu.action_for(self._shown, msg)
                if action is not None:
                    self.scout.act(action)

    async def show(self, out) -> None:
        """Called by the daemon after every step."""
        self._shown = out.state
        port = self.port
        if port is None:
            return
        try:
            async with asyncio.timeout(WRITE_TIMEOUT_S):
                await self._send_state(out.state)
                for buzz in out.buzz:
                    await port.write(hu.encode(hu.buzz_message(buzz)))
        except (OSError, TimeoutError) as e:
            log.warning("head unit stopped taking messages (%r); reconnecting", e)
            port.close()          # the read loop sees the closed port and reconnects

    async def _resend(self) -> None:
        if self._shown is not None:
            await self._send_state(self._shown)

    async def _send_state(self, state) -> None:
        for key, message in (("screen", hu.screen_message(hu.screen_for(state))),
                             ("lights", hu.lights_message(hu.lights_for(state))),
                             ("brightness", hu.brightness_message(hu.brightness_for(state)))):
            if self._sent.get(key) != message:
                await self.port.write(hu.encode(message))
                self._sent[key] = message


def attach(scout, device: str, tasks: list) -> HeadUnitLink:
    """Starts the link as one of the daemon's tasks."""
    link = HeadUnitLink(scout, device, scout.stop)
    tasks.append(asyncio.create_task(link.run()))
    return link


async def _sleep_or(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass

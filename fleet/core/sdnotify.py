"""A tiny systemd notify client (pure standard library), for fred-core's watchdog.

deploy/fred-core.service sets Type=notify and WatchdogSec=2. fred-core sends READY=1 once it is about to start its
control loop, then WATCHDOG=1 after every control tick that finished cleanly. If the loop hangs (for example a stuck
SPI read) or every tick fails, the pings stop, systemd kills fred-core after 2 s, and ExecStopPost drives the heater,
fan, spool and step pins low. Without this, RPi.GPIO's software PWM thread would keep the heater at its last duty.

Outside systemd (tests, a manual run) NOTIFY_SOCKET is unset and every call does nothing.
"""
from __future__ import annotations

import logging
import os
import socket

log = logging.getLogger("fred-core")


def socket_address(value: str | None) -> str | None:
    """NOTIFY_SOCKET value -> an AF_UNIX address, or None if unset or of a kind we don't handle.
    '@name' is a Linux abstract socket: the '@' becomes a leading NUL byte."""
    if not value:
        return None
    if value.startswith("@"):
        return "\0" + value[1:]
    if value.startswith("/"):
        return value
    return None          # e.g. vsock:..., which systemd uses only for virtual machines


class Notifier:
    """Sends systemd notify messages. Never raises: a broken socket must never stop the control loop."""

    def __init__(self, address: str | None = None, env=None):
        env = os.environ if env is None else env
        self.address = address if address is not None else socket_address(env.get("NOTIFY_SOCKET"))
        self._sock: socket.socket | None = None
        self.sent = 0             # messages sent, for tests and logs

    @property
    def enabled(self) -> bool:
        return self.address is not None

    def notify(self, state: str) -> bool:
        """Send one message such as "READY=1". True if it was sent."""
        if self.address is None:
            return False
        try:
            if self._sock is None:
                self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC)
            self._sock.sendto(state.encode(), self.address)
            self.sent += 1
            return True
        except OSError as e:
            log.warning("sd_notify %s failed: %s", state, e)
            self.close()          # try a fresh socket next time
            return False

    def ready(self) -> bool:
        return self.notify("READY=1")

    def ping(self) -> bool:
        return self.notify("WATCHDOG=1")

    def stopping(self) -> bool:
        return self.notify("STOPPING=1")

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

"""Party Mode on a FrED's light stick (GPIO18). Cosmetic: it touches no other pin.

All four sticks and the screens step through the same four colours together. The hub says how long the party has
been on; each side counts on from there with its own monotonic clock (a stopwatch that never jumps), so a Pi with a
wrong time of day still matches. The same numbers are in fleet/hub/static/party.js and party.css.

fred-core owns the stick when it runs (fleet/core/status_leds.py: faults beat party there). While fred-core is off,
fred-agent runs this file as its own small process, so a fault in the LED library can't take down the agent, and
with it Stop. The process turns the stick off when it is ended, and lets go of it when fred-core starts.
"""
from __future__ import annotations

import ctypes
import logging
import math
import os
import signal
import subprocess
import sys
import threading
import time

from fleet.core import status_leds

log = logging.getLogger("fred-agent.lights")

BEAT_S = 0.5                                                      # one colour per beat
PALETTE = ((0, 245, 255), (255, 60, 200), (255, 200, 0), (60, 255, 120))   # cyan, pink, yellow, green
RESYNC_S = 0.25             # the hub's count differs by more than this: restart the process on the new count
CORE_CHECK_S = 1.0


def colour_at(t: float) -> tuple[int, int, int]:
    return PALETTE[int(max(0.0, t) // BEAT_S) % len(PALETTE)]


def core_active() -> bool:
    return subprocess.run(["systemctl", "is-active", "--quiet", "fred-core"], check=False).returncode == 0


def show(backend, stop: threading.Event, t0: float, core=core_active, clock=time.monotonic) -> None:
    """Change colour on each beat until `stop` is set or fred-core takes over. `t0` is when the party began."""
    checked = None
    while not stop.is_set():
        now = clock()
        if checked is None or now - checked >= CORE_CHECK_S:
            checked = now
            if core():
                break
        t = max(0.0, now - t0)
        backend.show([colour_at(t)] * status_leds.LED_COUNT)
        stop.wait(BEAT_S - (t % BEAT_S) + 0.002)
    backend.off()


class PartyLights:
    """The agent's side: starts and ends the process above. Never waits for it and never raises, because the same
    thread carries Stop."""

    def __init__(self, popen=subprocess.Popen, clock=time.monotonic):
        self.popen, self.clock = popen, clock
        self.proc = None
        self.t0 = 0.0
        self.ending = False
        self.lock = threading.Lock()

    def message(self, msg) -> None:
        """A fred/<pi>/lights message: {"party": bool, "at": seconds the party has been on}."""
        try:
            on = isinstance(msg, dict) and msg.get("party") is True
            at = float(msg.get("at") or 0.0) if on else 0.0
            self.set(on, at if math.isfinite(at) and at > 0 else 0.0)
        except Exception as e:  # noqa: BLE001  lights are never worth losing the agent
            log.warning("party lights: %s", e)

    def set(self, on: bool, at: float = 0.0) -> None:
        with self.lock:
            alive = self.proc is not None and self.proc.poll() is None
            if not on:
                if alive and not self.ending:
                    self.proc.terminate()        # it turns the stick off itself
                    self.ending = True
                return
            t0 = self.clock() - at
            if alive and not self.ending and abs(t0 - self.t0) < RESYNC_S:
                return
            if alive:
                self.proc.kill()
            self.proc = self.popen([sys.executable, "-m", "fleet.agent.party_lights", f"{t0:.3f}"])
            self.t0, self.ending = t0, False


def _die_with_parent() -> None:
    """Ask Linux to send SIGTERM if fred-agent exits or restarts, so the stick turns off cleanly."""
    if sys.platform != "linux":
        return
    try:
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)   # PR_SET_PDEATHSIG = 1
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    _die_with_parent()
    if os.getppid() == 1:
        return
    if not core_active():
        # monotonic time is shared by all processes on one Pi, so the agent's t0 means the same here
        show(status_leds.NeoPixelBackend(), stop, float(sys.argv[1]) if len(sys.argv) > 1 else time.monotonic())


if __name__ == "__main__":
    main()

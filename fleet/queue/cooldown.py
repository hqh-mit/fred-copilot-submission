"""Optional cool-down before a queued command starts (fred-queue run --cool-to <°C>).

Short speed tests on a hot Pi read slower than the same test on a cool one (the clock drops near 80 °C). With
--cool-to, the runner waits, after the Pis are granted and before the command starts, until every Pi the job holds
reads at or below the limit, or until --cool-timeout runs out (then it says so and starts anyway: a Pi whose resting
floor is above the limit must not hold the queue forever). Off by default.

Reads /sys/class/thermal/thermal_zone0/temp over the same ssh the Pi logger uses (FRED_QUEUE_SSH in the tests).
"""

from __future__ import annotations

import concurrent.futures
import os
import shlex
import socket
import subprocess
import time

from fleet.queue import hygiene, pilog

TIMEOUT_S = 15.0
SCRIPT = "cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || true\n"


def _read_one(pi: str, ssh: list[str], hosts: dict[str, str], custom_ssh: bool, me: str) -> float | None:
    local = ["bash", "-s", "temp"]
    argv = local if (pi == me and not custom_ssh) else [*ssh, hygiene._target_for(pi, hosts, custom_ssh),
                                                         shlex.join(local)]
    try:
        r = subprocess.run(argv, input=SCRIPT, capture_output=True, text=True, timeout=TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode != 0:
        return None
    try:
        raw = float(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None
    return raw / 1000.0 if raw > 200 else raw  # the file is in thousandths of a degree


def read_temps(pis: list[str]) -> dict[str, float | None]:
    if not pis:
        return {}
    custom = os.environ.get("FRED_QUEUE_SSH")
    ssh = shlex.split(custom or hygiene.DEFAULT_SSH)
    hosts = pilog._hosts()
    me = socket.gethostname()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(pis)) as pool:
        got = list(pool.map(lambda p: _read_one(p, ssh, hosts, bool(custom), me), pis))
    return dict(zip(pis, got))


def wait_cool(pis: list[str], limit_c: float, timeout_s: float, say=print, tick=lambda: False,
              poll_s: float = 20.0) -> tuple[str, str | None]:
    """Wait until every Pi reads <= limit_c. Returns (state, note): state is "cool", "timeout" or "stopped".

    tick() is called every ~0.2 s while waiting (the runner keeps its beats going there); it returns True to give up
    (a stop request). A Pi that cannot be read counts as cool (a blip must not hold the queue), and is named.
    """
    start = time.monotonic()
    say(f"cooling: waiting for {', '.join(pis)} to read {limit_c:g} C or less (gives up after {timeout_s:g} s)")
    last: dict[str, float | None] = {}
    next_read = 0.0
    while True:
        now = time.monotonic()
        if now >= next_read:
            last = read_temps(pis)
            hot = {p: t for p, t in last.items() if t is not None and t > limit_c}
            unread = [p for p, t in last.items() if t is None]
            shown = ", ".join(f"{p} {t:.1f}" if t is not None else f"{p} ?" for p, t in last.items())
            say(f"cooling: {shown} C")
            if not hot:
                note = f"cooled to {limit_c:g} C in {time.monotonic() - start:.0f} s"
                if unread:
                    note += f" (could not read {', '.join(unread)})"
                say(note)
                return "cool", note
            next_read = time.monotonic() + poll_s
        if time.monotonic() - start >= timeout_s:
            hottest = max(t for t in last.values() if t is not None)
            note = f"started after {timeout_s:g} s of cooling, still {hottest:.1f} C (limit {limit_c:g})"
            say(f"cooling: gave up: {note}")
            return "timeout", note
        if tick():
            return "stopped", None
        time.sleep(0.2)

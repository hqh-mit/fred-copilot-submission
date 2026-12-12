"""One Pi's part of a model switch (fleet/llm_modes.py). The hub sends the steps in order:

    check  is everything for this mode here? Changes nothing.
    stop   turn off whatever model service is on.
    start  turn on this mode's service (and keep it on after a reboot). Does not wait for the model to load.

Only fixed service names are used: nothing from the message reaches a command line.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from fleet import llm_modes as M


class Host:
    """The real Pi. Tests use a fake with the same two methods."""

    def systemctl(self, *args: str, timeout: float = 100.0) -> tuple[int, str]:
        try:
            r = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as e:
            return 1, str(e)
        return r.returncode, (r.stdout if r.returncode == 0 else r.stderr or r.stdout).strip()

    def exists(self, path: str) -> bool:
        return Path(path).exists()


def step(pi: str, args: dict, host) -> tuple[bool, str]:
    """(worked, plain words)."""
    name, mode = str(args.get("step")), str(args.get("mode"))
    if mode not in M.MODES:
        return False, "Unknown model."
    if pi not in M.LLM_PIS:
        return False, f"{pi} runs no model."
    if name == "check":
        return _check(mode, host)
    if name == "stop":
        return _stop(host)
    if name == "start":
        return _start(mode, host)
    return False, "Unknown step."


def _check(mode: str, host) -> tuple[bool, str]:
    code, text = host.systemctl("cat", M.unit(mode))
    if code != 0:
        return False, f"{M.MODES[mode].label} is not set up here."
    for line in text.splitlines():
        key, _, path = line.strip().partition("=")
        if key == "AssertPathExists" and not host.exists(path):
            return False, f"Missing file {Path(path).name}."
    return True, "Ready."


def _stop(host) -> tuple[bool, str]:
    for u in M.MODEL_UNITS + M.OLD_UNITS:
        if host.systemctl("cat", u)[0] != 0:
            continue
        code, text = host.systemctl("disable", "--now", u)
        if code != 0:
            return False, f"Could not turn off {u}: {text[-200:]}"
        if host.systemctl("is-active", u)[0] == 0:
            return False, f"{u} is still running."
    return True, "Model off."


def _start(mode: str, host) -> tuple[bool, str]:
    u = M.unit(mode)
    for args in (("enable", u), ("restart", "--no-block", u)):
        code, text = host.systemctl(*args)
        if code != 0:
            return False, f"Could not start {u}: {text[-200:]}"
    return True, "Starting."

"""host-pi's speaker volume, for the Vol buttons on its screen and for "louder" / "quieter". PipeWire's own control
(wpctl) on the default output: the same speaker the voice replies and Doctor mode play through. Runs inside
fred-doctor, which is in host-user's session and so can reach the sound system."""
from __future__ import annotations

import re
import subprocess

SINK = "@DEFAULT_AUDIO_SINK@"
STEP = 10                   # percent
LOWEST = 10                 # never silent: the speaker asks "say yes" and must be heard


def _wpctl(*args) -> str:
    return subprocess.run(["wpctl", *args], capture_output=True, text=True, timeout=3, check=True).stdout


def change(step: int, run=_wpctl) -> dict:
    """step 1 = louder, -1 = quieter, 0 = just read. {"ok": True, "percent": n} or {"ok": False, "error"}."""
    try:
        now = re.search(r"Volume:\s*([0-9.]+)", run("get-volume", SINK))
        percent = round(float(now.group(1)) * 100)
        if step:
            percent = max(LOWEST, min(100, percent + STEP * step))
            run("set-volume", SINK, f"{percent / 100:.2f}")
            run("set-mute", SINK, "0")
        return {"ok": True, "percent": percent}
    except (OSError, subprocess.SubprocessError, AttributeError, ValueError):
        return {"ok": False, "error": "Couldn't reach the speaker."}

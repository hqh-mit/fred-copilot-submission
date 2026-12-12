"""Post-restore Pi hygiene check for queued tests.

After a queued job's --restore command finishes (and before the runner releases the Pis to the hub), check every
FrED Pi the job held for:
  1. Leftover dllama processes outside /opt/fred-llm/bin/ (auto-cleaned with SIGTERM -> SIGKILL).
  2. CPU frequency ceiling != 1800000 kHz.

Unreachable Pis log a warning and are NOT marked dirty (a transient SSH blip must not pause the overnight queue).
Cleaned leftovers log a warning and attach a job note, while letting the queue continue.
Confirmed dirty Pis (a stray dllama that survived SIGKILL, or a wrong CPU ceiling) mark restored=False and report
dirty_pis to the hub so the next job doesn't inherit a broken Pi.

Environment (normal use leaves these alone):
  FRED_QUEUE_SSH           ssh command (shared with pilog; tests point this at fake_ssh.py)
  FRED_QUEUE_PILOG_HOSTS   optional pi=ssh_host overrides
  FRED_QUEUE_HYGIENE_USER  ssh user for cleanup when using default ssh (default: hung-user)
"""

from __future__ import annotations

import concurrent.futures
import os
import shlex
import socket
import subprocess

from fleet import common as C
from fleet.queue import pilog

DEFAULT_SSH = "ssh -o BatchMode=yes -o ConnectTimeout=10"
TIMEOUT_S = 15.0

SCRIPT = """\
set -u
stray() { pgrep -a '^dllama' 2>/dev/null | grep -v ' /opt/fred-llm/bin/' || true; }
before=$(stray)
cleaned=""
dirty=""
if [ -n "$before" ]; then
  pids=$(printf '%s\\n' "$before" | awk '{print $1}' | tr '\\n' ' ')
  kill -TERM $pids 2>/dev/null || true
  sleep 1
  rem=$(stray)
  if [ -n "$rem" ]; then
    rpids=$(printf '%s\\n' "$rem" | awk '{print $1}' | tr '\\n' ' ')
    sudo -n kill -TERM $rpids 2>/dev/null || true
    sleep 1
  fi
  rem=$(stray)
  if [ -n "$rem" ]; then
    rpids=$(printf '%s\\n' "$rem" | awk '{print $1}' | tr '\\n' ' ')
    kill -KILL $rpids 2>/dev/null || sudo -n kill -KILL $rpids 2>/dev/null || true
    sleep 0.5
  fi
  after=$(stray)
  if [ -n "$after" ]; then
    apids=$(printf '%s\\n' "$after" | awk '{print $1}' | paste -sd, -)
    dirty="${dirty} dllama=${apids}"
  else
    cpids=$(printf '%s\\n' "$before" | awk '{print $1}' | paste -sd, -)
    cleaned="dllama=${cpids}"
  fi
fi
capf=/sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq
if [ -r "$capf" ]; then
  cap=$(cat "$capf" 2>/dev/null || true)
  if [ -n "$cap" ] && [ "$cap" != "1800000" ]; then
    dirty="${dirty} cpu_cap=${cap}"
  fi
fi
[ -n "$cleaned" ] && echo "CLEANED $cleaned"
[ -n "$dirty" ] && echo "DIRTY${dirty}"
[ -z "$cleaned" ] && [ -z "$dirty" ] && echo "OK"
exit 0
"""


def _target_for(pi: str, hosts: dict[str, str], custom_ssh: bool) -> str:
    target = hosts.get(pi, pi)
    if not custom_ssh and "@" not in target and pi not in hosts:
        user = os.environ.get("FRED_QUEUE_HYGIENE_USER", "hung-user")
        if user:
            target = f"{user}@{target}"
    return target


def _check_one(pi: str, ssh: list[str], hosts: dict[str, str], custom_ssh: bool, me: str) -> dict:
    local = ["bash", "-s", "hygiene"]
    argv = local if (pi == me and not custom_ssh) else [*ssh, _target_for(pi, hosts, custom_ssh), shlex.join(local)]
    try:
        r = subprocess.run(argv, input=SCRIPT, capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return {"pi": pi, "error": f"timed out after {TIMEOUT_S:g} s"}
    except OSError as e:
        return {"pi": pi, "error": str(e)}
    if r.returncode != 0:
        err = (r.stderr or r.stdout or f"exit {r.returncode}").strip().splitlines()[-1]
        return {"pi": pi, "error": err[:160]}
    cleaned, dirty = [], []
    for ln in r.stdout.splitlines():
        ln = ln.strip()
        if ln.startswith("CLEANED "):
            cleaned.append(ln[len("CLEANED "):].strip())
        elif ln.startswith("DIRTY "):
            dirty.append(ln[len("DIRTY "):].strip())
    return {"pi": pi, "cleaned": cleaned, "dirty": dirty}


def check_and_clean(pis: list[str], say=print) -> tuple[list[str], str | None]:
    """Check held FrED Pis after --restore. Returns (dirty_pis, note_or_None)."""
    fred_pis = [p for p in pis if p in C.FRED_MACHINES]
    if not fred_pis:
        return [], None
    custom = os.environ.get("FRED_QUEUE_SSH")
    ssh = shlex.split(custom or DEFAULT_SSH)
    hosts = pilog._hosts()
    me = socket.gethostname()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(fred_pis)) as pool:
        results = list(pool.map(lambda p: _check_one(p, ssh, hosts, bool(custom), me), fred_pis))

    dirty_pis: list[str] = []
    cleaned_parts: list[str] = []
    dirty_parts: list[str] = []
    for res in results:
        pi = res["pi"]
        if res.get("error"):
            say(f"Pi hygiene: couldn't check {pi} ({res['error']}); leaving queue unpaused")
            continue
        if res["cleaned"]:
            detail = ", ".join(res["cleaned"])
            say(f"Pi hygiene: WARNING killed leftover {detail} on {pi}; fix the test's --restore script")
            cleaned_parts.append(f"{pi} ({detail})")
        if res["dirty"]:
            detail = ", ".join(res["dirty"])
            say(f"Pi hygiene: ERROR {pi} still dirty ({detail}); marking not restored")
            dirty_pis.append(pi)
            dirty_parts.append(f"{pi} ({detail})")

    notes = []
    if cleaned_parts:
        notes.append("cleaned leftover " + ", ".join(cleaned_parts))
    if dirty_parts:
        notes.append("dirty Pi: " + ", ".join(dirty_parts))
    return dirty_pis, ("; ".join(notes) if notes else None)

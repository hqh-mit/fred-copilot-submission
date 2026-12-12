"""Pi logger for queued tests: while a queued test runs, sample every Pi it holds and keep one log per Pi.

fred_queue.Runner starts this when the hub grants the Pis and stops it when the command ends, before the restore
command runs (so a service restart doesn't land in the numbers). Each Pi gets pilog.sh (next to this file) streamed
over ssh as `bash -s`, so nothing is copied to or left on the Pi; the lines come back over the ssh connection into
<folder>/pilog-<pi>.log. At the end it writes <folder>/pilog-summary.json, one entry per Pi for the whole run.

Read-only on the Pis. A Pi that can't be reached gets a warning and no log; it never stops or fails the test.

Environment (normal use leaves these alone):
  FRED_QUEUE_SSH          ssh command (default: ssh in batch mode with keep-alives)
  FRED_QUEUE_PILOG_HOSTS  ssh names that differ from the Pi name, e.g. "baran-pi=baran-wired,yoon-pi=yoon-pi-admin"
  FRED_QUEUE_PILOG_DIR    where logs go for jobs without --log (default /mnt/models/fred-llm/queue-pilog if it
                          exists, else ~/.cache/fred-queue/pilog)

The summary columns follow /mnt/models/fred-llm/gpu/real/pilog_summary.py (Pi GPU thread, 5 Dec 2026).
"""

from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import time
from pathlib import Path

from fleet import common as C

SCRIPT = Path(__file__).with_name("pilog.sh")
DEFAULT_SSH = ("ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4")
MAX_HOURS = 48      # hard cap per logger, in case nothing stops it
STEADY_S = 120       # "steady" temperature = mean over the last 2 minutes


def _die_with_parent() -> None:
    """Runs in the logger's child process: the kernel sends it SIGTERM if the runner dies (Linux only)."""
    try:
        import ctypes
        import signal
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except Exception:
        pass


def pis_for(needs: list[str]) -> list[str]:
    """The Pis a job holds, in fleet order: llm means the four FrED Pis."""
    return [p for p in C.FLEET if p in needs or ("llm" in needs and p in C.FRED_MACHINES)]


def folder_for(log: str | None, job_id: str | None) -> Path:
    if log:
        base = log[:-4] if log.endswith(".log") else log
        return Path(base + "-pilog")
    root = os.environ.get("FRED_QUEUE_PILOG_DIR")
    if not root:
        root = "/mnt/models/fred-llm/queue-pilog" if Path("/mnt/models/fred-llm").is_dir() else \
            str(Path.home() / ".cache" / "fred-queue" / "pilog")
    return Path(root) / (time.strftime("%Y%m%d-%H%M%S-") + (job_id or "job"))


def _hosts() -> dict[str, str]:
    out = {}
    for part in os.environ.get("FRED_QUEUE_PILOG_HOSTS", "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class PiLog:
    def __init__(self, pis: list[str], folder: Path, interval: float = 2.0, say=print):
        self.pis = pis
        self.folder = Path(folder)
        self.interval = interval
        self.say = say
        self.procs: dict[str, subprocess.Popen] = {}
        self.files: list = []
        self.start_t: float | None = None
        self.end_t: float | None = None

    def start(self) -> None:
        self.start_t = time.time()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.say(f"Pi logger off: can't make {self.folder} ({e})")
            return
        ssh = shlex.split(os.environ.get("FRED_QUEUE_SSH") or DEFAULT_SSH)
        hosts = _hosts()
        me = socket.gethostname()
        samples = max(1, int(MAX_HOURS * 3600 / self.interval))
        local = ["bash", "-s", f"{self.interval:g}", str(samples)]
        for pi in self.pis:
            argv = local if pi == me else [*ssh, hosts.get(pi, pi), shlex.join(local)]
            try:
                script = open(SCRIPT, "rb")
                out = open(self.folder / f"pilog-{pi}.log", "wb")
                err = open(self.folder / f"pilog-{pi}.err", "wb")
                self.files += [script, out, err]
                # Own process group, so Ctrl-C to the runner doesn't cut the log before the command ends.
                self.procs[pi] = subprocess.Popen(argv, stdin=script, stdout=out, stderr=err,
                                                 start_new_session=True, preexec_fn=_die_with_parent)
            except OSError as e:
                self.say(f"Pi logger: can't start for {pi} ({e})")
        if self.procs:
            self.say(f"Pi logger on ({', '.join(self.procs)}), every {self.interval:g} s, into {self.folder}")

    def stop(self) -> dict | None:
        """Stop every logger, close the files, write the summary. Safe to call twice."""
        if self.end_t is not None:
            return None
        self.end_t = time.time()
        for p in self.procs.values():
            if p.poll() is None:
                p.terminate()  # the ssh closes; the remote loop dies on its next line (SIGPIPE)
        deadline = time.monotonic() + 5
        for p in self.procs.values():
            try:
                p.wait(max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        for f in self.files:
            f.close()
        if not self.procs:
            return None
        return self.summarize()

    def summarize(self) -> dict:
        out = {"start": int(self.start_t), "end": int(self.end_t), "secs": int(self.end_t - self.start_t),
               "interval": self.interval, "pis": {}}
        for pi in self.procs:
            log, err = self.folder / f"pilog-{pi}.log", self.folder / f"pilog-{pi}.err"
            errtxt = err.read_text(errors="replace").strip() if err.exists() else ""
            if err.exists() and not errtxt:
                err.unlink()
            d = summary(read_log(log), self.end_t)
            out["pis"][pi] = d
            if d is None:
                why = errtxt.splitlines()[-1] if errtxt else "no lines came back"
                self.say(f"Pi logger: no samples from {pi} ({why[:160]})")
            else:
                self.say(f"Pi logger {pi}: {line(d)}")
        try:
            (self.folder / "pilog-summary.json").write_text(json.dumps(out, indent=1) + "\n")
        except OSError as e:
            self.say(f"Pi logger: can't write the summary ({e})")
        return out


# ---- reading the logs (same columns as pilog_summary.py)

def _num(s, default=None):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def read_log(path: Path) -> list[dict]:
    rows = []
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return rows
    for ln in lines:
        d = dict(part.split("=", 1) for part in ln.split() if "=" in part)
        t = _num(d.get("t"))
        if t is not None:
            d["t"] = t
            rows.append(d)
    return rows


def _col(rows, key):
    return [x for x in (_num(r.get(key)) for r in rows) if x is not None]


def _mean(xs):
    return round(sum(xs) / len(xs), 1) if xs else None


def summary(rows: list[dict], end: float) -> dict | None:
    if not rows:
        return None
    temps = _col(rows, "temp")
    thr = [int(x["thr"], 16) for x in rows if str(x.get("thr", "")).startswith("0x")]
    v3d = _col(rows, "v3d")
    return {
        "samples": len(rows),
        "steady": _mean(_col([x for x in rows if x["t"] >= end - STEADY_S], "temp")),
        "peak": max(temps) if temps else None,
        "thr_pct": round(100 * sum(1 for x in thr if x & 0xE) / len(thr)) if thr else None,
        "avail_min": min(_col(rows, "avail") or [None]),
        "swap_max": max(_col(rows, "swap") or [None]),
        "si": round(sum(_col(rows, "si")), 1), "so": round(sum(_col(rows, "so")), 1),
        "maj": int(sum(_col(rows, "maj"))),
        "cpu": [_mean(_col(rows, f"cpu{k}")) for k in range(4)],
        "gpu": _mean(_col(rows, "gpu")),
        "v3d": [min(v3d), max(v3d)] if v3d else None,
        "volt_max": max(_col(rows, "volt") or [None]),
        "rx": round(sum(_col(rows, "rx")), 1), "tx": round(sum(_col(rows, "tx")), 1),
    }


def line(d: dict) -> str:
    return (f"{d['samples']} samples, temp steady {d['steady']} peak {d['peak']} C, throttled {d['thr_pct']}%, "
            f"min free memory {d['avail_min']} MB, swap {d['swap_max']} MB, cpu {'/'.join(str(c) for c in d['cpu'])}%, "
            f"gpu {d['gpu']}%")


# ---- bridge for jobs whose runner started before the logger existed

def watch(hub_url: str, ids: list[str], interval: float = 2.0, poll: float = 2.0, say=print) -> int:
    """Log the Pis of the given jobs while each one runs, by watching the hub. Read-only toward the queue: it never
    joins, beats, cancels or reorders anything. Ends when none of the jobs is waiting or running any more.
    Unlike the built-in logger it stops when the job leaves Running, so the restore step may show at the end."""
    from fleet.queue.fred_queue import Hub, HubDown
    hub, ids, logs, down = Hub(hub_url), [i for i in ids if i], {}, False
    say(f"watching jobs {', '.join(ids)} on {hub_url}")
    while True:
        try:
            q = hub.get("/api/state").get("queue") or {}
            if down:
                say("hub reachable again")
            down = False
        except HubDown as e:
            if not down:
                say(f"hub not reachable ({e}); loggers keep going, retrying")
            down = True
            time.sleep(poll)
            continue
        running = {j["id"]: j for j in q.get("running") or [] if j.get("id") in ids}
        waiting = {j["id"] for j in q.get("waiting") or [] if j.get("id") in ids}
        for jid, j in running.items():
            if jid not in logs:
                say(f"job {jid} is running ({j.get('name')}); starting the Pi logger")
                logs[jid] = PiLog(j.get("pis") or pis_for(j.get("needs") or []),
                                  folder_for(j.get("log"), jid), interval, say)
                logs[jid].start()
        for jid in [k for k in logs if k not in running]:
            say(f"job {jid} has ended; stopping its Pi logger")
            logs.pop(jid).stop()
            ids.remove(jid)
        ids = [i for i in ids if i in running or i in waiting]  # jobs that ended or were cancelled drop out
        if not ids and not logs:
            say("no watched job is waiting or running; done")
            return 0
        time.sleep(poll)


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys
    from fleet.queue.fred_queue import default_hub
    p = argparse.ArgumentParser(prog="pilog", description="Pi logger for queued tests.")
    sub = p.add_subparsers(dest="action", required=True)
    w = sub.add_parser("watch", help="log the Pis of these job ids while each runs (for runners started earlier)")
    w.add_argument("--hub", default=os.environ.get("FRED_QUEUE_HUB") or default_hub())
    w.add_argument("--ids", required=True, help="comma list of job ids")
    w.add_argument("--interval", type=float, default=2.0)
    w.add_argument("--poll", type=float, default=2.0)
    a = p.parse_args(argv)

    def say(msg):
        print(f"{time.strftime('%H:%M:%S')} pilog: {msg}", file=sys.stderr, flush=True)
    return watch(a.hub, a.ids.split(","), a.interval, a.poll, say)


if __name__ == "__main__":
    raise SystemExit(main())

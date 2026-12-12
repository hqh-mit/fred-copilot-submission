"""fred-queue: wait for a turn on the Pis, run a test command, report back.

The hub on host-pi keeps the list of tests (fleet/hub/test_queue.py). This runner joins the list, waits until the
Pis it needs are free, runs the command, and tells the hub how it ended. The hub never runs anything itself.

    python3 -m fleet.queue.fred_queue run --needs llm --name "Swift 27B per-Pi slices" -- ./pi_slices.sh
    python3 -m fleet.queue.fred_queue list
    python3 -m fleet.queue.fred_queue cancel ID

Standard library only. Contract: docs/design-memos/test-queue/SPEC.md ("HTTP API (hub)" and "The runner").
"""

from __future__ import annotations

import argparse
import getpass
import http.client
import json
import os
import shlex
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request

from fleet.queue import cooldown, hygiene, pilog

LOCAL_HUB = "http://127.0.0.1:8080"   # right on host-pi itself
EX_HUB_DOWN = 75  # EX_TEMPFAIL: the hub could not be reached at join, nothing was run.
EX_REFUSED = 2    # the hub refused the job (bad name, unknown need, queue full).


def default_hub() -> str:
    """The hub's address when --hub and $FRED_QUEUE_HUB are not given. The tailnet name is not written in the repo:
    ask Tailscale for the machine called host-pi, and fall back to the local hub (right on host-pi itself)."""
    try:
        out = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=5).stdout
        data = json.loads(out)
        for peer in [data.get("Self") or {}, *(data.get("Peer") or {}).values()]:
            if peer.get("HostName") == "host-pi" and peer.get("DNSName"):
                return "https://" + peer["DNSName"].rstrip(".")
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    print(f"fred-queue: host-pi not found in Tailscale; using {LOCAL_HUB} (set --hub or $FRED_QUEUE_HUB)",
          file=sys.stderr)
    return LOCAL_HUB


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Intervals in seconds. The environment overrides exist for the tests; normal use leaves them alone.
BEAT_WAIT_S = _env_float("FRED_QUEUE_BEAT_WAIT", 5.0)       # beat while waiting (spec: 5 s)
BEAT_RUN_S = _env_float("FRED_QUEUE_BEAT_RUN", 15.0)        # beat while running (spec: 15 s)
KILL_WAIT_S = _env_float("FRED_QUEUE_KILL_WAIT", 30.0)      # SIGTERM -> SIGKILL grace (spec: 30 s)
FINISH_RETRY_S = _env_float("FRED_QUEUE_FINISH_RETRY", 120.0)  # keep trying to report the end (2 min)
RETRY_S = _env_float("FRED_QUEUE_RETRY", 5.0)               # gap between finish retries
TIMEOUT_S = min(_env_float("FRED_QUEUE_TIMEOUT", 10.0), 10.0)  # per request, never above 10 s

PROGRESS_MAX = 120
TEXT_MAX = 400


def say(msg: str) -> None:
    print(f"fred-queue: {msg}", file=sys.stderr, flush=True)


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except ValueError:
        return f"signal {signum}"


def exit_code_of(returncode: int) -> int:
    """Popen gives -N for 'killed by signal N'; report it the way a shell does (128 + N)."""
    return 128 - returncode if returncode < 0 else returncode


def last_line(path: str | None) -> str | None:
    """Last non-empty line of a file, cut to 120 characters. None if the file can't be read or is empty."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 8192))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        line = line.strip()
        if line:
            return line[:PROGRESS_MAX]
    return None


# --------------------------------------------------------------------------------------------- hub client


class HubDown(Exception):
    """The hub could not be reached, or answered with a server error (e.g. 502 while restarting)."""


class Hub:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.ctx = ssl.create_default_context() if self.url.startswith("https:") else None

    def _send(self, req: urllib.request.Request) -> dict:
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S, context=self.ctx) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                raise HubDown(f"HTTP {e.code}") from None
            try:
                data = json.loads(e.read() or b"{}")
            except (ValueError, OSError, http.client.HTTPException):
                data = None
            if not isinstance(data, dict):
                data = {}
            data["ok"] = False
            data.setdefault("error", f"HTTP {e.code}")
            return data
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", None) or e
            raise HubDown(str(reason) or type(e).__name__) from None
        try:
            data = json.loads(raw)
        except ValueError:
            raise HubDown("answer was not JSON") from None
        if not isinstance(data, dict):
            raise HubDown("answer was not a JSON object")
        return data

    def post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(
            self.url + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Fred": "1"},
            method="POST",
        )
        return self._send(req)

    def get(self, path: str) -> dict:
        return self._send(urllib.request.Request(self.url + path, headers={"X-Fred": "1"}, method="GET"))


# --------------------------------------------------------------------------------------------- run


class Runner:
    def __init__(self, hub: Hub, args: argparse.Namespace, cmd: list[str]):
        self.hub = hub
        self.args = args
        self.cmd = cmd
        self.needs = [n.strip() for n in args.needs.split(",") if n.strip()]
        self.id: str | None = None
        self.key: str | None = None
        self.child: subprocess.Popen | None = None
        self.signum: int | None = None          # last SIGINT/SIGTERM the runner received
        self.stopping = False
        self.stop_note: str | None = None
        self.stop_by_signal = False             # Ctrl-C/SIGTERM while running: tell the hub it was a stop
        self.told_hub_stop = False
        self.kill_deadline: float | None = None
        self.killed = False
        self.hub_down_said = False
        self.lost_warned = False
        self.error_warned = False
        self.finishing = False
        self.abort_finish = False
        self.pilog: pilog.PiLog | None = None
        self.cool_stopped = False

    # ---- signals

    def install_signals(self) -> None:
        signal.signal(signal.SIGINT, self.on_signal)
        signal.signal(signal.SIGTERM, self.on_signal)

    def on_signal(self, signum: int, frame) -> None:
        self.signum = signum
        if self.finishing:
            self.abort_finish = True  # a second Ctrl-C while retrying the report: give up and exit
            return
        if self.child is not None and self.child.returncode is None:
            if self.stopping:
                self.kill_deadline = time.monotonic()  # asked twice: kill now
                return
            self.stop_by_signal = True
            self.begin_stop(signum, f"stopped by {signal_name(signum)} to the runner")

    def begin_stop(self, sig: int, note: str) -> None:
        self.stopping = True
        self.stop_note = note
        self.kill_deadline = time.monotonic() + KILL_WAIT_S
        self._killpg(sig)

    def _killpg(self, sig: int) -> bool:
        if self.child is None:
            return False
        try:
            os.killpg(self.child.pid, sig)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    # ---- join and wait

    def join(self) -> dict:
        body = {
            "name": self.args.name,
            "needs": self.needs,
            "by": self.args.by,
            "host": socket.gethostname(),
            "cmd": shlex.join(self.cmd)[:TEXT_MAX],
            "log": self.args.log,
            "restore": self.args.restore,
            "progress": last_line(self.args.progress_file),
        }
        ans = self.hub.post("/api/queue/join", {k: v for k, v in body.items() if v is not None})
        if ans.get("ok"):
            self.id, self.key = ans.get("id"), ans.get("key")
        return ans

    def run(self) -> int:
        self.install_signals()
        try:
            ans = self.join()
        except HubDown as e:
            say(f"hub not reachable at {self.hub.url} ({e}); nothing was run")
            return EX_HUB_DOWN
        if not ans.get("ok"):
            say(f"the hub refused the job: {ans.get('error', 'no reason given')}")
            return EX_REFUSED
        say(f"joined as job {self.id}: {self.args.name} (needs {', '.join(self.needs)})")
        rc = self.wait_turn(ans)
        if rc is not None:
            return rc
        try:
            return self.run_child()
        finally:
            self.stop_pilog()

    def wait_turn(self, ans: dict) -> int | None:
        """Beat until the hub grants the Pis. None when granted, else the exit code to leave with."""
        shown = None
        next_beat = time.monotonic() + BEAT_WAIT_S
        while True:
            status = ans.get("status")
            if status == "running":
                return None
            if status == "cancelled":
                say(f"job {self.id} was cancelled on the hub; nothing was run")
                return 1
            if status == "lost":
                say(f"the hub dropped waiting job {self.id} (no beat for too long); joining again at the back")
                ans = self._rejoin()
                shown = None
                continue
            if status != "waiting":
                say(f"unexpected status {status!r} for job {self.id}; nothing was run")
                return 1
            view = (ans.get("pos"), tuple(ans.get("waiting_for") or ()))
            if view != shown:
                shown = view
                say(self._waiting_line(*view))
            # Sleep in short steps so Ctrl-C is handled at once.
            while time.monotonic() < next_beat:
                if self.signum is not None:
                    return self.cancel_waiting()
                time.sleep(min(0.05, max(0.0, next_beat - time.monotonic())))
            if self.signum is not None:
                return self.cancel_waiting()
            next_beat = time.monotonic() + BEAT_WAIT_S
            try:
                new = self.hub.post("/api/queue/beat", self._beat_body())
            except HubDown as e:
                if not self.hub_down_said:
                    say(f"hub not reachable ({e}); still waiting, retrying")
                    self.hub_down_said = True
                continue
            if self.hub_down_said:
                say("hub reachable again")
                self.hub_down_said = False
            if not new.get("ok"):
                say(f"the hub no longer knows job {self.id} ({new.get('error', 'no reason')}); joining again")
                ans = self._rejoin()
                shown = None
                continue
            ans = new

    def _rejoin(self) -> dict:
        try:
            ans = self.join()
        except HubDown:
            return {"ok": True, "status": "waiting", "pos": None, "waiting_for": []}
        if not ans.get("ok"):
            say(f"the hub refused the job: {ans.get('error', 'no reason given')}")
            return {"status": "cancelled"}
        say(f"joined again as job {self.id}")
        return ans

    @staticmethod
    def _waiting_line(pos, waiting_for: tuple) -> str:
        line = "waiting"
        if isinstance(pos, int) and pos >= 1:
            line += f", {ordinal(pos)} in line"
        if waiting_for:
            line += ", behind: " + ", ".join(str(w) for w in waiting_for)
        return line

    def _beat_body(self) -> dict:
        body = {"id": self.id, "key": self.key}
        progress = last_line(self.args.progress_file)
        if progress is not None:
            body["progress"] = progress
        return body

    def cancel_waiting(self) -> int:
        signum = self.signum or signal.SIGINT
        try:
            self.hub.post("/api/queue/cancel", {"id": self.id, "key": self.key})
            say(f"{signal_name(signum)}: cancelled job {self.id} while waiting; nothing was run")
        except HubDown:
            say(f"{signal_name(signum)}: could not reach the hub to cancel job {self.id}; "
                "it drops the job after a minute without beats")
        return 128 + signum

    # ---- running

    def run_child(self) -> int:
        if self.signum is not None:
            # Ctrl-C landed in the moment the Pis were granted: don't start the command at all.
            signum = self.signum
            self._tell_hub_stop()
            self.finish(128 + signum, None, f"{signal_name(signum)} before the command started")
            return 128 + signum
        say(f"granted; running job {self.id}: {shlex.join(self.cmd)[:200]}")
        cool_note = self.cool_down()
        if self.cool_stopped:
            return self.end_before_start()
        self.start_pilog()
        try:
            self.child = subprocess.Popen(self.cmd, start_new_session=True)
        except OSError as e:
            say(f"could not start the command: {e}")
            self.stop_pilog()
            self.finish(127, None, f"could not start: {e}"[:TEXT_MAX])
            return 127
        if self.signum is not None and not self.stopping:
            self.stop_by_signal = True
            self.begin_stop(self.signum, f"stopped by {signal_name(self.signum)} to the runner")

        next_beat = time.monotonic() + BEAT_RUN_S
        while True:
            now = time.monotonic()
            if self.stop_by_signal and not self.told_hub_stop:
                self._tell_hub_stop()
            if self.kill_deadline is not None and not self.killed and now >= self.kill_deadline:
                say(f"command still running {KILL_WAIT_S:g} s after the stop; sending SIGKILL")
                self._killpg(signal.SIGKILL)
                self.killed = True
            if now >= next_beat:
                self.beat_running()
                next_beat = time.monotonic() + BEAT_RUN_S
                continue
            wait = max(0.01, min(0.2, next_beat - now))
            if self.kill_deadline is not None and not self.killed:
                wait = max(0.01, min(wait, self.kill_deadline - now))
            try:
                rc = self.child.wait(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                pass

        if self.stopping:
            self._reap_group()
        code = exit_code_of(rc)
        say(f"command ended with exit code {code}")
        self.stop_pilog()  # before the restore, so a service restart isn't in the numbers
        restored = self.run_restore()
        dirty_pis, hygiene_note = self.run_hygiene()
        if dirty_pis:
            restored = False
        note = "; ".join(p for p in (cool_note, self.stop_note, hygiene_note) if p) or None
        if self.stop_by_signal and not self.told_hub_stop:
            self._tell_hub_stop()
        self.finish(code, restored, note, dirty_pis=dirty_pis)
        return code

    def cool_down(self) -> str | None:
        """--cool-to: wait (holding the Pis, beating) until they are cool enough; returns a job note or None."""
        limit = getattr(self.args, "cool_to", None)
        if limit is None:
            return None
        pis = pilog.pis_for(self.needs)
        if not pis:
            return None
        next_beat = time.monotonic() + BEAT_RUN_S

        def tick() -> bool:
            nonlocal next_beat
            if self.signum is not None:
                return True
            if time.monotonic() >= next_beat:
                self.beat_running()
                next_beat = time.monotonic() + BEAT_RUN_S
                if self.stopping:  # the hub asked for a stop
                    return True
            return False

        try:
            state, note = cooldown.wait_cool(pis, limit, self.args.cool_timeout, say, tick,
                                             poll_s=_env_float("FRED_QUEUE_COOL_POLL", 20.0))
        except Exception as e:  # cooling is a nicety: never stop a test over it
            say(f"cooling: skipped ({e})")
            return None
        if state == "stopped":
            self.cool_stopped = True
            return None
        return note

    def end_before_start(self) -> int:
        signum = self.signum
        if signum is not None:
            self.stop_by_signal = True
            self._tell_hub_stop()
            code, why = 128 + signum, f"{signal_name(signum)} while cooling, before the command started"
        else:
            code, why = 143, "stopped from the hub while cooling, before the command started"
        say(why)
        self.finish(code, None, why)
        return code

    def start_pilog(self) -> None:
        if self.args.no_pilog:
            return
        pis = pilog.pis_for(self.needs)
        if not pis:
            return
        try:
            self.pilog = pilog.PiLog(pis, pilog.folder_for(self.args.log, self.id), self.args.pilog_interval, say)
            self.pilog.start()
        except Exception as e:  # the logger must never stop a test
            say(f"Pi logger off: {e}")
            self.pilog = None

    def stop_pilog(self) -> None:
        if self.pilog is None:
            return
        try:
            self.pilog.stop()
        except Exception as e:
            say(f"Pi logger: stop failed ({e})")

    def run_hygiene(self) -> tuple[list[str], str | None]:
        if getattr(self.args, "no_hygiene", False):
            return [], None
        if self.lost_warned:
            say("Pi hygiene: skipped (job was marked lost; another job may hold the Pis)")
            return [], None
        pis = pilog.pis_for(self.needs)
        if not pis:
            return [], None
        try:
            return hygiene.check_and_clean(pis, say)
        except Exception as e:  # never crash finish reporting
            say(f"Pi hygiene: skipped ({e})")
            return [], None

    def _reap_group(self) -> None:
        """After a stop, give any helpers left in the child's group until the kill deadline, then SIGKILL them."""
        deadline = self.kill_deadline or time.monotonic()
        while self._killpg(0):
            if self.killed or time.monotonic() >= deadline:
                self._killpg(signal.SIGKILL)
                return
            time.sleep(0.05)

    def beat_running(self) -> None:
        try:
            ans = self.hub.post("/api/queue/beat", self._beat_body())
        except HubDown as e:
            if not self.hub_down_said:
                say(f"hub not reachable ({e}); the command keeps running, retrying")
                self.hub_down_said = True
            return
        if self.hub_down_said:
            say("hub reachable again")
            self.hub_down_said = False
        if not ans.get("ok"):
            if not self.error_warned:
                say(f"WARNING: the hub answered {ans.get('error', 'an error')!r}; the command keeps running")
                self.error_warned = True
            return
        if ans.get("stop") and not self.stopping:
            say("stop requested on the hub; sending SIGTERM to the command")
            self.begin_stop(signal.SIGTERM, "stopped from the hub")
        if ans.get("status") == "lost" and not self.lost_warned:
            self.lost_warned = True
            bar = "!" * 72
            say(bar)
            say(f"WARNING: the hub marked job {self.id} LOST and gave its Pis to another job.")
            say("WARNING: the command keeps running (killing it may not be safe). Its results may be")
            say("WARNING: disturbed by the other job. Check the Tests tab and the Pis.")
            say(bar)

    def _tell_hub_stop(self) -> None:
        """Ctrl-C/SIGTERM while running counts as a stop: ask the hub to mark it, so the end shows as stopped."""
        try:
            self.hub.post("/api/queue/cancel", {"id": self.id, "key": self.key})
            self.told_hub_stop = True  # the hub answered; a refusal won't change on retry
        except HubDown:
            pass

    def run_restore(self) -> bool | None:
        restore = self.args.restore
        if not restore:
            return None
        say(f"restoring: {restore}")
        try:
            ok = subprocess.run(["bash", "-c", restore]).returncode == 0
        except OSError as e:
            say(f"restore could not start: {e}")
            ok = False
        say("restored" if ok else "WARNING: the restore command failed; run it by hand")
        return ok

    def finish(self, code: int, restored: bool | None, note: str | None,
               dirty_pis: list[str] | None = None) -> None:
        self.finishing = True
        body = {"id": self.id, "key": self.key, "exit_code": code, "restored": restored}
        if note:
            body["note"] = note[:TEXT_MAX]
        if dirty_pis:
            body["dirty_pis"] = dirty_pis
        deadline = time.monotonic() + FINISH_RETRY_S
        said = False
        while True:
            try:
                ans = self.hub.post("/api/queue/finish", body)
            except HubDown as e:
                if not said:
                    say(f"hub not reachable ({e}); retrying the end report for up to {FINISH_RETRY_S:g} s")
                    said = True
            else:
                if ans.get("ok"):
                    say(f"job {self.id} reported: {ans.get('status', 'finished')}, exit code {code}")
                else:
                    say(f"the hub refused the end report: {ans.get('error', 'no reason given')}")
                return
            if self.abort_finish or time.monotonic() >= deadline:
                break
            end = min(deadline, time.monotonic() + RETRY_S)
            while time.monotonic() < end and not self.abort_finish:
                time.sleep(0.05)
        restored_txt = "no restore command" if restored is None else f"restored {str(restored).lower()}"
        say(f"could not report to the hub. Final state: job {self.id} ({self.args.name}) ended with exit code "
            f"{code}, {restored_txt}. The hub will mark it lost.")


# --------------------------------------------------------------------------------------------- list, cancel


def _minutes(seconds) -> str:
    try:
        return f"{max(0, int(float(seconds) // 60))} min"
    except (TypeError, ValueError):
        return "? min"


def do_list(hub: Hub) -> int:
    try:
        state = hub.get("/api/state")
    except HubDown as e:
        say(f"hub not reachable at {hub.url} ({e})")
        return EX_HUB_DOWN
    queue = state.get("queue")
    if not isinstance(queue, dict):
        say("this hub has no test queue")
        return 1
    now = time.time()
    if queue.get("paused"):
        by = queue.get("paused_by")
        print("Queue paused" + (f" by {by}" if by else "") + ": nothing new starts.")
    dirty = queue.get("dirty_pis") or {}
    if dirty:
        parts = [f"{p} ({info.get('reason') or 'not restored'})" for p, info in dirty.items()]
        print("Dirty Pi(s) held: " + ", ".join(parts) + " — fix and run 'fred-queue resume'.")
    running = queue.get("running") or []
    waiting = queue.get("waiting") or []
    if not running and not waiting:
        print("Nothing running or waiting.")
        return 0

    def describe(job: dict) -> str:
        pis = job.get("pis") or job.get("needs") or []
        text = f"{job.get('name', '?')}  [{', '.join(pis)}]"
        if job.get("by"):
            text += f"  by {job['by']}"
        if job.get("host"):
            text += f"  on {job['host']}"
        return text

    for job in running:
        line = f"running  {job.get('id', '?')}  {_minutes(now - (job.get('start_ts') or now))} running  {describe(job)}"
        if job.get("stop_requested"):
            line += "  (stopping)"
        if job.get("progress"):
            line += f"  | {job['progress']}"
        print(line)
    for i, job in enumerate(waiting, 1):
        line = f"waiting  {job.get('id', '?')}  {_minutes(now - (job.get('queued_ts') or now))} waited  {describe(job)}"
        if job.get("waiting_for"):
            line += "  behind: " + ", ".join(job["waiting_for"])
        print(line)
    return 0


def do_cancel(hub: Hub, job_id: str) -> int:
    try:
        ans = hub.post("/api/queue/cancel", {"id": job_id})
    except HubDown as e:
        say(f"hub not reachable at {hub.url} ({e})")
        return EX_HUB_DOWN
    if not ans.get("ok"):
        say(f"the hub refused: {ans.get('error', 'no reason given')}")
        return 1
    status = ans.get("status")
    if status == "cancelled":
        say(f"job {job_id} cancelled")
    else:
        say(f"job {job_id}: stop requested (status {status})")
    return 0


def do_pause(hub: Hub, on: bool) -> int:
    try:
        ans = hub.post("/api/queue/pause", {"on": on})
    except HubDown as e:
        say(f"hub not reachable at {hub.url} ({e})")
        return EX_HUB_DOWN
    if not ans.get("ok"):
        say(f"the hub refused: {ans.get('error', 'no reason given')}")
        return 1
    say("queue paused" if ans.get("paused") else "queue resumed (any dirty-Pi holds cleared)")
    return 0


# --------------------------------------------------------------------------------------------- command line


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--hub", help=f"hub URL (default $FRED_QUEUE_HUB, else host-pi as Tailscale names it, else {LOCAL_HUB})")
    p = argparse.ArgumentParser(prog="fred-queue", description="Take a turn on the FrED Pis through the hub's queue.")
    sub = p.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run", parents=[common], help="wait for the Pis, run a command, report back",
                         usage="fred-queue run --needs NEEDS --name NAME [options] -- CMD [ARGS...]")
    run.add_argument("--needs", required=True, help="comma list: llm and/or Pi names, e.g. llm,host-pi")
    run.add_argument("--name", required=True, help="what the test is, shown on the Tests tab")
    run.add_argument("--by", default=None, help="who started it (default: your login name)")
    run.add_argument("--log", default=None, help="where the command's log is, shown on the Tests tab")
    run.add_argument("--restore", default=None, help="shell command run after the command ends, however it ends")
    run.add_argument("--progress-file", default=None, help="file whose last line is sent as progress")
    run.add_argument("--no-pilog", action="store_true",
                     help="don't log the Pis' temperature, clocks, memory and load while the command runs")
    run.add_argument("--pilog-interval", type=float, default=2.0, help="seconds between Pi log lines (default 2)")
    run.add_argument("--cool-to", type=float, default=None, metavar="C",
                     help="before the command starts, wait until every Pi it holds reads this many degrees C or less "
                          "(for short speed tests, under about 3 minutes; off by default; 60 is the resting floor)")
    run.add_argument("--cool-timeout", type=float, default=1200.0, metavar="S",
                     help="with --cool-to: start anyway after this many seconds (default 1200)")
    run.add_argument("--no-hygiene", action="store_true",
                     help="skip the post-restore check for stray dllama processes and CPU clock ceiling")
    sub.add_parser("list", parents=[common], help="show running and waiting jobs")
    cancel = sub.add_parser("cancel", parents=[common], help="cancel a waiting job or stop a running one")
    cancel.add_argument("id")
    sub.add_parser("pause", parents=[common], help="pause the queue so nothing new starts")
    sub.add_parser("resume", parents=[common], help="resume the queue and clear any dirty-Pi holds")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1:]
    parser = build_parser()
    args = parser.parse_args(argv)
    hub = Hub(args.hub or os.environ.get("FRED_QUEUE_HUB") or default_hub())
    if args.action == "list":
        return do_list(hub)
    if args.action == "cancel":
        return do_cancel(hub, args.id)
    if args.action == "pause":
        return do_pause(hub, True)
    if args.action == "resume":
        return do_pause(hub, False)
    if not cmd:
        parser.error("run needs a command after --")
    if not [n for n in args.needs.split(",") if n.strip()]:
        parser.error("--needs is empty")
    if args.pilog_interval <= 0:
        parser.error("--pilog-interval must be above 0")
    if args.cool_to is not None and not 30 <= args.cool_to <= 85:
        parser.error("--cool-to must be between 30 and 85 (a Pi never rests below about 54 C with the model loaded)")
    if args.cool_timeout <= 0:
        parser.error("--cool-timeout must be above 0")
    if args.by is None:
        try:
            args.by = getpass.getuser()
        except (KeyError, OSError):
            args.by = None
    return Runner(hub, args, cmd).run()


if __name__ == "__main__":
    sys.exit(main())

"""Tests for the fred-queue runner (fleet/queue/fred_queue.py) against a small fake hub.

The fake hub follows the API in docs/design-memos/test-queue/SPEC.md. The runner runs as a real subprocess with
real child processes; beat intervals are cut to 0.05 s through its environment overrides.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEADLINE_S = 8.0
FAKE_SSH = os.path.join(REPO, "fleet", "tests", "fake_ssh.py")
LLM_PIS = ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi"]


def wait_for(pred, timeout=DEADLINE_S, what="condition"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


class FakeHub:
    """Keeps jobs in memory. Grants at once unless auto_grant is False. `down` drops every request unanswered."""

    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}
        self.requests = []      # (method, path, x_fred, body)
        self.dropped = []       # paths of requests dropped while down
        self.auto_grant = True
        self.down = False
        self.lost = set()
        self.state_queue = None
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, data, code=200):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                with hub.lock:
                    hub.requests.append(("GET", self.path, self.headers.get("X-Fred"), None))
                    if hub.down:
                        hub.dropped.append(self.path)
                        self.close_connection = True
                        return
                    if self.path == "/api/state":
                        return self._reply({"ok": True, "queue": hub.state_queue})
                self._reply({"ok": False, "error": "not found"}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                with hub.lock:
                    hub.requests.append(("POST", self.path, self.headers.get("X-Fred"), body))
                    if hub.down:
                        hub.dropped.append(self.path)
                        self.close_connection = True  # no answer: the client sees the connection drop
                        return
                    if self.headers.get("X-Fred") != "1":
                        return self._reply({"ok": False, "error": "Missing X-Fred header."}, 403)
                    data, code = hub.handle(self.path, body)
                self._reply(data, code)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ---- the API, as the spec gives it

    def handle(self, path, body):
        if path == "/api/queue/join":
            jid = uuid.uuid4().hex[:8]
            status = "running" if self.auto_grant else "waiting"
            self.jobs[jid] = {"status": status, "key": uuid.uuid4().hex, "join": body, "grant": self.auto_grant,
                              "stop": False, "beats": [], "finish": None, "cancels": []}
            return {"ok": True, "id": jid, "key": self.jobs[jid]["key"], "status": status,
                    "pos": 2 if status == "waiting" else None}, 200
        if path == "/api/queue/pause":
            self.paused = bool(body.get("on"))
            return {"ok": True, "paused": self.paused}, 200
        job = self.jobs.get(body.get("id"))
        if job is None:
            return {"ok": False, "error": "unknown id"}, 400
        if path == "/api/queue/cancel":
            if body.get("key") not in (None, job["key"]):
                return {"ok": False, "error": "wrong key"}, 403
            job["cancels"].append(body)
            if job["status"] == "waiting":
                job["status"] = "cancelled"
            elif job["status"] == "running":
                job["stop"] = True
            return {"ok": True, "status": job["status"]}, 200
        if body.get("key") != job["key"]:
            return {"ok": False, "error": "wrong key"}, 403
        if path == "/api/queue/beat":
            job["beats"].append(body)
            if job["status"] == "waiting" and job["grant"]:
                job["status"] = "running"
            waiting = job["status"] == "waiting"
            return {"ok": True, "status": "lost" if body["id"] in self.lost else job["status"], "stop": job["stop"],
                    "pos": 2 if waiting else None,
                    "waiting_for": ["Swift 27B per-Pi slices"] if waiting else []}, 200
        if path == "/api/queue/finish":
            job["finish"] = body
            job["status"] = "stopped" if job["stop"] else ("done" if body["exit_code"] == 0 else "failed")
            return {"ok": True, "status": job["status"]}, 200
        return {"ok": False, "error": "not found"}, 404

    # ---- test controls

    def only_job(self):
        with self.lock:
            assert len(self.jobs) == 1, self.jobs
            jid = next(iter(self.jobs))
            return jid, self.jobs[jid]

    def has_job(self):
        with self.lock:
            return len(self.jobs) == 1

    def set(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def job_set(self, jid, **kw):
        with self.lock:
            self.jobs[jid].update(kw)

    def count(self, pred):
        with self.lock:
            return sum(1 for r in self.requests if pred(r))


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.hub = FakeHub()
        self.addCleanup(self.hub.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.procs = []
        self.addCleanup(self._kill_procs)
        self.ssh_dir = self.path("ssh")  # the fake ssh records each host it was asked for here; never a real Pi
        os.mkdir(self.ssh_dir)

    def _kill_procs(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.communicate()

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def start(self, child_code, *extra, hub=None, env=None, needs="llm"):
        e = {k: v for k, v in os.environ.items() if not k.startswith("FRED_QUEUE_")}
        e.update(FRED_QUEUE_BEAT_WAIT="0.05", FRED_QUEUE_BEAT_RUN="0.05", FRED_QUEUE_KILL_WAIT="5",
                 FRED_QUEUE_FINISH_RETRY="6", FRED_QUEUE_RETRY="0.05", FRED_QUEUE_TIMEOUT="2",
                 FRED_QUEUE_SSH=f"{sys.executable} {FAKE_SSH}", FRED_QUEUE_PILOG_DIR=self.path("pilog-default"),
                 FAKE_SSH_DIR=self.ssh_dir)
        e.update(env or {})
        cmd = [sys.executable, "-m", "fleet.queue.fred_queue", "run", "--hub", hub or self.hub.url,
               "--needs", needs, "--name", "unit test", "--by", "tester", *extra,
               "--", sys.executable, "-c", child_code]
        p = subprocess.Popen(cmd, cwd=REPO, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        return p

    def finish(self, p):
        out, err = p.communicate(timeout=DEADLINE_S)
        return p.returncode, out, err

    def child(self, body):
        """Python source for a child that writes the 'started' marker first, then runs body."""
        return f"import os, signal, sys, time\nopen({self.path('started')!r}, 'w').close()\n{body}"

    def wait_go(self):
        return f"while not os.path.exists({self.path('go')!r}): time.sleep(0.01)"

    def started(self):
        return os.path.exists(self.path("started"))

    def go(self):
        open(self.path("go"), "w").close()

    # ---- the cases

    def test_free_hub_runs_and_exit_code_passes_through(self):
        p = self.start(self.child("sys.exit(7)"))
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 7, err)
        self.assertTrue(self.started())
        _, job = self.hub.only_job()
        self.assertEqual(job["finish"]["exit_code"], 7)
        self.assertIsNone(job["finish"]["restored"])
        self.assertEqual(job["status"], "failed")
        join = job["join"]
        self.assertEqual(join["needs"], ["llm"])
        self.assertEqual(join["name"], "unit test")
        self.assertEqual(join["by"], "tester")
        self.assertEqual(join["host"], socket.gethostname())
        self.assertIn("-c", join["cmd"])
        self.assertLessEqual(len(join["cmd"]), 400)
        posts = [r for r in self.hub.requests if r[0] == "POST"]
        self.assertTrue(posts and all(r[2] == "1" for r in posts))

    def test_needs_list_is_split(self):
        p = self.start(self.child("pass"), needs="llm, host-pi")
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.hub.only_job()[1]["join"]["needs"], ["llm", "host-pi"])

    def test_waits_until_granted(self):
        self.hub.set(auto_grant=False)
        p = self.start(self.child("pass"))
        wait_for(self.hub.has_job, what="join")
        jid, job = self.hub.only_job()
        wait_for(lambda: len(job["beats"]) >= 3, what="three waiting beats")
        self.assertFalse(self.started(), "the command ran before the hub granted the Pis")
        self.hub.job_set(jid, grant=True)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.started())
        self.assertEqual(err.count("fred-queue: waiting, 2nd in line, behind: Swift 27B per-Pi slices"), 1, err)
        self.assertEqual(job["status"], "done")

    def test_stop_from_hub_terminates_child_and_restores(self):
        p = self.start(self.child("time.sleep(30)"), "--restore", f"touch {self.path('restored')}")
        wait_for(self.started, what="child start")
        jid, job = self.hub.only_job()
        self.hub.job_set(jid, stop=True)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 128 + signal.SIGTERM, err)
        self.assertEqual(job["finish"]["exit_code"], 128 + signal.SIGTERM)
        self.assertIs(job["finish"]["restored"], True)
        self.assertTrue(os.path.exists(self.path("restored")))
        self.assertEqual(job["status"], "stopped")

    def test_stop_escalates_to_sigkill(self):
        code = self.child("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                          f"open({self.path('ignoring')!r}, 'w').close()\ntime.sleep(30)")
        p = self.start(code, env={"FRED_QUEUE_KILL_WAIT": "0.3"})
        wait_for(lambda: os.path.exists(self.path("ignoring")), what="child ignoring SIGTERM")
        jid, job = self.hub.only_job()
        self.hub.job_set(jid, stop=True)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 128 + signal.SIGKILL, err)
        self.assertIn("SIGKILL", err)
        self.assertEqual(job["finish"]["exit_code"], 128 + signal.SIGKILL)

    def test_restore_runs_after_failure_and_reports_result(self):
        p = self.start(self.child("sys.exit(1)"), "--restore", f"touch {self.path('restored')}")
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 1, err)
        self.assertTrue(os.path.exists(self.path("restored")))
        self.assertIs(self.hub.only_job()[1]["finish"]["restored"], True)

    def test_failed_restore_reports_false(self):
        p = self.start(self.child("pass"), "--restore", "exit 3")
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIs(self.hub.only_job()[1]["finish"]["restored"], False)
        self.assertIn("restore command failed", err)

    def test_hub_down_at_join_exits_75_and_runs_nothing(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        p = self.start(self.child("pass"), hub=f"http://127.0.0.1:{port}")
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 75, err)
        self.assertFalse(self.started())
        self.assertIn("nothing was run", err)

    def test_hub_drops_mid_run_child_finishes_and_finish_is_retried(self):
        p = self.start(self.child(self.wait_go() + "\nsys.exit(3)"))
        wait_for(self.started, what="child start")
        self.hub.set(down=True)
        wait_for(lambda: "/api/queue/beat" in self.hub.dropped, what="a dropped beat")
        self.go()
        wait_for(lambda: self.hub.dropped.count("/api/queue/finish") >= 2, what="two dropped finish tries")
        self.assertIsNone(p.poll(), "runner gave up while still inside the retry window")
        self.hub.set(down=False)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 3, err)
        _, job = self.hub.only_job()
        self.assertEqual(job["finish"]["exit_code"], 3)
        self.assertIn("command keeps running", err)

    def test_hub_never_returns_prints_final_state(self):
        p = self.start(self.child(self.wait_go() + "\nsys.exit(4)"), env={"FRED_QUEUE_FINISH_RETRY": "0.3"})
        wait_for(self.started, what="child start")
        self.hub.set(down=True)
        self.go()
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 4, err)
        self.assertIn("Final state", err)
        self.assertIn("exit code 4", err)

    def test_ctrl_c_while_waiting_cancels(self):
        self.hub.set(auto_grant=False)
        p = self.start(self.child("pass"))
        wait_for(self.hub.has_job, what="join")
        jid, job = self.hub.only_job()
        wait_for(lambda: len(job["beats"]) >= 1, what="a waiting beat")
        p.send_signal(signal.SIGINT)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 130, err)
        self.assertFalse(self.started())
        self.assertEqual(job["cancels"], [{"id": jid, "key": job["key"]}])
        self.assertEqual(job["status"], "cancelled")

    def test_sigterm_while_waiting_exits_143(self):
        self.hub.set(auto_grant=False)
        p = self.start(self.child("pass"))
        wait_for(self.hub.has_job, what="join")
        _, job = self.hub.only_job()
        wait_for(lambda: len(job["beats"]) >= 1, what="a waiting beat")
        p.send_signal(signal.SIGTERM)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 143, err)
        self.assertEqual(job["status"], "cancelled")

    def test_ctrl_c_while_running_forwards_and_counts_as_stop(self):
        code = self.child(f"signal.signal(signal.SIGINT, lambda *a: (open({self.path('got-int')!r}, 'w').close(),"
                          f" sys.exit(5)))\nopen({self.path('armed')!r}, 'w').close()\ntime.sleep(30)")
        p = self.start(code, "--restore", f"touch {self.path('restored')}")
        wait_for(lambda: os.path.exists(self.path("armed")), what="child handler armed")
        p.send_signal(signal.SIGINT)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 5, err)
        self.assertTrue(os.path.exists(self.path("got-int")))
        self.assertTrue(os.path.exists(self.path("restored")))
        _, job = self.hub.only_job()
        self.assertEqual(len(job["cancels"]), 1)
        self.assertEqual(job["finish"]["exit_code"], 5)
        self.assertIn("SIGINT", job["finish"]["note"])
        self.assertEqual(job["status"], "stopped")

    def test_progress_file_last_line_is_sent(self):
        prog = self.path("progress.txt")
        with open(prog, "w") as f:
            f.write("loading\nsplit 2 of 4\n\n  \n")
        p = self.start(self.child(self.wait_go()), "--progress-file", prog)
        wait_for(self.started, what="child start")
        _, job = self.hub.only_job()
        wait_for(lambda: any(b.get("progress") == "split 2 of 4" for b in job["beats"]), what="progress beat")
        with open(prog, "a") as f:
            f.write("x" * 300 + "\n")
        wait_for(lambda: any(b.get("progress") == "x" * 120 for b in job["beats"]), what="cut progress beat")
        self.go()
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)

    def test_lost_while_running_warns_once_and_keeps_going(self):
        p = self.start(self.child(self.wait_go()))
        wait_for(self.started, what="child start")
        jid, job = self.hub.only_job()
        with self.hub.lock:
            self.hub.lost.add(jid)
            seen = len(job["beats"])
        wait_for(lambda: len(job["beats"]) >= seen + 3, what="beats after lost")
        self.assertIsNone(p.poll())
        self.go()
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err.count("marked job"), 1, err)

    def test_missing_command_exits_127_and_reports(self):
        e = {k: v for k, v in os.environ.items() if not k.startswith("FRED_QUEUE_")}
        cmd = [sys.executable, "-m", "fleet.queue.fred_queue", "run", "--hub", self.hub.url, "--needs", "llm",
               "--name", "x", "--", self.path("no-such-program")]
        p = subprocess.run(cmd, cwd=REPO, env=e, capture_output=True, text=True, timeout=DEADLINE_S)
        self.assertEqual(p.returncode, 127, p.stderr)
        self.assertEqual(self.hub.only_job()[1]["finish"]["exit_code"], 127)


    # ---- the Pi logger (fleet/queue/pilog.py), with the fake ssh

    def ssh_hosts(self):
        return sorted(f[:-4] for f in os.listdir(self.ssh_dir) if f.endswith(".pid"))

    def ssh_alive(self):
        alive = []
        for h in self.ssh_hosts():
            with open(os.path.join(self.ssh_dir, h + ".pid")) as f:
                pid = int(f.read())
            try:
                os.kill(pid, 0)
                alive.append(h)
            except ProcessLookupError:
                pass
        return alive

    def test_pilog_logs_each_pi_and_stops_before_restore(self):
        log = self.path("run.log")
        # The restore command fails if any logger is still alive, so restored=True proves the order.
        check = f"for f in {self.ssh_dir}/*.pid; do kill -0 $(cat $f) 2>/dev/null && exit 1; done; exit 0"
        p = self.start(self.child("time.sleep(0.4)"), "--log", log, "--restore", check, "--pilog-interval", "0.5",
                       needs="llm,host-pi")
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.ssh_hosts(), sorted(LLM_PIS + ["host-pi"]))
        self.assertIs(self.hub.only_job()[1]["finish"]["restored"], True, err)
        with open(os.path.join(self.ssh_dir, "hung-pi.argv")) as f:
            argv = json.load(f)
        self.assertEqual(argv[-1], "bash -s 0.5 345600")  # 48 h of samples at most
        folder = self.path("run-pilog")
        with open(os.path.join(folder, "pilog-summary.json")) as f:
            summ = json.load(f)
        self.assertEqual(sorted(summ["pis"]), sorted(LLM_PIS + ["host-pi"]))
        d = summ["pis"]["yoon-pi"]
        self.assertGreaterEqual(d["samples"], 2)
        self.assertEqual((d["avail_min"], d["cpu"], d["v3d"]), (1500.0, [90.0, 80.0, 70.0, 60.0], [500.0, 500.0]))
        self.assertIsNone(d["gpu"])
        self.assertTrue(os.path.getsize(os.path.join(folder, "pilog-isaac-pi.log")) > 0)
        self.assertFalse(os.path.exists(os.path.join(folder, "pilog-isaac-pi.err")), "empty error files are removed")
        self.assertIn("Pi logger on (", err)

    def cool_env(self, spec):
        return {"FAKE_SSH_TEMP": spec, "FAKE_SSH_TEMP_DIR": self.ssh_dir, "FRED_QUEUE_COOL_POLL": "0.05"}

    def test_cool_to_waits_until_every_pi_is_cool_then_runs(self):
        spec = ";".join(f"{n}=70|66|{58 if n != 'yoon-pi' else 62}|58" for n in LLM_PIS)
        p = self.start(self.child("pass"), "--cool-to", "60", "--no-pilog", "--no-hygiene", env=self.cool_env(spec))
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIn("cooling: waiting for", err)
        self.assertIn("cooled to 60 C", err)
        with open(os.path.join(self.ssh_dir, "yoon-pi.temp-count")) as f:
            self.assertGreaterEqual(int(f.read()), 4)  # yoon-pi read 70, 66, 62, then 58
        self.assertIn("cooled to 60 C", self.hub.only_job()[1]["finish"]["note"])

    def test_cool_to_gives_up_after_the_timeout_and_still_runs(self):
        spec = ";".join(f"{n}=75" for n in LLM_PIS)
        p = self.start(self.child("pass"), "--cool-to", "60", "--cool-timeout", "0.5", "--no-pilog", "--no-hygiene",
                       env=self.cool_env(spec))
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIn("gave up", err)
        self.assertTrue(self.started())
        self.assertIn("still 75.0 C", self.hub.only_job()[1]["finish"]["note"])

    def test_cool_to_unreadable_pi_does_not_hold_the_test(self):
        spec = ";".join(f"{n}=55" for n in LLM_PIS)
        env = self.cool_env(spec)
        env["FAKE_SSH_FAIL"] = "baran-pi"
        p = self.start(self.child("pass"), "--cool-to", "60", "--no-pilog", "--no-hygiene", env=env)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIn("could not read baran-pi", err)

    def test_cool_to_off_by_default_reads_no_temperature(self):
        p = self.start(self.child("pass"), "--no-pilog", "--no-hygiene", env=self.cool_env(""))
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("cooling", err)
        self.assertFalse(os.path.exists(os.path.join(self.ssh_dir, "hung-pi.temp-count")))

    def test_ctrl_c_while_cooling_never_starts_the_command(self):
        spec = ";".join(f"{n}=80" for n in LLM_PIS)
        p = self.start(self.child("pass"), "--cool-to", "60", "--no-pilog", "--no-hygiene", env=self.cool_env(spec))
        deadline = time.monotonic() + DEADLINE_S
        while time.monotonic() < deadline and not os.path.exists(os.path.join(self.ssh_dir, "hung-pi.temp-count")):
            time.sleep(0.02)
        p.send_signal(signal.SIGINT)
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 130, err)
        self.assertFalse(self.started())
        self.assertIn("while cooling", err)

    def test_cool_to_range_is_checked(self):
        p = self.start(self.child("pass"), "--cool-to", "20")
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 2)
        self.assertIn("--cool-to must be between", err)

    def test_pilog_unreachable_pi_warns_and_the_test_still_passes(self):
        p = self.start(self.child("time.sleep(0.2)"), "--log", self.path("r.log"), env={"FAKE_SSH_FAIL": "baran-pi"})
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIn("no samples from baran-pi (ssh: connect to host baran-pi port 22: No route to host)", err)
        with open(self.path("r-pilog/pilog-summary.json")) as f:
            summ = json.load(f)
        self.assertIsNone(summ["pis"]["baran-pi"])
        self.assertIsNotNone(summ["pis"]["hung-pi"])
        self.assertEqual(self.hub.only_job()[1]["status"], "done")

    def test_pilog_off_host_names_and_default_folder(self):
        p = self.start(self.child("pass"), "--no-pilog")
        self.assertEqual(self.finish(p)[0], 0)
        self.assertEqual(self.ssh_hosts(), [], "--no-pilog must not ssh anywhere")
        p = self.start(self.child("time.sleep(0.2)"), needs="isaac-pi,baran-pi",
                       env={"FRED_QUEUE_PILOG_HOSTS": "baran-pi=baran-wired"})
        self.assertEqual(self.finish(p)[0], 0)
        self.assertEqual(self.ssh_hosts(), ["baran-wired", "isaac-pi"])
        (folder,) = os.listdir(self.path("pilog-default"))  # no --log: <time>-<job id> under FRED_QUEUE_PILOG_DIR
        self.assertTrue(os.path.exists(self.path(f"pilog-default/{folder}/pilog-summary.json")))

    def test_pilog_dies_with_a_killed_runner(self):
        self.addCleanup(self.go)  # the orphaned test command holds the output pipe until it may exit
        p = self.start(self.child(self.wait_go()), "--log", self.path("k.log"))
        wait_for(lambda: len(self.ssh_alive()) == 4, what="four loggers")
        p.kill()
        wait_for(lambda: not self.ssh_alive(), what="loggers to end after the runner was killed")

    # ---- post-restore Pi hygiene (fleet/queue/hygiene.py)

    def test_hygiene_cleaned_leftover_warns_and_notes_without_dirty_hold(self):
        p = self.start(self.child("pass"), "--no-pilog",
                       env={"FAKE_SSH_HYGIENE": "hung-pi=CLEANED dllama=156183;isaac-pi=CLEANED dllama=774198"})
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        fin = self.hub.only_job()[1]["finish"]
        self.assertNotIn("dirty_pis", fin)
        self.assertIn("cleaned leftover hung-pi (dllama=156183)", fin["note"])
        self.assertIn("isaac-pi (dllama=774198)", fin["note"])
        self.assertIn("killed leftover dllama=156183 on hung-pi", err)

    def test_hygiene_confirmed_dirty_marks_not_restored_and_reports_dirty_pis(self):
        p = self.start(self.child("pass"), "--no-pilog", "--restore", "true",
                       env={"FAKE_SSH_HYGIENE": "hung-pi=DIRTY cpu_cap=1500000"})
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        fin = self.hub.only_job()[1]["finish"]
        self.assertIs(fin["restored"], False)
        self.assertEqual(fin["dirty_pis"], ["hung-pi"])
        self.assertIn("dirty Pi: hung-pi (cpu_cap=1500000)", fin["note"])
        self.assertIn("hung-pi still dirty", err)

    def test_hygiene_unreachable_pi_warns_without_marking_dirty(self):
        p = self.start(self.child("pass"), "--no-pilog", env={"FAKE_SSH_FAIL": "baran-pi"})
        rc, _, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        fin = self.hub.only_job()[1]["finish"]
        self.assertNotIn("dirty_pis", fin)
        self.assertIsNone(fin["restored"])
        self.assertIn("couldn't check baran-pi", err)

    def test_hygiene_skipped_when_lost_or_disabled(self):
        hdir = self.path("hyg")
        os.mkdir(hdir)
        p = self.start(self.child("pass"), "--no-pilog", "--no-hygiene", env={"FAKE_SSH_HYGIENE_DIR": hdir})
        self.assertEqual(self.finish(p)[0], 0)
        self.assertEqual(os.listdir(hdir), [])

        os.unlink(self.path("started"))
        p2 = self.start(self.child(self.wait_go()), "--no-pilog", env={"FAKE_SSH_HYGIENE_DIR": hdir})
        wait_for(self.started, what="child start")
        jid = [k for k in self.hub.jobs if self.hub.jobs[k]["finish"] is None][0]
        with self.hub.lock:
            self.hub.lost.add(jid)
            seen = len(self.hub.jobs[jid]["beats"])
        wait_for(lambda: len(self.hub.jobs[jid]["beats"]) >= seen + 2, what="lost beat")
        self.go()
        rc, _, err = self.finish(p2)
        self.assertEqual(rc, 0, err)
        self.assertIn("Pi hygiene: skipped (job was marked lost", err)
        self.assertEqual(os.listdir(hdir), [])


class PiLogSummaryTest(unittest.TestCase):
    def test_summary_columns(self):
        from fleet.queue import pilog
        rows = [{"t": 1000.0 + 10 * i, "temp": str(t), "thr": thr, "avail": "900", "swap": "5", "si": "0.5", "so": "0",
                 "maj": "3", "cpu0": "100", "cpu1": "50", "cpu2": "0", "cpu3": "0", "gpu": "40", "v3d": v3d,
                 "volt": "0.85", "rx": "1", "tx": "2"}
                for i, (t, thr, v3d) in enumerate([(50, "0x0", "500"), (70, "0x8", "750"), (80, "0x50000", "750"),
                                                   (82, "0x2", "500")])]
        d = pilog.summary(rows, end=1030.0 + 5)
        self.assertEqual(d["peak"], 82.0)
        self.assertEqual(d["steady"], 70.5)       # all four rows fall in the last 120 s
        self.assertEqual(d["thr_pct"], 50)        # only "now" flags (0xE) count, not the sticky 0x50000
        self.assertEqual(d["v3d"], [500.0, 750.0])
        self.assertEqual((d["si"], d["maj"], d["rx"], d["tx"]), (2.0, 12, 4.0, 8.0))
        self.assertEqual(d["cpu"], [100.0, 50.0, 0.0, 0.0])
        self.assertIsNone(pilog.summary([], end=0))
        self.assertEqual(pilog.pis_for(["llm", "host-pi"]), ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi", "host-pi"])
        self.assertEqual(str(pilog.folder_for("/x/run.log", "j1")), "/x/run-pilog")


class DefaultHubTest(unittest.TestCase):
    """Without --hub or $FRED_QUEUE_HUB the address comes from Tailscale, not from the repo."""

    def run_with(self, stdout=None, error=None):
        from unittest import mock
        from fleet.queue import fred_queue
        res = subprocess.CompletedProcess(["tailscale"], 0, stdout=stdout or "", stderr="")
        with mock.patch.object(fred_queue.subprocess, "run", side_effect=error, return_value=res):
            return fred_queue.default_hub(), fred_queue.LOCAL_HUB

    def test_uses_the_name_tailscale_gives_host_pi(self):
        peers = {"k1": {"HostName": "isaac-pi", "DNSName": "isaac-pi.example.ts.net."},
                 "k2": {"HostName": "host-pi", "DNSName": "host-pi.example.ts.net."}}
        got, _ = self.run_with(json.dumps({"Self": {"HostName": "jarvis", "DNSName": "jarvis.example.ts.net."},
                                           "Peer": peers}))
        self.assertEqual(got, "https://host-pi.example.ts.net")

    def test_on_host_pi_itself_it_reads_self(self):
        got, _ = self.run_with(json.dumps({"Self": {"HostName": "host-pi", "DNSName": "host-pi.example.ts.net."}}))
        self.assertEqual(got, "https://host-pi.example.ts.net")

    def test_falls_back_to_the_local_hub(self):
        for kw in ({"stdout": ""}, {"stdout": "not json"}, {"stdout": json.dumps({"Peer": {}})},
                   {"error": FileNotFoundError("no tailscale")}):
            got, local = self.run_with(**kw)
            self.assertEqual(got, local, kw)

    def test_the_repo_does_not_name_the_tailnet(self):
        src = open(os.path.join(REPO, "fleet", "queue", "fred_queue.py"), encoding="utf-8").read()
        self.assertNotIn(".ts.net", src.replace("host-pi.example.ts.net", ""))


class ListCancelTest(unittest.TestCase):
    def setUp(self):
        self.hub = FakeHub()
        self.addCleanup(self.hub.close)

    def cli(self, *args):
        e = {k: v for k, v in os.environ.items() if not k.startswith("FRED_QUEUE_")}
        e["FRED_QUEUE_HUB"] = self.hub.url  # also checks the environment fallback for the hub URL
        return subprocess.run([sys.executable, "-m", "fleet.queue.fred_queue", *args], cwd=REPO, env=e,
                              capture_output=True, text=True, timeout=DEADLINE_S)

    def test_list_prints_running_and_waiting(self):
        now = time.time()
        self.hub.state_queue = {
            "paused": False, "paused_by": None,
            "running": [{"id": "aaaa1111", "name": "Swift 27B per-Pi slices", "needs": ["llm"],
                         "pis": ["hung-pi", "isaac-pi"], "by": "Claude", "host": "jarvis",
                         "start_ts": now - 600, "progress": "split 2 of 4"}],
            "waiting": [{"id": "bbbb2222", "name": "GPU check", "needs": ["hung-pi"], "pis": ["hung-pi"],
                         "queued_ts": now - 125, "waiting_for": ["Swift 27B per-Pi slices"]}],
            "recent": [], "can_manage": False, "lost_s": {"waiting": 60, "running": 180},
        }
        p = self.cli("list")
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.strip().splitlines()
        self.assertEqual(len(lines), 2, p.stdout)
        self.assertTrue(lines[0].startswith("running  aaaa1111  10 min"), lines[0])
        self.assertIn("split 2 of 4", lines[0])
        self.assertTrue(lines[1].startswith("waiting  bbbb2222  2 min"), lines[1])
        self.assertIn("behind: Swift 27B per-Pi slices", lines[1])

    def test_list_empty(self):
        self.hub.state_queue = {"paused": True, "paused_by": "Hung", "running": [], "waiting": []}
        p = self.cli("list")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("paused by Hung", p.stdout)
        self.assertIn("Nothing running or waiting", p.stdout)

    def test_cancel_posts_id_without_key(self):
        self.hub.auto_grant = False
        with self.hub.lock:
            data, _ = self.hub.handle("/api/queue/join", {"name": "x", "needs": ["llm"]})
        p = self.cli("cancel", data["id"])
        self.assertEqual(p.returncode, 0, p.stderr)
        job = self.hub.jobs[data["id"]]
        self.assertEqual(job["cancels"], [{"id": data["id"]}])
        self.assertEqual(job["status"], "cancelled")

    def test_cancel_unknown_id_fails(self):
        p = self.cli("cancel", "nope")
        self.assertEqual(p.returncode, 1)
        self.assertIn("unknown id", p.stderr)

    def test_list_shows_dirty_pis_and_pause_resume_cli(self):
        self.hub.state_queue = {"paused": False, "paused_by": None,
                                "dirty_pis": {"hung-pi": {"reason": "cpu_cap=1500000"}},
                                "running": [], "waiting": []}
        p = self.cli("list")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Dirty Pi(s) held: hung-pi (cpu_cap=1500000)", p.stdout)
        p1 = self.cli("pause")
        self.assertEqual(p1.returncode, 0, p1.stderr)
        self.assertIn("queue paused", p1.stderr)
        p2 = self.cli("resume")
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertIn("queue resumed", p2.stderr)


if __name__ == "__main__":
    unittest.main()

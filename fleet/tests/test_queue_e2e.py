"""End to end: the real hub HTTP server (Hub + make_handler) and the real fred-queue runner as a subprocess.
Two tests that both need the LLM Pis must run one after the other; a host-pi test runs beside them; Stop from
the page reaches the runner; the restore command runs. No MQTT, no Pis."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from fleet.hub.hub import Hub, make_handler

ROOT = Path(__file__).resolve().parents[2]
DEADLINE_S = 20


def wait_for(cond, what, timeout=DEADLINE_S):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class QueueEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        roles = self.tmp / "roles.toml"
        roles.write_text('default_role = "operator"\n')
        self.hub = Hub(str(self.tmp / "hub.sqlite"))
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.hub, str(roles), self.tmp, kiosk=False))
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        self.srv.shutdown()
        self.srv.server_close()

    def state(self):
        with urllib.request.urlopen(self.url + "/api/state", timeout=5) as r:
            return json.load(r)["queue"]

    def post(self, path, body):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-Fred": "1"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            return json.load(e)

    def runner(self, name, needs, gate, extra=(), extra_env=None):
        """A runner whose test waits until the file `gate` exists, then exits 0. Writes <gate>.started first."""
        child = ("import pathlib,sys,time;g=pathlib.Path(sys.argv[1]);"
                 "pathlib.Path(sys.argv[1]+'.started').touch()\n"
                 "while not g.exists(): time.sleep(0.05)")
        env = {**os.environ, "FRED_QUEUE_BEAT_WAIT": "0.1", "FRED_QUEUE_BEAT_RUN": "0.1",
               "FRED_QUEUE_STOP_GRACE": "2", "PYTHONPATH": str(ROOT),
               # The Pi logger runs against the fake ssh, never a real Pi.
               "FRED_QUEUE_SSH": f"{sys.executable} {ROOT / 'fleet/tests/fake_ssh.py'}",
               "FRED_QUEUE_PILOG_DIR": str(self.tmp / "pilog")}
        if extra_env:
            env.update(extra_env)
        p = subprocess.Popen([sys.executable, "-m", "fleet.queue.fred_queue", "run", "--hub", self.url,
                              "--needs", needs, "--name", name, "--by", "e2e test", *extra, "--",
                              sys.executable, "-c", child, str(gate)],
                             cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        return p

    def test_two_llm_tests_take_turns_and_a_host_pi_test_runs_beside(self):
        ga, gb, gc = self.tmp / "a", self.tmp / "b", self.tmp / "c"
        a = self.runner("A", "llm", ga)
        wait_for(lambda: Path(str(ga) + ".started").exists(), "A to start")
        b = self.runner("B", "llm", gb)
        c = self.runner("C", "host-pi", gc)
        wait_for(lambda: Path(str(gc) + ".started").exists(), "C (host-pi) to start beside A")
        q = wait_for(lambda: (lambda s: s if s["waiting"] else None)(self.state()), "B to wait")
        self.assertEqual([j["name"] for j in q["waiting"]], ["B"])
        self.assertIn("A", q["waiting"][0]["waiting_for"])
        self.assertFalse(Path(str(gb) + ".started").exists(), "B must not start while A holds the LLM Pis")
        ga.touch()
        self.assertEqual(a.wait(DEADLINE_S), 0)
        wait_for(lambda: Path(str(gb) + ".started").exists(), "B to start after A")
        gb.touch(), gc.touch()
        self.assertEqual(b.wait(DEADLINE_S), 0)
        self.assertEqual(c.wait(DEADLINE_S), 0)
        hist = wait_for(lambda: (lambda r: r if len(r["jobs"]) == 3 else None)(
            json.load(urllib.request.urlopen(self.url + "/api/queue/history?days=1", timeout=5))), "3 finished")
        self.assertEqual({j["name"]: j["status"] for j in hist["jobs"]}, {"A": "done", "B": "done", "C": "done"})
        self.assertNotIn("key", json.dumps(hist))

    def test_stop_from_the_page_reaches_the_runner_and_restore_runs(self):
        gate, mark = self.tmp / "never", self.tmp / "restored"
        p = self.runner("Long", "llm", gate, extra=("--restore", f"touch {mark}"))
        wait_for(lambda: Path(str(gate) + ".started").exists(), "the test to start")
        job = self.state()["running"][0]
        r = self.post("/api/queue/cancel", {"id": job["id"]})
        self.assertTrue(r["ok"], r)
        p.wait(DEADLINE_S)
        self.assertTrue(mark.exists(), "restore command must run after Stop")
        hist = json.load(urllib.request.urlopen(self.url + "/api/queue/history?days=1", timeout=5))
        self.assertEqual(hist["jobs"][0]["status"], "stopped")
        self.assertIs(hist["jobs"][0]["restored"], True)

    def test_bridge_logs_jobs_whose_runner_has_no_logger_and_keeps_the_order(self):
        from fleet.queue import pilog
        os.environ["FRED_QUEUE_SSH"] = f"{sys.executable} {ROOT / 'fleet/tests/fake_ssh.py'}"  # never a real Pi
        self.addCleanup(os.environ.pop, "FRED_QUEUE_SSH")
        ga, gb = self.tmp / "a", self.tmp / "b"
        a = self.runner("A", "llm", ga, extra=("--no-pilog", "--log", str(self.tmp / "a.log")))  # like an old runner
        wait_for(lambda: Path(str(ga) + ".started").exists(), "A to start")
        b = self.runner("B", "llm,host-pi", gb, extra=("--no-pilog", "--log", str(self.tmp / "b.log")))
        q = wait_for(lambda: (lambda s: s if s["waiting"] else None)(self.state()), "B to wait")
        ids = [q["running"][0]["id"], q["waiting"][0]["id"]]
        said, done = [], {}
        t = threading.Thread(target=lambda: done.setdefault("rc", pilog.watch(self.url, ids, 0.5, 0.05, said.append)))
        t.start()
        wait_for(lambda: any("starting the Pi logger" in m for m in said), "the bridge to log A")
        ga.touch()
        wait_for(lambda: Path(str(gb) + ".started").exists(), "B to start after A")
        wait_for(lambda: sum("starting the Pi logger" in m for m in said) == 2, "the bridge to log B")
        gb.touch()
        self.assertEqual((a.wait(DEADLINE_S), b.wait(DEADLINE_S)), (0, 0))
        t.join(DEADLINE_S)
        self.assertEqual(done.get("rc"), 0, said)
        with open(self.tmp / "a-pilog" / "pilog-summary.json") as f:
            self.assertEqual(sorted(json.load(f)["pis"]), ["baran-pi", "hung-pi", "isaac-pi", "yoon-pi"])
        with open(self.tmp / "b-pilog" / "pilog-summary.json") as f:
            self.assertIn("host-pi", json.load(f)["pis"])
        hist = json.load(urllib.request.urlopen(self.url + "/api/queue/history?days=1", timeout=5))
        order = sorted(hist["jobs"], key=lambda j: j["start_ts"])
        self.assertEqual([j["name"] for j in order], ["A", "B"])

    def test_kiosk_can_look_but_not_queue(self):
        kiosk = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.hub, str(self.tmp / "none.toml"), self.tmp,
                                                                     kiosk=True))
        threading.Thread(target=kiosk.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{kiosk.server_address[1]}"
            req = urllib.request.Request(url + "/api/queue/join", data=b'{"name":"x","needs":["llm"]}', method="POST",
                                         headers={"X-Fred": "1"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(e.exception.code, 403)
            with urllib.request.urlopen(url + "/api/state", timeout=5) as r:
                self.assertIn("queue", json.load(r))
        finally:
            kiosk.shutdown()
            kiosk.server_close()

    def test_dirty_pi_holds_next_llm_job_until_resumed(self):
        ga, gb, gc = self.tmp / "a", self.tmp / "b", self.tmp / "c"
        a = self.runner("A", "llm", ga, extra=("--no-pilog",),
                        extra_env={"FAKE_SSH_HYGIENE": "hung-pi=DIRTY cpu_cap=1500000"})
        wait_for(lambda: Path(str(ga) + ".started").exists(), "A to start")
        b = self.runner("B", "llm", gb, extra=("--no-pilog",))
        wait_for(lambda: self.state()["waiting"], "B to wait behind A")
        ga.touch()
        self.assertEqual(a.wait(DEADLINE_S), 0)
        q = wait_for(lambda: (lambda s: s if s.get("dirty_pis") else None)(self.state()), "hung-pi marked dirty")
        self.assertIn("hung-pi", q["dirty_pis"])
        self.assertFalse(Path(str(gb) + ".started").exists(), "B must not start while hung-pi is dirty")
        self.assertIn("dirty Pi: hung-pi", q["waiting"][0]["waiting_for"])
        # Unrelated host-pi job still runs beside the dirty FrED Pi.
        c = self.runner("C", "host-pi", gc, extra=("--no-pilog",))
        wait_for(lambda: Path(str(gc) + ".started").exists(), "C (host-pi) to run despite dirty hung-pi")
        gc.touch()
        self.assertEqual(c.wait(DEADLINE_S), 0)
        # Resuming clears dirty_pis and lets B start and finish.
        r = self.post("/api/queue/pause", {"on": False})
        self.assertTrue(r["ok"], r)
        wait_for(lambda: Path(str(gb) + ".started").exists(), "B to start after Resume")
        gb.touch()
        self.assertEqual(b.wait(DEADLINE_S), 0)
        self.assertEqual(self.state()["dirty_pis"], {})


if __name__ == "__main__":
    unittest.main()

"""Tests for the Pi test queue (fleet/hub/test_queue.py). In-memory sqlite and a hand-moved clock: no sleeps,
no network, no Pi."""
import json
import sqlite3
import threading
import unittest

from fleet import common as C
from fleet.hub import test_queue as TQ
from fleet.hub.test_queue import TestQueue

ADMIN = {"user": "Hung", "login": "hung@example.com", "role": "admin"}
OPERATOR = {"user": "Isaac", "login": "isaac@example.com", "role": "operator"}
VIEWER = {"user": "unknown", "login": None, "role": "viewer"}      # a Pi or jarvis, no Tailscale identity
KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}
LLM = list(C.FRED_MACHINES)


class Clock:
    def __init__(self, t=1_796_400_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class QueueCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.loads = {}
        self.audits = []
        self.q = TestQueue(sqlite3.connect(":memory:"), threading.Lock(), clock=self.clock,
                           pis_load=lambda: dict(self.loads),
                           audit=lambda *a: self.audits.append(a))

    def join(self, name, needs, me=VIEWER, **extra):
        r = self.q.join(me, {"name": name, "needs": needs, **extra})
        self.assertTrue(r["ok"], r)
        return r

    def beat(self, job, **extra):
        return self.q.beat(VIEWER, {"id": job["id"], "key": job["key"], **extra})

    def finish(self, job, code=0, **extra):
        return self.q.finish(VIEWER, {"id": job["id"], "key": job["key"], "exit_code": code, **extra})

    def status(self, job):
        v = self.q.view(VIEWER)
        for j in v["running"] + v["waiting"] + v["recent"]:
            if j["id"] == job["id"]:
                return j["status"]
        return None

    def waiting(self):
        return self.q.view(VIEWER)["waiting"]


class StartAndOrder(QueueCase):
    def test_join_starts_at_once_when_free(self):
        a = self.join("Swift 27B slices", ["llm"], by="Claude: 27B thread", host="jarvis")
        self.assertEqual(a["status"], "running")
        self.assertIsNone(a["pos"])
        self.assertEqual(len(a["key"]), 32)
        int(a["key"], 16)
        job = self.q.view(VIEWER)["running"][0]
        self.assertEqual(job["pis"], LLM)
        self.assertEqual(job["needs"], ["llm"])
        self.assertEqual(job["start_ts"], self.clock.t)
        self.assertEqual(job["by"], "Claude: 27B thread")
        self.assertEqual(job["user"], "unknown")

    def test_second_llm_job_waits_and_says_what_for(self):
        self.join("A", ["llm"])
        b = self.join("B", ["llm"])
        self.assertEqual((b["status"], b["pos"], b["waiting_for"]), ("waiting", 1, ["A"]))
        r = self.beat(b)
        self.assertEqual((r["status"], r["pos"], r["waiting_for"], r["stop"]), ("waiting", 1, ["A"], False))
        self.assertEqual(self.waiting()[0]["waiting_for"], ["A"])

    def test_one_pi_overlap_is_a_conflict(self):
        self.join("A", ["llm"])
        b = self.join("B", ["yoon-pi"])
        self.assertEqual(b["status"], "waiting")

    def test_host_pi_job_runs_beside_llm_job(self):
        self.join("A", ["llm"])
        b = self.join("E2E", ["host-pi"])
        self.assertEqual(b["status"], "running")
        self.assertEqual(len(self.q.view(VIEWER)["running"]), 2)

    def test_no_overtaking_on_shared_pis(self):
        a = self.join("A", ["llm"])
        b = self.join("B", ["llm", "host-pi"])
        c = self.join("C", ["host-pi"])
        self.assertEqual(b["status"], "waiting")
        self.assertEqual((c["status"], c["pos"], c["waiting_for"]), ("waiting", 2, ["B"]))
        self.assertEqual(self.finish(a)["status"], "done")
        self.assertEqual(self.status(b), "running")
        self.assertEqual(self.beat(c)["waiting_for"], ["B"])
        self.finish(b)
        self.assertEqual(self.status(c), "running")

    def test_needs_expand_and_dedupe(self):
        self.join("A", ["LLM", "hung-pi", "host-pi"])
        job = self.q.view(VIEWER)["running"][0]
        self.assertEqual(job["needs"], ["llm", "hung-pi", "host-pi"])
        self.assertEqual(job["pis"], list(C.FLEET))

    def test_first_moves_a_job_to_the_front(self):
        a = self.join("A", ["llm"])
        self.join("B", ["llm"])
        c = self.join("C", ["llm"])
        r = self.q.first(VIEWER, {"id": c["id"]})
        self.assertEqual((r["ok"], r["http"]), (False, 403))
        self.assertTrue(self.q.first(OPERATOR, {"id": c["id"]})["ok"])
        self.assertEqual([j["name"] for j in self.waiting()], ["C", "B"])
        self.assertEqual([j["pos"] for j in self.waiting()], [1, 2])
        self.finish(a)
        self.assertEqual(self.status(c), "running")
        self.assertEqual(self.q.first(ADMIN, {"id": a["id"]})["http"], 400)
        self.assertTrue(any(x[2] == "queue_first" for x in self.audits))

    def test_pause_blocks_new_starts_but_running_carries_on(self):
        a = self.join("A", ["llm"])
        self.assertEqual(self.q.pause(VIEWER, {"on": True})["http"], 403)
        self.assertEqual(self.q.pause(OPERATOR, {"on": "yes"})["http"], 400)
        self.assertEqual(self.q.pause(OPERATOR, {"on": True}), {"ok": True, "paused": True})
        b = self.join("B", ["host-pi"])
        self.assertEqual(b["status"], "waiting")
        v = self.q.view(VIEWER)
        self.assertEqual((v["paused"], v["paused_by"]), (True, "Isaac"))
        self.assertEqual(self.status(a), "running")
        self.q.pause(ADMIN, {"on": False})
        self.assertEqual(self.status(b), "running")
        self.assertIsNone(self.q.view(VIEWER)["paused_by"])


class Heartbeats(QueueCase):
    def test_waiting_job_lost_after_60s_without_beat(self):
        a = self.join("A", ["llm"])
        b = self.join("B", ["llm"])
        self.clock.advance(TQ.WAIT_LOST_S - 1)
        self.beat(a)
        self.assertEqual(self.status(b), "waiting")
        self.clock.advance(2)
        self.assertEqual(self.status(b), "lost")
        self.assertEqual(self.status(a), "running")
        self.assertEqual(self.beat(b)["status"], "lost")     # a lost waiting job stays lost

    def test_running_job_lost_after_180s_frees_pis_and_next_starts(self):
        a = self.join("A", ["llm"])
        b = self.join("B", ["llm"])
        for _ in range(4):
            self.clock.advance(45)
            self.assertEqual(self.beat(b)["status"], "waiting")
        self.clock.advance(1)                                 # 181 s since A's last beat
        self.assertEqual(self.beat(b)["status"], "running")
        self.assertEqual(self.status(a), "lost")

    def test_late_beat_before_anyone_noticed_still_counts(self):
        a = self.join("A", ["llm"])
        self.clock.advance(TQ.RUN_LOST_S + 30)
        self.assertEqual(self.beat(a)["status"], "running")

    def test_lost_running_job_revives_on_late_beat_if_pis_free(self):
        a = self.join("A", ["llm"])
        self.clock.advance(TQ.RUN_LOST_S + 1)
        self.assertEqual(self.status(a), "lost")
        r = self.beat(a, progress="split 3 of 4")
        self.assertEqual(r["status"], "running")
        job = self.q.view(VIEWER)["running"][0]
        self.assertIsNone(job["end_ts"])
        self.assertEqual(job["progress"], "split 3 of 4")

    def test_lost_running_job_stays_lost_if_pis_taken(self):
        a = self.join("A", ["llm"])
        b = self.join("B", ["hung-pi"])
        for _ in range(4):
            self.clock.advance(45)
            self.beat(b)
        self.clock.advance(1)
        self.q.tick()
        self.assertEqual(self.status(b), "running")
        r = self.beat(a)
        self.assertEqual(r["status"], "lost")
        self.assertEqual(self.finish(a, 0, restored=True)["status"], "lost")
        lost = [j for j in self.q.view(VIEWER)["recent"] if j["id"] == a["id"]][0]
        self.assertEqual((lost["exit_code"], lost["restored"]), (0, True))

    def test_finish_after_loss_with_pis_free_counts_as_done(self):
        a = self.join("A", ["llm"])
        self.clock.advance(TQ.RUN_LOST_S + 1)
        self.q.tick()
        self.assertEqual(self.finish(a, 0)["status"], "done")


class StopAndFinish(QueueCase):
    def test_finish_exit_codes(self):
        a = self.join("A", ["hung-pi"])
        b = self.join("B", ["isaac-pi"])
        self.assertEqual(self.finish(a, 0)["status"], "done")
        self.assertEqual(self.finish(b, 1, note="assert failed")["status"], "failed")
        self.assertEqual(self.finish(b, 1)["status"], "failed")      # a repeated finish is harmless
        self.assertEqual(self.q.finish(VIEWER, {"id": a["id"], "key": a["key"], "exit_code": "0"})["http"], 400)

    def test_finish_waiting_job_is_refused(self):
        self.join("A", ["llm"])
        b = self.join("B", ["llm"])
        r = self.finish(b, 0)
        self.assertEqual((r["ok"], r["http"]), (False, 400))

    def test_stop_flow(self):
        a = self.join("A", ["llm"], restore="systemctl start fred-llm-api")
        r = self.q.cancel(OPERATOR, {"id": a["id"]})
        self.assertEqual(r, {"ok": True, "status": "running", "stop": True})
        self.assertTrue(self.beat(a)["stop"])
        self.assertEqual(self.finish(a, -15, restored=True)["status"], "stopped")
        job = self.q.view(VIEWER)["recent"][0]
        self.assertEqual((job["stopped_by"], job["restored"], job["exit_code"]), ("Isaac", True, -15))
        self.assertTrue(any(x[2] == "queue_stop" for x in self.audits))
        self.assertEqual(self.q.cancel(OPERATOR, {"id": a["id"]})["http"], 400)

    def test_runner_ctrl_c_as_stop(self):
        a = self.join("A", ["llm"], by="Claude: test")
        self.assertTrue(self.q.cancel(VIEWER, {"id": a["id"], "key": a["key"]})["stop"])
        self.assertEqual(self.finish(a, 130)["status"], "stopped")
        b = self.join("B", ["llm"])
        self.assertEqual(self.finish(b, 130, stopped=True)["status"], "stopped")
        stopped_by = [j["stopped_by"] for j in self.q.view(VIEWER)["recent"]]
        self.assertEqual(stopped_by, ["unknown", "Claude: test"])

    def test_viewer_cannot_cancel_anothers_job_but_key_holder_can(self):
        self.join("A", ["llm"])
        b = self.join("B", ["llm"])
        r = self.q.cancel(VIEWER, {"id": b["id"]})
        self.assertEqual((r["ok"], r["http"]), (False, 403))
        self.assertEqual(self.q.cancel(KIOSK, {"id": b["id"]})["http"], 403)
        r = self.q.cancel(VIEWER, {"id": b["id"], "key": b["key"]})
        self.assertEqual(r["status"], "cancelled")
        self.assertEqual(self.status(b), "cancelled")
        self.assertEqual(self.beat(b)["status"], "cancelled")

    def test_cancel_lets_the_next_job_start(self):
        self.join("A", ["llm"])
        b = self.join("B", ["llm", "host-pi"])
        c = self.join("C", ["host-pi"])
        self.q.cancel(ADMIN, {"id": b["id"]})
        self.assertEqual(self.status(c), "running")

    def test_wrong_key_and_unknown_id(self):
        a = self.join("A", ["llm"])
        bad = {"id": a["id"], "key": "0" * 32}
        self.assertEqual(self.q.beat(VIEWER, bad)["http"], 403)
        self.assertEqual(self.q.finish(VIEWER, {**bad, "exit_code": 0})["http"], 403)
        self.assertEqual(self.q.cancel(VIEWER, bad)["http"], 403)
        self.assertEqual(self.q.beat(VIEWER, {"id": a["id"]})["http"], 403)
        r = self.q.beat(VIEWER, {"id": "nope", "key": a["key"]})
        self.assertEqual((r["ok"], r["http"]), (False, 400))
        self.assertIn("error", r)
        self.assertEqual(self.q.cancel(OPERATOR, bad)["stop"], True)   # an operator may, key or not
        self.assertEqual(self.q.beat(KIOSK, {"id": a["id"], "key": a["key"]})["http"], 403)


class Checks(QueueCase):
    def test_kiosk_cannot_join(self):
        r = self.q.join(KIOSK, {"name": "A", "needs": ["llm"]})
        self.assertEqual((r["ok"], r["http"]), (False, 403))

    def test_input_checks(self):
        for body in ({"name": "", "needs": ["llm"]}, {"name": "x" * 81, "needs": ["llm"]},
                     {"name": "A", "needs": []}, {"name": "A", "needs": ["gpu"]}, {"name": "A"},
                     {"name": "A", "needs": ["llm"], "cmd": 5}, "not a dict"):
            r = self.q.join(VIEWER, body)
            self.assertEqual((r["ok"], r["http"]), (False, 400), body)
        self.join("A", ["llm"], cmd="c" * 1000, progress="p" * 500)
        job = self.q.view(VIEWER)["running"][0]
        self.assertEqual((len(job["cmd"]), len(job["progress"])), (400, 400))

    def test_at_most_50_waiting(self):
        self.join("A", ["llm"])
        for i in range(TQ.MAX_WAITING):
            self.join(f"W{i}", ["llm"])
        r = self.q.join(VIEWER, {"name": "one too many", "needs": ["llm"]})
        self.assertEqual((r["ok"], r["http"]), (False, 400))

    def test_prev_took_s(self):
        for took, code in ((100, 0), (200, 1), (300, 0), (400, 0)):
            j = self.join("Nightly", ["hung-pi"])
            self.clock.advance(took)
            self.finish(j, code)
        s = self.join("Nightly", ["hung-pi"])
        self.q.cancel(ADMIN, {"id": s["id"]})
        self.finish(s, 143)                                          # stopped: not counted
        self.join("Other", ["hung-pi"])
        n = self.join("Nightly", ["hung-pi"])
        self.assertEqual(n["status"], "waiting")
        self.assertEqual(self.waiting()[0]["prev_took_s"], [400.0, 300.0, 200.0])
        self.assertEqual(self.q.view(VIEWER)["running"][0]["prev_took_s"], [])

    def test_unqueued_busy_pis(self):
        self.loads = {"hung-pi": 3.1, "isaac-pi": None, "host-pi": 0.4, "yoon-pi": 2.0}
        v = self.q.view(VIEWER)
        self.assertEqual(v["unqueued"], [{"pi": "hung-pi", "load1": 3.1}, {"pi": "yoon-pi", "load1": 2.0}])
        self.join("A", ["llm"])
        self.assertEqual(self.q.view(VIEWER)["unqueued"], [])

    def test_key_and_login_never_shown(self):
        a = self.join("A", ["llm"], me=ADMIN)
        b = self.join("B", ["llm"], me=ADMIN)
        self.finish(a)
        out = json.dumps([self.q.view(ADMIN), self.q.history(7), self.beat(b), self.q.cancel(ADMIN, {"id": b["id"]})])
        for secret in (a["key"], b["key"], "job_key", ADMIN["login"]):
            self.assertNotIn(secret, out)

    def test_view_shape(self):
        v = self.q.view(OPERATOR)
        self.assertTrue(v["can_manage"])
        self.assertFalse(self.q.view(KIOSK)["can_manage"])
        self.assertEqual(v["lost_s"], {"waiting": 60, "running": 180})
        for k in ("paused", "paused_by", "running", "waiting", "recent", "unqueued"):
            self.assertIn(k, v)
        a = self.join("A", ["llm"])
        job = self.q.view(VIEWER)["running"][0]
        self.assertEqual(set(job), {"id", "name", "needs", "pis", "by", "user", "host", "cmd", "log", "status",
                                    "pos", "queued_ts", "start_ts", "end_ts", "beat_ts", "exit_code",
                                    "stop_requested", "stopped_by", "restore", "restored", "progress", "note",
                                    "waiting_for", "prev_took_s"})
        self.finish(a)
        self.clock.advance(TQ.RECENT_S + 1)
        self.assertEqual(self.q.view(VIEWER)["recent"], [])

    def test_history_window_and_30_day_retention(self):
        a = self.join("A", ["llm"])
        self.finish(a)
        self.clock.advance(2 * 86400)
        b = self.join("B", ["llm"])
        self.finish(b)
        self.assertEqual([j["name"] for j in self.q.history(7)["jobs"]], ["B", "A"])
        self.assertEqual([j["name"] for j in self.q.history(1)["jobs"]], ["B"])
        self.assertEqual(len(self.q.history("junk")["jobs"]), 2)
        self.clock.advance(29 * 86400)
        self.assertEqual([j["name"] for j in self.q.history(99)["jobs"]], ["B"])   # A is past 30 days

    def test_dirty_pi_blocks_overlapping_jobs_until_resumed(self):
        a = self.join("A", ["llm"])
        b = self.join("B", ["llm"])
        c = self.join("C", ["host-pi"])
        self.assertEqual(self.status(c), "running")
        self.finish(c, 0)
        # A finishes leaving hung-pi dirty (host-pi is not in A's pis so it must be ignored).
        self.finish(a, 0, restored=False, note="dirty Pi: hung-pi (dllama=123)", dirty_pis=["hung-pi", "host-pi"])
        v = self.q.view(OPERATOR)
        self.assertEqual(list(v["dirty_pis"]), ["hung-pi"])
        self.assertEqual(self.status(b), "waiting")
        self.assertIn("dirty Pi: hung-pi", self.beat(b)["waiting_for"])
        # An unrelated host-pi job can still start while hung-pi is held dirty.
        d = self.join("D", ["host-pi"])
        self.assertEqual(d["status"], "running")
        # Resume clears dirty_pis and lets B start.
        self.assertEqual(self.q.pause(OPERATOR, {"on": False}), {"ok": True, "paused": False})
        self.assertEqual(self.q.view(OPERATOR)["dirty_pis"], {})
        self.assertEqual(self.status(b), "running")

    def test_lost_job_cannot_mark_taken_pis_dirty(self):
        a = self.join("A", ["llm"])
        b = self.join("B", ["hung-pi"])
        for _ in range(4):
            self.clock.advance(45)
            self.beat(b)
        self.clock.advance(1)
        self.q.tick()
        self.assertEqual(self.status(b), "running")
        self.finish(a, 1, restored=False, dirty_pis=["hung-pi"])
        self.assertEqual(self.q.view(OPERATOR)["dirty_pis"], {})


if __name__ == "__main__":
    unittest.main()

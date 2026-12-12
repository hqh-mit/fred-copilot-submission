"""Tests for the learning log on the hub (fleet/hub/learnings.py, contract docs/learnings/FORMAT.md section 3).

Each test works on its own temporary copy of fleet/tests/fixtures/learnings/ (48 real findings in the bundle format)
with a fake clock. No network: the HTTP tests use a real hub handler on a spare local port.
Private details used to test the refusals are put together at run time, so this file holds none.
"""
import datetime as dt
import importlib.util
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from fleet.hub import learnings as L
from fleet.hub.hub import CSP, SANDBOX_CSP, Hub, make_handler

FIXTURES = Path(__file__).with_name("fixtures") / "learnings"
SYNCED = dt.datetime.fromisoformat("2026-12-04T14:30:00").timestamp()   # the fixture's sync.json, as local time
HAS_MARKDOWN = importlib.util.find_spec("markdown") is not None
ADMIN = {"user": "Hung", "login": "hung", "role": "admin"}
OP = {"user": "Isaac", "login": "isaac", "role": "operator"}
VIEWER = {"user": "guest", "login": None, "role": "viewer"}
KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="learnings-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir = self.tmp / "learnings"
        shutil.copytree(FIXTURES, self.dir)
        self.clock = Clock(SYNCED + 600)
        self.hub = Hub(":memory:", clock=self.clock)
        self.addCleanup(self.hub.db.close)
        self.hub.learn.data_dir = self.dir
        self.learn = self.hub.learn
        self.swaps = 0

    def write(self, name, obj):
        """Replace a file as the sync does (a new file swapped in), with a new time, so the cache sees the change."""
        path = self.dir / name
        new = path.with_name(name + ".new")
        new.write_text(obj if isinstance(obj, str) else json.dumps(obj))
        os.replace(new, path)
        self.swaps += 1
        t = int((SYNCED + self.swaps) * 1e9)
        os.utime(path, ns=(t, t))

    def bundle(self):
        return json.loads((self.dir / "bundle.json").read_text())

    def sync_file(self):
        return json.loads((self.dir / "sync.json").read_text())

    def sync(self, me=VIEWER):
        return self.learn.payload(me)["sync"]

    def audit(self, action):
        return [a for a in self.hub.audit(200) if a["action"] == action]


class Payload(Base):
    def test_shape_follows_the_contract(self):
        p = self.learn.payload(ADMIN)
        json.dumps(p)
        self.assertEqual(set(p), {"findings", "marks", "sync", "notes", "gaps", "can_mark", "can_note"})
        self.assertEqual(len(p["findings"]), 48)
        self.assertEqual(set(p["sync"]), {"synced", "age_s", "stale", "paused", "error", "held_back", "interval_s"})
        self.assertEqual(set(p["marks"]), {f["id"] for f in p["findings"]})
        self.assertEqual(p["marks"]["L-001"], {"keep": False, "flag": False, "pick": None, "changed": False,
                                               "by": None, "at": None})
        self.assertEqual(p["gaps"], self.bundle()["gaps"])
        self.assertEqual(p["notes"], [])
        first = p["findings"][0]
        self.assertEqual((first["id"], first["checksum"], first["value"]), ("L-001", "4d36e7b6e7a5", "46 of 50"))
        self.assertEqual(first["evidence"][0], {"label": "COMPARISON.md", "path": "fred-llm/tree-baseline/COMPARISON.md",
                                                "where": "copy", "file": "COMPARISON.md"})
        self.assertTrue(all("body_html" in f for f in p["findings"]))

    def test_every_role_sees_every_finding(self):
        for me, can in ((ADMIN, (True, True)), (OP, (False, True)), (VIEWER, (False, False)), (KIOSK, (False, False))):
            p = self.learn.payload(me)
            self.assertEqual((p["can_mark"], p["can_note"]), can, me["role"])
            self.assertEqual(len(p["findings"]), 48, me["role"])

    def test_body_is_rendered_never_raw_html(self):
        b = self.bundle()
        b["findings"][0]["body"] = ("**Bold** <script>alert(1)</script> and <b onclick='x()'>tag</b>\n\n"
                                    "[web](https://github.com/x) [bad](javascript:alert(1)) <!-- hidden -->")
        self.write("bundle.json", b)
        out = self.learn.payload(VIEWER)["findings"][0]["body_html"]
        self.assertNotIn("<script", out)
        self.assertNotIn("<b ", out)
        self.assertNotIn("<!--", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertNotIn('href="javascript', out)
        if HAS_MARKDOWN:
            self.assertIn("<strong>Bold</strong>", out)
            self.assertNotIn("javascript:", out)
            self.assertIn('<a href="https://github.com/x" rel="noopener noreferrer" target="_blank">web</a>', out)
        else:
            self.assertTrue(out.startswith("<p>"))
            self.assertNotIn("<a", out)

    def test_plain_paragraphs(self):
        self.assertEqual(L.plain_html("a <b>\nstill a\n\n c & d "), "<p>a &lt;b&gt;\nstill a</p><p>c &amp; d</p>")
        self.assertEqual(L.plain_html(""), "")

    def test_read_once_until_the_file_changes(self):
        first = self.learn.payload(VIEWER)["findings"][0]
        self.assertIs(self.learn.payload(VIEWER)["findings"][0], first)      # served from the cache
        b = self.bundle()
        b["findings"][0]["title"] = "A new title"
        self.write("bundle.json", b)
        self.assertEqual(self.learn.payload(VIEWER)["findings"][0]["title"], "A new title")

    def test_data_dir_is_read_on_each_call(self):
        self.learn.data_dir = self.tmp / "elsewhere"
        self.assertEqual(self.learn.payload(VIEWER)["findings"], [])
        self.learn.data_dir = str(self.dir)
        self.assertEqual(len(self.learn.payload(VIEWER)["findings"]), 48)


class Sync(Base):
    def test_fresh_copy(self):
        self.assertEqual(self.sync(), {"synced": "2026-12-04T14:30:00", "age_s": 600, "stale": False,
                                       "paused": False, "error": None, "held_back": 1, "interval_s": 900})

    def test_timer_copy_is_stale_after_an_hour(self):
        self.clock.t = SYNCED + 3600
        self.assertFalse(self.sync()["stale"])
        self.clock.t = SYNCED + 3601
        self.assertEqual((self.sync()["stale"], self.sync()["age_s"]), (True, 3601))

    def test_manual_copy_is_stale_after_a_day(self):
        s = self.sync_file()
        s["interval_s"] = 0
        self.write("sync.json", s)
        self.clock.t = SYNCED + 7200
        self.assertFalse(self.sync()["stale"])
        self.clock.t = SYNCED + 86401
        self.assertTrue(self.sync()["stale"])

    def test_paused_and_failed_keep_the_last_good_copy(self):
        s = self.sync_file()
        s.update(paused=True, error="copy failed: host-pi did not answer")
        self.write("sync.json", s)
        p = self.learn.payload(VIEWER)
        self.assertEqual((p["sync"]["paused"], p["sync"]["error"]), (True, "copy failed: host-pi did not answer"))
        self.assertEqual(len(p["findings"]), 48)

    def test_failure_message_with_private_details_is_hidden(self):
        addr = ".".join(["192", "168", "7", "20"])
        s = self.sync_file()
        s["error"] = f"ssh: connect to host {addr} port 22: timed out"
        self.write("sync.json", s)
        err = self.sync()["error"]
        self.assertNotIn(addr, err)
        self.assertIn("only on jarvis", err)

    def test_no_copy_yet(self):
        os.remove(self.dir / "bundle.json")
        os.remove(self.dir / "sync.json")
        p = self.learn.payload(ADMIN)
        self.assertEqual((p["findings"], p["marks"], p["gaps"]), ([], {}, None))
        self.assertEqual(p["sync"], {"synced": None, "age_s": None, "stale": True, "paused": False,
                                     "error": "No copy from jarvis yet", "held_back": 0, "interval_s": 0})
        self.assertFalse(self.learn.mark(ADMIN, "L-001", "keep", True)["ok"])

    def test_no_sync_record_uses_the_build_time(self):
        os.remove(self.dir / "sync.json")
        s = self.sync()
        self.assertEqual((s["synced"], s["interval_s"], s["held_back"], s["error"]),
                         ("2026-12-04T14:30:00", 0, 1, None))

    def test_unreadable_copy(self):
        self.write("bundle.json", "{not json")
        p = self.learn.payload(VIEWER)
        self.assertEqual(p["findings"], [])
        self.assertIn("could not be read", p["sync"]["error"])

    def test_unreadable_new_copy_shows_the_last_good_one(self):
        self.assertEqual(len(self.learn.payload(VIEWER)["findings"]), 48)
        self.write("bundle.json", "{not json")
        p = self.learn.payload(VIEWER)
        self.assertEqual(len(p["findings"]), 48)
        self.assertIn("last good", p["sync"]["error"])

    def test_unreadable_sync_record(self):
        self.write("sync.json", "[1, 2")
        self.assertIn("sync record", self.sync()["error"])


class Marks(Base):
    def test_admin_keeps_and_it_is_audited(self):
        r = self.learn.mark(ADMIN, "L-001", "keep", True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["marks"], {"keep": True, "flag": False, "pick": None, "changed": False,
                                      "by": "Hung", "at": self.clock.t})
        self.assertEqual(self.learn.payload(VIEWER)["marks"]["L-001"], r["marks"])
        self.clock.t += 5
        self.assertTrue(self.learn.mark(ADMIN, "L-001", "keep", False)["ok"])
        self.assertFalse(self.learn.payload(VIEWER)["marks"]["L-001"]["keep"])
        rows = [(a["user"], a["role"], a["pi"], a["ok"], a["detail"]) for a in self.audit("learn-keep")]
        self.assertEqual(rows, [("Hung", "admin", "learnings", 1, "L-001 off"),
                                ("Hung", "admin", "learnings", 1, "L-001 on")])

    def test_only_an_admin_may_mark(self):
        for me in (OP, VIEWER, KIOSK):
            r = self.learn.mark(me, "L-001", "keep", True)
            self.assertFalse(r["ok"], me["role"])
            self.assertIn("may not", r["error"])
        self.assertFalse(self.learn.payload(ADMIN)["marks"]["L-001"]["keep"])
        rows = sorted((a["role"], a["ok"], a["detail"]) for a in self.audit("learn-keep"))
        self.assertEqual(rows, [(role, 0, "L-001 on: not allowed for role") for role in ("kiosk", "operator", "viewer")])

    def test_bad_requests_change_nothing(self):
        for args in (("L-999", "keep", True), ("L-001", "star", True), ("L-001", "keep", "yes"),
                     ("L-001", "keep", 1), (None, "keep", True), (["L-001"], "keep", True), ("l-001", "keep", True)):
            self.assertFalse(self.learn.mark(ADMIN, *args)["ok"], args)
        self.assertEqual(self.learn.marks(ADMIN), {"ok": True, "marks": {}})

    def test_pick_is_unset_until_decided(self):
        self.assertIsNone(self.learn.payload(VIEWER)["marks"]["L-005"]["pick"])
        self.learn.mark(ADMIN, "L-005", "pick", True)
        self.assertIs(self.learn.payload(VIEWER)["marks"]["L-005"]["pick"], True)
        self.learn.mark(ADMIN, "L-005", "pick", False)
        self.assertIs(self.learn.payload(VIEWER)["marks"]["L-005"]["pick"], False)
        self.learn.mark(ADMIN, "L-005", "flag", True)
        m = self.learn.payload(VIEWER)["marks"]["L-005"]
        self.assertEqual((m["flag"], m["keep"]), (True, False))
        self.assertEqual([a["detail"] for a in self.audit("learn-pick")], ["L-005 off", "L-005 on"])

    def test_changed_after_the_file_changes(self):
        self.learn.mark(ADMIN, "L-002", "keep", True)
        self.learn.mark(ADMIN, "L-003", "flag", True)               # flagged, not kept: never "changed"
        b = self.bundle()
        for f in b["findings"]:
            if f["id"] in ("L-002", "L-003"):
                f["checksum"] = "0123456789ab"
        self.write("bundle.json", b)
        marks = self.learn.payload(VIEWER)["marks"]
        self.assertEqual((marks["L-002"]["changed"], marks["L-003"]["changed"]), (True, False))
        self.assertTrue(self.learn.mark(ADMIN, "L-002", "keep", True)["ok"])     # kept again at the new version
        self.assertFalse(self.learn.payload(VIEWER)["marks"]["L-002"]["changed"])
        self.assertEqual(self.learn.marks(ADMIN)["marks"]["L-002"]["checksum"], "0123456789ab")

    def test_readback_for_the_jarvis_sync(self):
        self.learn.mark(ADMIN, "L-001", "keep", True)
        self.clock.t += 60
        self.learn.mark(ADMIN, "L-001", "pick", True)
        r = self.learn.marks(ADMIN)
        self.assertTrue(r["ok"])
        self.assertEqual(r["marks"], {"L-001": {"keep": True, "flag": False, "pick": True, "changed": False,
                                                "by": "Hung", "at": self.clock.t, "checksum": "4d36e7b6e7a5"}})
        json.dumps(r)
        for me in (OP, VIEWER, KIOSK):
            self.assertEqual(self.learn.marks(me)["ok"], False)


class Views(Base):
    def rows(self):
        with self.hub.db_lock:
            return self.hub.db.execute("SELECT ts, user, role, what, id FROM learn_views ORDER BY rowid").fetchall()

    def test_every_role_logs_views(self):
        for me in (ADMIN, OP, VIEWER, KIOSK):
            self.assertEqual(self.learn.view(me, "tab", None), {"ok": True})
        self.assertTrue(self.learn.view(VIEWER, "finding", "L-001")["ok"])
        rows = self.rows()
        self.assertEqual([r[2] for r in rows[:4]], ["admin", "operator", "viewer", "kiosk"])
        self.assertEqual(rows[-1], (self.clock.t, "guest", "viewer", "finding", "L-001"))
        self.assertIsNone(rows[0][4])

    def test_bad_views_are_not_logged(self):
        for what, fid in (("finding", "../etc"), ("finding", None), ("finding", "L-001\n"), ("page", None),
                          (None, None), (["tab"], None)):
            self.assertFalse(self.learn.view(VIEWER, what, fid)["ok"], (what, fid))
        self.assertEqual(self.rows(), [])


class Notes(Base):
    def test_operators_and_admins_add_notes(self):
        r = self.learn.note(OP, "  Fan test 2 needs someone at the machine  ", "fred")
        self.assertTrue(r["ok"])
        self.clock.t += 1
        self.assertTrue(self.learn.note(ADMIN, "Recheck on 10.0.0.3 after the swap", None)["ok"])   # wired address
        notes = self.learn.payload(VIEWER)["notes"]
        self.assertEqual([n["user"] for n in notes], ["Hung", "Isaac"])                           # newest first
        self.assertEqual(notes[1], {"n": 1, "ts": SYNCED + 600, "user": "Isaac", "role": "operator", "group": "fred",
                                    "text": "Fan test 2 needs someone at the machine"})
        self.assertEqual(notes[0]["group"], "")
        self.assertEqual([(a["ok"], a["detail"]) for a in self.audit("learn-note")],
                         [(1, "note 2"), (1, "note 1 in fred")])

    def test_viewers_and_the_kiosk_may_not(self):
        for me in (VIEWER, KIOSK):
            r = self.learn.note(me, "hello", "")
            self.assertFalse(r["ok"])
            self.assertIn("may not", r["error"])
        self.assertEqual(self.learn.payload(ADMIN)["notes"], [])
        self.assertEqual([(a["role"], a["ok"]) for a in self.audit("learn-note")], [("kiosk", 0), ("viewer", 0)])

    def test_length(self):
        words = "fan test " * 40          # words, not one long run (48+ letters in a row looks like a key)
        for text in ("", "   ", None, 42, words[:281]):
            self.assertFalse(self.learn.note(OP, text, "")["ok"], text)
        self.assertIn("281", self.learn.note(OP, words[:281], "")["error"])
        self.assertTrue(self.learn.note(OP, words[:280], "")["ok"])
        self.assertTrue(self.learn.note(OP, "x", "")["ok"])
        self.assertFalse(self.learn.note(OP, "x" * 60, "")["ok"])     # what the lint would refuse on jarvis

    def test_private_details_are_refused(self):
        samples = {"an IP address": ".".join(["192", "168", "1", "20"]),
                   "an email address": "someone" + "@" + "example.org",
                   "a tailnet host name": "host-pi." + "tail" + "1a2b3c" + ".ts.net",
                   "something that looks like a key or token": "tskey-" + "auth" + "k" * 12,
                   "a password or secret label": "pass" + "word: hunter2",
                   "a private path": "~/" + ".claude/notes"}
        for words, sample in samples.items():
            r = self.learn.note(ADMIN, f"see {sample} for this", "")
            self.assertFalse(r["ok"], sample)
            self.assertIn(words, r["error"])
            self.assertNotIn(sample, r["error"])
        self.assertEqual(self.learn.payload(ADMIN)["notes"], [])

    def test_group_must_be_one_of_the_six(self):
        self.assertFalse(self.learn.note(OP, "a note", "everything")["ok"])
        self.assertFalse(self.learn.note(OP, "a note", ["fred"])["ok"])
        for g in L.GROUPS:
            self.assertTrue(self.learn.note(OP, f"a note on {g}", g)["ok"], g)

    def test_newest_fifty_shown_and_all_read_back(self):
        for i in range(55):
            self.learn.note(OP, f"note {i}", "")
        shown = self.learn.payload(VIEWER)["notes"]
        self.assertEqual((len(shown), shown[0]["text"], shown[-1]["text"]), (50, "note 54", "note 5"))
        r = self.learn.notes(ADMIN)
        self.assertEqual((r["ok"], len(r["notes"]), r["notes"][0]["text"]), (True, 55, "note 0"))
        for me in (OP, VIEWER, KIOSK):
            self.assertFalse(self.learn.notes(me)["ok"])


class Files(Base):
    def test_evidence_file_is_plain_text(self):
        data, ctype = self.learn.file("COMPARISON.md")
        self.assertEqual(ctype, "text/plain; charset=utf-8")
        self.assertEqual(data, (self.dir / "files" / "COMPARISON.md").read_bytes())

    def test_chart_page(self):
        self.assertTrue(self.learn.chart("thread-test.html").startswith(b"<!DOCTYPE html>"))
        self.assertIsNone(self.learn.chart("thread-test"))
        self.assertIsNone(self.learn.chart("COMPARISON.md"))       # only .html, only from charts/

    def test_traversal_is_refused(self):
        (self.tmp / "secret.txt").write_text("not for the page")
        (self.tmp / "secret.html").write_text("not for the page")
        for name in ("../bundle.json", "..", ".", "", "../../secret.txt", "..%2Fbundle.json", "a/b", "/etc/hostname",
                     ".hidden", "COMPARISON.md\n", "bundle.json", None, 7):
            self.assertIsNone(self.learn.file(name), name)
        for name in ("../charts/thread-test.html", "../../secret.html", "..%2F..%2Fsecret.html", ".html",
                     "x/../thread-test.html", "thread-test.html/"):
            self.assertIsNone(self.learn.chart(name), name)
        (self.dir / "files" / "link.md").symlink_to(self.tmp / "secret.txt")      # a link that leads out
        (self.dir / "charts" / "link.html").symlink_to(self.tmp / "secret.html")
        self.assertIsNone(self.learn.file("link.md"))
        self.assertIsNone(self.learn.chart("link.html"))

    def test_too_big_or_a_folder(self):
        (self.dir / "files" / "big.txt").write_bytes(b"x" * (L.SERVE_MAX + 1))
        (self.dir / "files" / "folder").mkdir()
        self.assertIsNone(self.learn.file("big.txt"))
        self.assertIsNone(self.learn.file("folder"))


class Http(Base):
    """The routes wired in hub.py, through a real server on a spare local port."""

    def setUp(self):
        super().setUp()
        roles = self.tmp / "roles.toml"
        roles.write_text('default_role = "viewer"\n[people."hung"]\nname = "Hung"\nrole = "admin"\n')
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.hub, str(roles), self.tmp, kiosk=False))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()   # quick shutdown
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(self, path, login=None):
        req = urllib.request.Request(self.base + path, headers={"Tailscale-User-Login": login} if login else {})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read()

    def post(self, path, body, login=None):
        headers = {"X-Fred": "1", "Content-Type": "application/json"}
        if login:
            headers["Tailscale-User-Login"] = login
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())

    def test_chart_gets_the_sandbox_policy_not_the_hubs(self):
        code, headers, body = self.get("/learnings/chart/thread-test.html")
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers.get_all("Content-Security-Policy"), [SANDBOX_CSP])
        self.assertNotIn("frame-ancestors 'none'", SANDBOX_CSP)
        self.assertIn("sandbox", SANDBOX_CSP)
        self.assertEqual(body, (self.dir / "charts" / "thread-test.html").read_bytes())

    def test_other_pages_keep_the_hub_policy(self):
        self.assertIn("frame-ancestors 'none'", CSP)
        for path in ("/api/learnings", "/learnings/file/COMPARISON.md", "/learnings/chart/nothing.html", "/"):
            code, headers, _ = self.get(path)
            self.assertEqual(headers.get_all("Content-Security-Policy"), [CSP], path)
        code, headers, _ = self.get("/learnings/file/COMPARISON.md")
        self.assertEqual((code, headers["Content-Type"]), (200, "text/plain; charset=utf-8"))

    def test_traversal_over_http(self):
        for path in ("/learnings/file/../bundle.json", "/learnings/file/..%2Fbundle.json", "/learnings/file/",
                     "/learnings/chart/..%2F..%2Fbundle.json", "/learnings/chart/../charts/thread-test.html",
                     "/learnings/chart/nothing.html"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_routes_and_roles(self):
        p = json.loads(self.get("/api/learnings")[2])                            # no login: viewer
        self.assertEqual((len(p["findings"]), p["can_mark"], p["can_note"]), (48, False, False))
        mark = {"id": "L-001", "mark": "keep", "on": True}
        self.assertFalse(self.post("/api/learnings/mark", mark)["ok"])
        self.assertTrue(self.post("/api/learnings/mark", mark, login="hung")["ok"])
        p = json.loads(self.get("/api/learnings", login="hung")[2])
        self.assertEqual((p["can_mark"], p["marks"]["L-001"]["keep"], p["marks"]["L-001"]["by"]), (True, True, "Hung"))
        self.assertFalse(json.loads(self.get("/api/learnings/marks")[2])["ok"])
        self.assertIn("L-001", json.loads(self.get("/api/learnings/marks", login="hung")[2])["marks"])
        self.assertTrue(self.post("/api/learnings/view", {"what": "tab"})["ok"])
        self.assertTrue(self.post("/api/learnings/view", {"what": "finding", "id": "L-001"})["ok"])
        self.assertFalse(self.post("/api/learnings/note", {"text": "hi", "group": ""})["ok"])
        self.assertTrue(self.post("/api/learnings/note", {"text": "hi", "group": "voice"}, login="hung")["ok"])
        self.assertFalse(json.loads(self.get("/api/learnings/notes")[2])["ok"])
        self.assertEqual(json.loads(self.get("/api/learnings/notes", login="hung")[2])["notes"][0]["text"], "hi")


if __name__ == "__main__":
    unittest.main()

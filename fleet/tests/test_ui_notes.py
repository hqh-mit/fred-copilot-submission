"""Tests for the help-layer notes (fleet/hub/ui_notes.py). A fake hub with a real in-memory database; no hardware."""
import sqlite3
import threading
import unittest

from fleet.hub import ui_notes


class FakeHub:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db_lock = threading.RLock()
        self.now = 1000.0
        self.audits = []

    def clock(self):
        return self.now

    def _audit(self, me, pi, action, ok, detail=""):
        self.audits.append((me.get("user"), action, ok, detail))


class FakeHandler:
    def __init__(self):
        self.sent = None

    def json(self, obj, code=200):
        self.sent = (code, obj)


class Url:
    def __init__(self, path):
        self.path = path


def me(role, user="hung"):
    return {"user": user, "login": user, "role": role}


class UiNotesTest(unittest.TestCase):
    def setUp(self):
        self.hub = FakeHub()
        self.n = ui_notes.UiNotes(self.hub)

    def add(self, text="The colour is hard to read.", role="operator", **kw):
        return self.n.add(me(role), {"text": text, "page": "kiosk", "tab": "home", "key": "party_mode", "label": "Party", **kw})

    def test_add_and_list(self):
        r = self.add(context="hung Idle")
        self.assertTrue(r["ok"])
        self.assertEqual(r["note"]["page"], "kiosk")
        self.assertEqual(r["note"]["context"], "hung Idle")
        listed = self.n.list(me("viewer"))
        self.assertEqual(listed["open"], 1)
        self.assertEqual(listed["notes"][0]["text"], "The colour is hard to read.")
        self.assertEqual(self.hub.audits[-1][1], "ui-note")

    def test_kiosk_role_may_add(self):
        self.assertTrue(self.add(role="kiosk")["ok"])

    def test_empty_long_and_private_refused(self):
        self.assertFalse(self.add(text="   ")["ok"])
        self.assertFalse(self.add(text="x" * (ui_notes.TEXT_MAX + 1))["ok"])
        r = self.add(text="mail me at a@b.com")
        self.assertFalse(r["ok"])
        self.assertIn("email", r["error"])
        self.assertEqual(self.n.list(me("admin"))["open"], 0)

    def test_unknown_page_and_how_fall_back(self):
        r = self.n.add(me("operator"), {"text": "hi", "page": "phone", "how": "telepathy"})
        self.assertEqual((r["note"]["page"], r["note"]["how"]), ("laptop", "typed"))
        r = self.n.add(me("operator"), {"text": "said it", "how": "voice"})
        self.assertEqual(r["note"]["how"], "voice")

    def test_rate_limit_per_person(self):
        for i in range(ui_notes.PER_HOUR):
            self.assertTrue(self.add(text=f"note {i}")["ok"])
        self.assertFalse(self.add(text="one too many")["ok"])
        self.assertTrue(self.n.add(me("operator", user="isaac"), {"text": "other person"})["ok"])
        self.hub.now += 3601
        self.assertTrue(self.add(text="an hour later")["ok"])

    def test_done_needs_operator_and_reopen(self):
        n = self.add()["note"]["n"]
        self.assertFalse(self.n.done(me("viewer"), n, True)["ok"])
        self.assertFalse(self.n.done(me("kiosk"), n, True)["ok"])
        self.assertTrue(self.n.done(me("operator"), n, True)["note"]["done"])
        self.assertEqual(self.n.list(me("viewer"))["open"], 0)
        self.assertEqual(len(self.n.list(me("viewer"), "all")["notes"]), 1)
        self.assertEqual(self.n.list(me("viewer"))["notes"], [])
        self.assertFalse(self.n.done(me("admin"), n, False)["note"]["done"])
        self.assertEqual(self.n.list(me("viewer"))["open"], 1)
        self.assertFalse(self.n.done(me("admin"), 999, True)["ok"])
        self.assertFalse(self.n.done(me("admin"), True, True)["ok"])

    def test_newest_first(self):
        self.add(text="first")
        self.add(text="second")
        self.assertEqual([x["text"] for x in self.n.list(me("viewer"))["notes"]], ["second", "first"])

    def test_post_routes_and_status_codes(self):
        h = FakeHandler()
        ui_notes.post(h, self.hub, me("kiosk"), Url("/api/notes/add"), {"text": "from the screen"})
        self.assertEqual(h.sent[0], 200)
        ui_notes.post(h, self.hub, me("viewer"), Url("/api/notes/done"), {"n": 1, "done": True})
        self.assertEqual(h.sent[0], 403)
        ui_notes.post(h, self.hub, me("viewer"), Url("/api/notes/add"), {"text": ""})
        self.assertEqual(h.sent[0], 400)
        ui_notes.post(h, self.hub, me("viewer"), Url("/api/notes/list"), {})
        self.assertEqual(h.sent[1]["open"], 1)
        ui_notes.post(h, self.hub, me("viewer"), Url("/api/notes/nope"), {})
        self.assertEqual(h.sent[0], 404)


if __name__ == "__main__":
    unittest.main()

"""Tests for "Why did it happen?" (fleet/hub/fault_why.py). A fake model stands in for the 27B; a fake Pi is wired to
the hub in memory. No network, broker or hardware. Notes in these tests are invented."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from fleet import common as C
from fleet.hub import fault_why as W
from fleet.hub import why_stories as S
from fleet.hub.tier3 import Tier3
from fleet.tests.test_fleet import KIOSK, OP, VIEWER, wire

PI = "baran-pi"
NOW = 1_000_000.0
H = 3600.0


class Model:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, messages, think=False):
        self.calls.append(messages)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def health(self):
        return True


def note(ts, where, text):
    return {"ts": ts, "where": where, "text": text, "by": "Isaac"}


class Cards(unittest.TestCase):
    def test_picks_this_fred_and_the_room_newest_first(self):
        notes = [note(NOW - 5 * H, "room", "old room"), note(NOW - 1 * H, PI, "mine"),
                 note(NOW - 2 * H, "hung-pi", "someone else's FrED"), note(NOW - 9 * 86400, "room", "too old")]
        got, _ = W.pick(notes, [], PI, NOW)
        self.assertEqual([n["text"] for n in got], ["mine", "old room"])

    def test_keeps_the_card_small(self):
        notes = [note(NOW - i * 60, "room", f"n{i}") for i in range(30)]
        records = [{"ts": NOW - i * 60, "text": f"r{i}"} for i in range(30)]
        got_n, got_r = W.pick(notes, records, PI, NOW)
        self.assertEqual((len(got_n), len(got_r)), (W.MAX_NOTES, W.MAX_SYSTEM))
        self.assertEqual(got_n[0]["text"], "n0")

    def test_card_numbers_the_items(self):
        text, ids = W.card_text(PI, "Spool jam: 800 mA", [note(NOW - 2 * H, "room", "cut paper for boxes")],
                                [{"ts": NOW - 600, "text": "setpoints: spool 40"}], NOW)
        self.assertIn("Fault on baran-pi: Spool jam: 800 mA", text)
        self.assertIn("N1 [room, 2 h ago] cut paper for boxes", text)
        self.assertIn("S1 [under 1 h ago] setpoints: spool 40", text)
        self.assertEqual(set(ids), {"N1", "S1"})

    def test_empty_card_says_none_and_text_is_one_line(self):
        text, ids = W.card_text(PI, "x\ny\x00z", [], [], NOW)
        self.assertEqual(ids, {})
        self.assertEqual(text.count("(none)"), 2)
        self.assertIn("Fault on baran-pi: x y z", text)

    def test_long_text_is_cut(self):
        text, _ = W.card_text(PI, "f" * 500, [note(NOW, "room", "n" * 500)], [], NOW)
        self.assertLessEqual(max(len(line) for line in text.splitlines()), 200)


class Checking(unittest.TestCase):
    IDS = {"N1": note(NOW, "room", "cut paper"), "S1": {"ts": NOW, "text": "setpoints: spool 40"}}

    def test_keeps_causes_tied_to_a_listed_item(self):
        causes, rejected = W.check({"causes": [{"why": "Paper in the gears", "item": "n1", "check": "Look"}]}, self.IDS)
        self.assertEqual(rejected, [])
        self.assertEqual(causes[0]["item"], "N1")
        self.assertEqual(causes[0]["source"], "cut paper")

    def test_drops_an_invented_item(self):
        causes, rejected = W.check({"causes": [{"why": "A flood", "item": "N7"}]}, self.IDS)
        self.assertEqual(causes, [])
        self.assertIn("N7", rejected[0]["reason"])

    def test_none_is_allowed_but_has_no_source(self):
        causes, _ = W.check({"causes": [{"why": "Something not listed", "item": "none"}]}, self.IDS)
        self.assertEqual((causes[0]["item"], causes[0]["source"]), ("none", None))

    def test_at_most_three(self):
        raw = [{"why": f"c{i}", "item": "N1"} for i in range(6)]
        self.assertEqual(len(W.check({"causes": raw}, self.IDS)[0]), 3)

    def test_junk_answers(self):
        self.assertEqual(W.check(None, self.IDS)[0], [])
        self.assertTrue(W.check({"causes": "no"}, self.IDS)[1])
        causes, rejected = W.check({"causes": ["text", {"item": "N1"}]}, self.IDS)
        self.assertEqual((causes, len(rejected)), ([], 2))
        self.assertEqual(W.check({"causes": []}, self.IDS), ([], []))


class Service(unittest.TestCase):
    ANSWER = json.dumps({"causes": [{"why": "Paper got into the gearbox", "item": "N1", "check": "Open the gearbox"},
                                    {"why": "A flood", "item": "N9"}]})

    def setUp(self):
        self.hub, _agent, _hw = wire(PI)
        self.now = NOW
        self.hub.clock = self.hub.core.clock = lambda: self.now
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.why = W.Why(self.hub, Path(tmp.name), simulated=True)
        self.model = Model(self.ANSWER)
        self.hub.tier3 = Tier3(self.hub, self.model, clock=self.hub.clock)

    def wait(self):
        end = time.time() + 5
        while self.why.runs[-1]["status"] == "running":
            self.assertLess(time.time(), end, "the question never finished")
            time.sleep(0.01)
        return self.why.runs[-1]

    def test_notes_are_added_by_operators_and_the_kiosk_only(self):
        self.assertTrue(self.why.add_note(OP, "room", "cut paper for boxes", 3)["ok"])
        self.assertTrue(self.why.add_note(KIOSK, PI, "swapped the spool", 0)["ok"])
        self.assertFalse(self.why.add_note(VIEWER, "room", "x", 0)["ok"])
        self.assertFalse(self.why.add_note(OP, "nowhere-pi", "x", 0)["ok"])
        self.assertFalse(self.why.add_note(OP, "room", "   ", 0)["ok"])
        self.assertFalse(self.why.add_note(OP, "room", "x", 7)["ok"])
        got = self.why.notes(NOW)
        self.assertEqual([n["text"] for n in got], ["swapped the spool", "cut paper for boxes"])
        self.assertEqual(got[1]["ts"], NOW - 3 * H)

    def test_old_and_removed_notes_are_left_out(self):
        self.why.add_note(OP, "room", "recent", 24)
        self.now += 4 * 86400
        self.why.add_note(OP, "room", "fresh", 0)
        self.assertEqual([n["text"] for n in self.why.notes()], ["fresh"])
        n = self.why.notes()[0]["n"]
        self.assertFalse(self.why.remove_note(KIOSK, n)["ok"])
        self.assertTrue(self.why.remove_note(OP, n)["ok"])
        self.assertFalse(self.why.remove_note(OP, n)["ok"])
        self.assertEqual(self.why.notes(), [])

    def test_records_come_from_the_audit_table(self):
        self.hub._audit(OP, PI, "core_setpoints", True, "spool 40 rpm")
        self.hub._audit(OP, PI, "core_setpoints", False, "refused")
        self.hub._audit(OP, PI, "core_stop", True, "stopped")
        self.hub._audit(OP, "hung-pi", "core_setpoints", True, "other FrED")
        self.hub._audit(OP, PI, "floor_note", True, "not a setting")
        self.assertEqual([r["text"] for r in self.why.records(PI, NOW)], ["setpoints: spool 40 rpm"])

    def test_a_question_reaches_the_model_and_the_answer_is_checked(self):
        self.why.add_note(OP, "room", "cut paper for boxes next to baran-pi", 3)
        self.assertTrue(self.why.ask(OP, PI, "Spool jam: 800 mA")["ok"])
        run = self.wait()
        self.assertEqual(run["status"], "done")
        self.assertEqual([c["item"] for c in run["causes"]], ["N1"])
        self.assertEqual(run["causes"][0]["source"], "cut paper for boxes next to baran-pi")
        self.assertIn("N9", run["rejected"][0]["reason"])
        sent = self.model.calls[0]
        self.assertEqual(sent[0]["content"], W.SYSTEM)
        self.assertIn("N1 [room, 3 h ago] cut paper for boxes", sent[1]["content"])

    def test_asking_changes_nothing_on_the_machine(self):
        before = len(self.hub.core.pis[PI]["events"])
        self.why.ask(OP, PI, "Spool jam: 800 mA")
        self.wait()
        self.assertEqual(len(self.hub.core.pis[PI]["events"]), before)

    def test_refusals(self):
        self.assertFalse(self.why.ask(VIEWER, PI, "x")["ok"])
        self.assertFalse(self.why.ask(OP, "host-pi", "x")["ok"])
        self.assertFalse(self.why.ask(OP, PI, "  ")["ok"])
        self.hub.tier3 = None
        self.assertIn("No model", self.why.ask(OP, PI, "x")["error"])

    def test_one_question_at_a_time(self):
        self.why.runs.append({"id": "a", "status": "running"})
        self.assertIn("already", self.why.ask(OP, PI, "x")["error"])
        self.why.runs.clear()
        self.hub.tier3.runs.append({"status": "running"})
        self.assertIn("Tier 3", self.why.ask(OP, PI, "x")["error"])

    def test_a_failing_model_shows_the_reason(self):
        self.model.answer = RuntimeError("no connection")
        self.why.ask(OP, PI, "x")
        run = self.wait()
        self.assertEqual(run["status"], "error")
        self.assertIn("no connection", run["error"])

    def test_marking_what_it_really_was(self):
        self.why.add_note(OP, "room", "cut paper for boxes", 3)
        self.why.ask(OP, PI, "x")
        run = self.wait()
        self.assertFalse(self.why.mark(VIEWER, run["id"], "1")["ok"])
        self.assertFalse(self.why.mark(OP, run["id"], "2")["ok"])        # only one cause was kept
        self.assertFalse(self.why.mark(OP, "nope", "1")["ok"])
        self.assertTrue(self.why.mark(OP, run["id"], "1", "paper in the gears")["ok"])
        self.assertEqual(self.why.view(OP)["run"]["marked"]["real"], "paper in the gears")
        lines = [json.loads(line) for line in (self.why.folder / "evidence.jsonl").read_text().splitlines()]
        self.assertEqual([x["kind"] for x in lines], ["card", "answer", "marked"])
        self.assertTrue(all(x["simulated"] for x in lines))

    def test_view_shows_the_live_trip_and_the_card(self):
        self.hub.core.pis[PI]["telemetry"] = {"trip": "Spool jam: 800 mA for 1.0 s"}
        got = self.why.view(OP)
        self.assertEqual(got["pis"][PI]["fault"], "Spool jam: 800 mA for 1.0 s")
        self.assertIn("Fault on baran-pi: Spool jam", got["pis"][PI]["card"])
        self.assertEqual(set(got["pis"]), set(C.FRED_MACHINES))
        self.assertTrue(got["can"] and got["simulated"])
        self.assertFalse(self.why.view(VIEWER)["can"])


class Stories(unittest.TestCase):
    """The invented stories: the true item is always on the card, and the scoring counts what it should."""

    def test_every_true_item_is_on_its_card(self):
        for story in S.STORIES:
            text, ids, truth, _ = S.build(story)
            self.assertEqual(truth is None, story[5] is None, story[0])
            self.assertLessEqual(len(ids), W.MAX_NOTES + W.MAX_SYSTEM)

    def test_some_stories_hide_the_cause_from_a_newest_notes_rule(self):
        rows = S.run(lambda msgs: '{"causes":[]}', log=lambda *a: None)
        self.assertLess(rows["newest3_rule"], rows["stories"] - 2)

    def test_a_model_that_finds_each_true_item_scores_full(self):
        def perfect(msgs):
            text = msgs[1]["content"]
            for story in S.STORIES:
                if story[2] in text and story[1] in text.splitlines()[0]:
                    card, ids, truth, _ = S.build(story)
                    if card == text:
                        return json.dumps({"causes": [{"why": "x", "item": truth}]} if truth else {"causes": []})
            raise AssertionError("unknown card")
        got = S.run(perfect, log=lambda *a: None)
        self.assertEqual((got["top"], got["in_top3"]), (got["stories"], got["stories"]))
        self.assertEqual(got["controls_naming_a_cause"], 0)

    def test_inventing_items_is_caught_and_controls_count_false_suggestions(self):
        got = S.run(lambda msgs: '{"causes":[{"why":"x","item":"N1"},{"why":"y","item":"N99"}]}', log=lambda *a: None)
        self.assertTrue(all(r["rejected"] >= 1 for r in got["rows"]))      # N99 is on no card
        self.assertGreaterEqual(got["controls_naming_a_cause"], 1)
        self.assertTrue(got["simulated"])


if __name__ == "__main__":
    unittest.main()

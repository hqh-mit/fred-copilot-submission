"""The spool card: recordings -> card -> model answer -> replayed rule -> approval -> live alert.
All numbers here are made up (SIMULATED); nothing is measured."""
import json
import tempfile
import unittest
from pathlib import Path

from fleet import common as C
from fleet.core import api
from fleet.hub import spool_card as SC
from fleet.hub.tier3 import Tier3
from fleet.tests.test_fleet import KIOSK, OP, VIEWER, wire

PI = "hung-pi"


class Model:
    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def __call__(self, messages, think=False):
        self.asked.append((messages, think))
        return json.dumps(self.reply) if isinstance(self.reply, dict) else self.reply

    def health(self):
        return {"ok": True}


GOOD = {"anomaly": "yes", "cause": "something drags on the spool", "op": ">", "value": 150}


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class SpoolCardTest(unittest.TestCase):
    def setUp(self):
        self.hub, _agent, _hw = wire(PI)
        self.clock = Clock()
        self.hub.clock = self.hub.core.clock = self.clock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.card = SC.SpoolCard(self.hub, Path(tmp.name), simulated=True)
        self.model = Model(GOOD)
        self.hub.tier3 = Tier3(self.hub, self.model, clock=self.clock)
        self.n = 0

    def feed(self, ma, secs=25.0, duty=25.0, heater=0.0):
        """Put 2 Hz rows straight into the hub's run buffer, ending now."""
        for _ in range(int(secs * 2)):
            self.clock.t += 0.5
            self.n += 1
            self.hub.core.pis[PI]["run_rows"].append({
                "t_s": self.n * 0.5, "wall_ts": self.clock.t, "temp_c": 24.0, "heater_set_c": 0.0,
                "heater_duty": heater, "spool_set_rpm": 30.0, "spool_rpm": 0.0, "spool_duty": duty,
                "spool_ma": ma + (self.n % 5) - 2, "fan_pct": 0.0})

    def record_three(self):
        for step, ma in (("normal", 120.0), ("changed", 190.0), ("normal_again", 122.0)):
            self.feed(ma)
            got = self.card.capture(KIOSK, PI, step)
            self.assertTrue(got["ok"], got)

    def test_capture_refuses_what_it_cannot_use(self):
        self.assertIn("running", self.card.capture(OP, PI, "normal")["error"])
        self.feed(120, secs=10)
        self.assertIn("one power", self.card.capture(OP, PI, "normal")["error"])
        self.feed(120, heater=40.0)
        self.assertIn("heater", self.card.capture(OP, PI, "normal")["error"])
        self.feed(120)
        self.assertFalse(self.card.capture(VIEWER, PI, "normal")["ok"])
        self.assertIn("normal first", self.card.capture(OP, PI, "changed")["error"])
        self.assertTrue(self.card.capture(OP, PI, "normal")["ok"])
        self.feed(190, duty=40.0)
        self.assertIn("same spool power", self.card.capture(OP, PI, "changed")["error"])
        self.feed(190)
        self.clock.t += 10                       # the FrED was stopped: readings are old
        self.assertFalse(self.card.capture(OP, PI, "changed")["ok"])
        self.assertIsNone(self.card.card(PI))

    def test_model_reads_only_the_card(self):
        self.record_three()
        self.assertTrue(self.card.ask(KIOSK, PI, wait=True)["ok"])
        (messages, think), = self.model.asked
        self.assertFalse(think)
        self.assertEqual([m["content"] for m in messages], [SC.SYSTEM, self.card.card(PI)["text"]])
        text = messages[1]["content"]
        self.assertIn("SIMULATED", text)
        self.assertIn("+70 mA", text)
        self.assertNotIn("paper", (SC.SYSTEM + text).lower())      # the model is not told what we did
        self.assertLess(len(text), 600)
        self.assertLess(len(SC.SYSTEM), 1000)

    def test_rule_is_replayed_approved_and_then_catches_without_the_model(self):
        self.record_three()
        self.card.ask(KIOSK, PI, wait=True)
        run = self.card.view(OP)["run"]
        self.assertEqual(run["status"], "done", run)
        item, = run["items"]
        self.assertEqual(item["status"], "pending", item)
        self.assertTrue(item["verification"]["passed"])
        self.assertEqual(item["verification"]["healthy_total"], 2)
        self.assertEqual(item["verification"]["healthy_false_alarms"], 0)
        self.assertEqual(self.card.watch_once(), [])                # not approved yet
        self.assertFalse(self.hub.tier3.decide(KIOSK, run["id"], item["id"], True)["ok"])
        got = self.hub.tier3.decide(OP, run["id"], item["id"], True)
        self.assertTrue(got["ok"], got)
        self.assertFalse(self.hub.core.pis[PI]["tier2_enabled"])    # it works with Tier 2 off

        self.feed(121)
        self.assertEqual(self.card.watch_once(), [])
        alerts = []
        for _ in range(20):                                          # the paper goes on, half a second at a time
            self.feed(192, secs=0.5)
            alerts += self.card.watch_once()
        alert, = alerts                                              # one alert, not one a second
        self.assertLessEqual(alert["after_s"], 5.0)
        self.assertEqual(len(self.model.asked), 1)
        self.assertEqual(self.hub.core.pis[PI]["tier2_last_action"]["action"], "hold_call")
        self.feed(121, secs=10)
        self.card.watch_once()
        self.feed(121, secs=6)
        self.card.watch_once()
        self.feed(192, secs=6)
        self.assertEqual(len(self.card.watch_once()), 1)             # it can call again

    def test_rule_that_fires_on_normal_is_rejected(self):
        self.model.reply = dict(GOOD, value=100)
        self.record_three()
        self.card.ask(OP, PI, wait=True)
        item, = self.card.view(OP)["run"]["items"]
        self.assertEqual(item["status"], "rejected")
        self.assertFalse(self.hub.tier3.decide(OP, self.card.view(OP)["run"]["id"], item["id"], True)["ok"])

    def test_no_difference_or_nonsense_gives_no_rule(self):
        self.record_three()
        for reply, rejected in ((dict(GOOD, anomaly="no"), 0), (dict(GOOD, op="==", value=3), 1),
                                (dict(GOOD, value="high"), 1),
                                (dict(GOOD, anomaly="maybe"), 1)):
            self.model.reply = reply
            self.assertTrue(self.card.ask(OP, PI, wait=True)["ok"])
            run = self.card.view(OP)["run"]
            self.assertEqual((run["items"], len(run["rejected"])), ([], rejected), reply)

    def test_the_model_is_asked_even_when_nothing_changed(self):
        for step, ma in (("normal", 131.0), ("changed", 132.0), ("normal_again", 131.0)):
            self.feed(ma)
            self.assertTrue(self.card.capture(OP, PI, step)["ok"])
        self.model.reply = {"anomaly": "no", "cause": "none", "op": "none", "value": 0}
        self.assertTrue(self.card.ask(OP, PI, wait=True)["ok"])
        self.assertEqual(len(self.model.asked), 1)
        self.assertFalse(self.card.view(OP)["pis"][PI]["differs"])          # the plain threshold, beside it
        run = self.card.view(OP)["run"]
        self.assertEqual((run["summary"]["anomaly"], run["items"], run["rejected"]), (False, [], []))

    def test_tools_are_answered_by_code_at_most_twice(self):
        self.record_three()
        replies = [{"tool": "try_rule", "op": ">", "value": 150}, {"tool": "show_rows", "which": "now"}, GOOD]
        self.model.reply = None
        asked = []
        self.hub.tier3.model = lambda messages, think=False: (asked.append(messages), json.dumps(replies.pop(0)))[1]
        self.card.ask(OP, PI, wait=True)
        run = self.card.view(OP)["run"]
        self.assertEqual(run["status"], "done", run)
        self.assertEqual(run["summary"]["tools"], ["try_rule", "show_rows"])
        first, second = asked[1][-1]["content"], asked[2][-1]["content"]
        self.assertIn("normal 0 of", first)
        self.assertIn("now 32 of 32", first)
        self.assertIn("10 readings", second)
        self.assertIn("answer now", second)
        self.assertEqual(len(run["items"]), 1)
        # a third request is not served: there is no answer
        replies = [{"tool": "show_rows", "which": "now"}] * 3
        self.card.ask(OP, PI, wait=True)
        run = self.card.view(OP)["run"]
        self.assertIsNone(run["summary"]["anomaly"])
        self.assertEqual(replies, [])

    def test_blind_trials_score_the_model_and_the_threshold(self):
        trials = self.card.trials
        trials.shuffle = lambda plan: plan.reverse()            # six without paper, then six with
        self.assertIn("new test", trials.act(OP, "record")["error"])
        self.assertFalse(trials.act(VIEWER, "new", PI)["ok"])
        self.assertTrue(trials.act(KIOSK, "new", PI)["ok"])
        for ma in (120.0, 121.0):
            self.feed(ma)
            self.assertTrue(trials.act(KIOSK, "record")["ok"])
        while (nxt := trials.view()["next"]):
            self.feed(190.0 if nxt["paper"] else 120.0)
            self.assertTrue(trials.act(KIOSK, "record")["ok"])
        self.assertTrue(trials.act(OP, "redo")["ok"])
        self.feed(190.0)
        self.assertTrue(trials.act(OP, "record")["ok"])

        asked = []

        def model(messages, think=False):
            asked.append(messages)
            high = "now minus normal: +6" in messages[1]["content"] or "now minus normal: +7" in messages[1]["content"]
            return json.dumps({"anomaly": "yes" if high else "no", "cause": "drag" if high else "none",
                               "op": ">" if high else "none", "value": 150 if high else 0})
        self.hub.tier3.model = model
        self.assertTrue(trials.ask(OP, wait=True)["ok"])
        view = self.card.view(OP)["trials"]
        self.assertEqual((view["waiting"], view["redone"], view["problem"]), (0, 1, None))
        want = {"caught": 6, "paper": 6, "false_alarms": 0, "clean": 6, "no_answer": 0}
        self.assertEqual(view["score"], {"model": want, "threshold": want})
        self.assertEqual(len(asked), 12)
        self.assertEqual(self.card.view(OP)["run"]["items"], [])          # trials never propose a rule
        for messages in asked:                      # nothing the model reads gives the answer away
            words = (messages[0]["content"] + messages[1]["content"]).lower()
            for secret in ("paper", "trial", "changed"):
                self.assertNotIn(secret, words)
        table = next(Path(self.card.folder).glob("trials_*.csv")).read_text()
        self.assertIn("SIMULATED", table)
        self.assertEqual(table.count("\n"), 14)                  # note, header, 12 trials
        self.assertEqual(SC.Trials(self.card).view()["score"], view["score"])       # survives a restart

    def test_a_model_that_cannot_be_reached_is_asked_again(self):
        trials = self.card.trials
        trials.act(OP, "new", PI)
        for _ in range(3):
            self.feed(120.0)
            self.assertTrue(trials.act(OP, "record")["ok"])

        def down(messages, think=False):
            raise OSError("no route")
        self.hub.tier3.model = down
        trials.ask(OP, wait=True)
        view = trials.view()
        self.assertEqual(view["waiting"], 1)
        self.assertIn("did not answer", view["problem"])
        self.hub.tier3.model = lambda messages, think=False: "I think it is fine"      # no JSON: counts, not re-asked
        trials.ask(OP, wait=True)
        self.assertEqual((trials.view()["waiting"], trials.view()["score"]["model"]["no_answer"]), (0, 1))

    def test_recording_normal_again_starts_over(self):
        self.record_three()
        self.feed(120)
        self.card.capture(OP, PI, "normal")
        self.assertIsNone(self.card.card(PI))
        self.assertEqual(list(self.card.view(OP)["pis"][PI]["steps"]), ["normal"])
        self.assertEqual(set(self.card.view(OP)["pis"]), set(C.FRED_MACHINES))


if __name__ == "__main__":
    unittest.main()

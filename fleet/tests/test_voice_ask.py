"""Question and task on host-pi's screen (fleet/hub/ask.py, records.py, fleet/voice/asking.py): record cards with no
model, a task to the 27B, and Stop that still stops. Same rig as test_voice_handsfree: fake hardware, fake clock."""
import unittest

from fleet.hub import ask as K
from fleet.hub import dictate as D
from fleet.hub import records as R
from fleet.tests.test_voice_handsfree import HandsFree
from fleet.tests.test_voice_bridge import KIOSK
from fleet.voice import asking as A
from fleet.voice import grammar as G

FINDINGS = [
    {"id": "L-001", "title": "Starting a FrED by voice", "claim": "Voice may start a FrED only after a spoken yes",
     "method": "Decided", "date": "2026-12-07", "status": "current"},
    {"id": "L-002", "title": "Fiber thinning from spool buildup", "claim": "Spool buildup alone thins the fiber 2.8%",
     "method": "Calculated", "date": "2026-12-03", "status": "current"},
    {"id": "L-003", "title": "Old voice rule", "claim": "Voice may never start a FrED", "method": "Decided",
     "date": "2026-12-01", "status": "replaced"},
]


class FakeAdvisor:
    def __init__(self):
        self.runs, self.asked, self.refuse = [], [], None

    def start(self, me, note="", talk=None, **_):
        if self.refuse:
            return {"ok": False, "error": self.refuse}
        self.asked.append((me["role"], note, talk))
        self.runs.append({"id": f"r{len(self.runs)}", "note": note, "talk": talk, "status": "running",
                          "started": 0.0, "finished": None, "summary": None, "items": [], "error": None})
        return {"ok": True, "id": self.runs[-1]["id"]}

    def view(self, me):
        return None

    def busy(self):
        return False


class Records(unittest.TestCase):
    def test_finds_the_right_one_skips_replaced_and_stays_quiet(self):
        index = R.Index(FINDINGS)
        self.assertEqual([f["id"] for f in index.search("can I start a fred by voice")], ["L-001"])
        self.assertEqual([f["id"] for f in index.search("why is the fibre thin")], ["L-002"])
        self.assertEqual(index.search("what is for lunch"), [])
        self.assertEqual(R.Index([]).search("anything at all"), [])

    def test_openings_and_bare_stops(self):
        self.assertEqual(A.opening("Question: why is it thin?"), ("question", "why is it thin?"))
        self.assertEqual(A.opening("Task."), ("task", ""))
        self.assertIsNone(A.opening("set the fan to forty"))
        self.assertTrue(A.bare_stop("stop hung pi"))
        self.assertFalse(A.bare_stop("why did hung pi stop"))

    def test_what_reads_like_a_question(self):
        for said in ("Why is the fiber thin?", "so why did hung pi stop", "What did we decide about the stepper?",
                     "does the spool change the diameter", "how hot do the pis get when running a model",
                     "what is the highest temperature we allow for the hot end"):
            self.assertTrue(A.guess(said), said)
        for said in ("how hot is isaac", "what's the heater at", "what is the status of all the machines",
                     "did hung pi trip", "can you start hung pi", "start hung pi", "why", "what now", "stop all"):
            self.assertFalse(A.guess(said), said)

    def test_a_question_that_mentions_stop_is_not_a_spoken_stop(self):
        for heard, stops in (("Question, did it stop?", False), ("Task stop all.", True), ("stop all", True),
                             ("question why did hung pi stop", False)):
            self.assertEqual(D.spoken_stop(G.parse, heard), stops, heard)


class Asking(HandsFree):
    def setUp(self):
        super().setUp()
        self.v.parse = G.parse                # the real grammar, not the bridge rig's fixed lines
        self.hub = self.v.hub
        self.hub.learn.findings = lambda: FINDINGS
        self.hub.tier3, self.hub.models = FakeAdvisor(), None      # no model switch: the hub only ever ran the 27B
        self.on()

    def ask(self, text):
        out = self.v.say(KIOSK, text, "handsfree")
        self.assertTrue(out["ok"], out)
        return out

    def test_a_question_shows_cards_and_asks_no_model(self):
        out = self.ask("Question, can I start a FrED by voice?")
        self.assertEqual((out["ask"]["state"], [c["id"] for c in out["ask"]["records"]]), ("cards", ["L-001"]))
        self.assertEqual(out["turn"]["reply"], "1 record on screen.")
        self.assertEqual(self.hub.tier3.asked, [])
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "idle")          # "start" inside a question starts nothing

    def test_question_then_the_sentence(self):
        self.assertEqual(self.ask("question")["ask"]["state"], "listening")
        out = self.ask("did it stop because of the fiber")
        self.assertEqual(out["ask"]["state"], "cards")
        self.ask("question")
        self.assertEqual(self.ask("no")["ask"]["state"], "closed")
        self.ask("question")
        self.r.clock.t += K.LISTEN_S + 1
        self.assertNotIn("ask", self.v.say(KIOSK, "we should get lunch", "handsfree"))

    def test_stop_still_stops(self):
        for lines in (["task stop all"], ["question", "stop"], ["question", "stop all"]):
            self.start()
            self.hear("yes")
            self.r.run(0.5)
            self.assertEqual(self.r.core.state, "running")
            for line in lines:
                out = self.v.say(KIOSK, line, "handsfree")
            self.r.run(1.0)
            self.assertNotEqual(self.r.core.state, "running", lines)
            self.assertNotIn("ask", out)
        self.assertEqual(self.hub.tier3.asked, [])

    def test_a_question_without_the_word_shows_cards_only_when_a_record_matches(self):
        out = self.ask("Why is the fiber thin?")
        self.assertEqual((out["ask"]["state"], [c["id"] for c in out["ask"]["records"]]), ("cards", ["L-002"]))
        self.assertTrue(out["ask"]["unsaid"])                                  # the screen asks for the word
        self.assertNotIn("unsaid", self.ask("question why is the fiber thin")["ask"])
        self.assertTrue(self.ask("what is for lunch")["ignored"])             # chatter: no card, nothing said
        self.assertTrue(self.ask("why did we start lunch so late")["ignored"])  # and "start" in it starts nothing
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "idle")
        self.assertNotIn("ask", self.hear_line("how hot is isaac"))             # a reading, not a record
        self.assertEqual(self.hub.tier3.asked, [])

    def hear_line(self, text):
        return self.v.say(KIOSK, text, "handsfree")

    def test_commands_still_work_after_a_question(self):
        self.ask("question can I start a fred by voice")
        self.assertIn("Say confirm", self.hear("start isaac")["reply"])

    def test_a_task_goes_to_the_27b_with_the_records_and_its_answer_comes_back(self):
        out = self.ask("task why is the fiber thin")
        self.assertEqual(out["ask"]["state"], "working")
        role, note, talk = self.hub.tier3.asked[0]
        self.assertEqual((role, note), ("kiosk", "why is the fiber thin"))
        self.assertTrue(talk[0].startswith("L-002:"), talk)
        run = out["ask"]["run"]
        self.assertFalse(self.v.switch(KIOSK, "answer", run)["ok"])           # not done yet
        self.hub.tier3.runs[0].update(status="done", finished=600.0, summary={"diagnosis": "Spool buildup."},
                                      items=[{}, {}])
        got = self.v.switch(KIOSK, "answer", run)
        self.assertEqual((got["ask"]["answer"], got["ask"]["minutes"]), ("Spool buildup.", 10))
        self.assertIn("2 suggestions to approve", got["turn"]["reply"])

    def test_send_it_gives_the_last_question_to_the_27b(self):
        self.ask("question why is the fiber thin")
        self.assertEqual(self.ask("send it")["ask"]["state"], "working")
        self.assertEqual(self.hub.tier3.asked[0][1], "why is the fiber thin")

    def test_a_refused_task_says_why_and_the_button_can_try_again(self):
        self.hub.tier3.refuse = "Tier 3 is already running."
        self.assertEqual(self.ask("task check the fiber")["ask"]["error"], "Tier 3 is already running.")
        self.hub.tier3.refuse = None
        self.assertEqual(self.v.switch(KIOSK, "task", "check the fiber")["ask"]["state"], "working")

    def test_only_the_host_pi_screen_may_send_a_task(self):
        out = self.v.switch({"user": "someone", "role": "operator", "login": "x"}, "task", "check the fiber")
        self.assertFalse(out["ok"])
        self.assertEqual(self.hub.tier3.asked, [])


def load_tests(loader, tests, pattern):
    """Only this file's own tests: HandsFree's run in test_voice_handsfree."""
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(Records))
    own = [n for n in vars(Asking) if n.startswith("test_")]
    suite.addTests(Asking(n) for n in own)
    return suite


if __name__ == "__main__":
    unittest.main()

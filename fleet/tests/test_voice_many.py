"""Several FrEDs or several parts in one sentence: what is read (fleet/voice/many.py) and what is done with it on
host-pi's screen (fleet/hub/voice_many.py). Same rig as test_voice_handsfree: only isaac-pi has a fred-core; the
four-FrED order is checked against a stand-in for the hub's core bridge."""
import unittest

from fleet.tests.test_core_bridge import PI
from fleet.tests.test_voice_bridge import KIOSK, Base
from fleet.voice import contract as C
from fleet.voice import many as M

ALL = C.MACHINES
H, I, B, Y = ALL


class Words(unittest.TestCase):
    def read(self, text):
        m = M.parse(text)
        self.assertIsNotNone(m, text)
        self.assertIsNone(m.refuse, text)
        return m.machines, m.on, m.off, dict(m.levels)

    def test_several_freds(self):
        for text in ("start all", "start all pis", "start all pies", "start everything", "start all of them"):
            self.assertEqual(self.read(text), (ALL, ("heater",), (), {}), text)
        self.assertEqual(self.read("start hung pi and baran pi")[0], (H, B))
        self.assertEqual(self.read("start all except isaac")[0], (H, B, Y))

    def test_several_parts(self):
        self.assertEqual(self.read("start hung pi with fan and extruder"),
                         ((H,), ("heater", "fan", "extruder"), (), {}))
        self.assertEqual(self.read("start hung pie fan and extruders")[1], ("heater", "fan", "extruder"))
        self.assertEqual(self.read("turn on the heater and extruder on all"), (ALL, ("heater", "extruder"), (), {}))
        self.assertEqual(self.read("turn on all motors on baran pi"), ((B,), ("spool", "extruder"), (), {}))
        self.assertEqual(self.read("start hung pi with fan at 50 and extruder at 3"),
                         ((H,), ("heater", "fan", "extruder"), (), {"fan_pct": 50, "extruder_rpm": 3}))
        self.assertEqual(self.read("set heater to a hundred and ten and the fan to 50 on yoon pi"),
                         ((Y,), (), (), {"temp_c": 110, "fan_pct": 50}))
        self.assertEqual(self.read("set fan and spool to 40 on all"), (ALL, (), (), {"fan_pct": 40, "spool_pct": 40}))

    def test_motor_words_and_percent(self):
        self.assertEqual(self.read("turn on the spool motor on hung pi and baran pi"), ((H, B), ("spool",), (), {}))
        self.assertIsNone(M.parse("turn off the stepper motor on all"))     # one part off: the grammar's line
        self.assertEqual(self.read("set stepper and spool to 50 percent on all"),
                         (ALL, (), (), {"extruder_rpm": 10, "spool_pct": 50}))
        self.assertEqual(self.read("set fan to 40 percent and stepper to 3 on yoon pi")[3],
                         {"fan_pct": 40, "extruder_rpm": 3})
        self.assertIn("degrees, not percent", M.parse("heater at 80 percent on hung pi").refuse)

    def test_on_in_front_of_a_name_never_switches_on_when_the_line_says_off_or_set(self):
        for text in ("turn off the heater and extruder on yoon pi", "stop heater and extruder on yoon pi",
                     "heater and extruder off on yoon pi", "turn the heater and extruder on yoon pi off"):
            self.assertEqual(self.read(text), ((Y,), (), ("heater", "extruder"), {}), text)
        self.assertEqual(self.read("heater off and fan on on hung pi"), ((H,), ("fan",), ("heater",), {}))
        self.assertEqual(self.read("turn off all motors"), (ALL, (), ("spool", "extruder"), {}))

    def test_not_a_combined_line(self):
        for text in ("start hung pi", "fan on hung pi", "all fans off", "set all fans to 50", "stop all", "yes",
                     "don't start all", "what is the heater and fan", "we should start all of them tomorrow",
                     "heater and fan", "status of all"):
            self.assertIsNone(M.parse(text), text)

    def test_refused_with_a_reason(self):
        for text, word in (("turn on heater and extruder", "Name the FrEDs"),
                           ("fan on hung pi and heater on baran pi", "One list"),
                           ("set heater to 300 and fan to 50 on all", "Out of range"),
                           ("turn off the fan and set the heater on hung pi", "No number")):
            self.assertIn(word, M.parse(text).refuse or "", text)


class Said(Base):
    def hear(self, text):
        if not self.v.handsfree.on():
            self.assertTrue(self.v.switch(KIOSK, "handsfree", True)["ok"])
        out = self.v.say(KIOSK, text, "handsfree")
        self.assertTrue(out["ok"], out)
        return out.get("turn")

    def ask(self, text):
        t = self.hear(text)
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"), t["reply"])
        return t

    def yes(self, t):
        self.hear("yes")
        self.r.run(0.5)
        return self.turn(t["id"], KIOSK)

    def on_parts(self):
        return [p for p, on in self.r.core.parts.items() if on]

    def test_start_all_names_who_is_left_out(self):
        t = self.ask("start all pis")
        self.assertIn("Say confirm to start isaac-pi", t["reply"])
        self.assertIn("Not hung-pi, baran-pi and yoon-pi: no contact.", t["reply"])
        self.assertEqual(self.r.core.state, "idle")
        done = self.yes(t)
        self.assertEqual((self.r.core.state, self.on_parts()), ("running", ["heater"]), done["reply"])

    def test_one_yes_switches_on_every_part_named(self):
        t = self.ask("start isaac with fan and extruder")
        self.assertIn("extruder 0 RPM", t["reply"])
        self.assertEqual(self.on_parts(), [])
        done = self.yes(t)
        self.assertEqual(self.on_parts(), ["heater", "fan", "extruder"], done["reply"])

    def test_two_levels_wait_for_the_yes_and_off_does_not(self):
        t = self.ask("set heater to 100 and fan to 50 on isaac")
        before = dict(self.v.hub.core.view()["pis"][PI]["desired"])
        self.assertNotEqual(before["temp_c"], 100)
        self.yes(t)
        after = self.v.hub.core.view()["pis"][PI]["desired"]
        self.assertEqual((after["temp_c"], after["fan_pct"], self.r.core.state), (100, 50, "idle"))
        self.yes(self.ask("start isaac with fan"))
        self.assertEqual(self.hear("heater and fan off on isaac")["state"], "done")
        self.r.run(0.5)
        self.assertEqual(self.on_parts(), [])

    def test_off_everything_is_stop(self):
        self.yes(self.ask("start isaac with fan"))
        t = self.hear("turn off everything on isaac")
        self.r.run(0.5)
        self.assertEqual((self.r.core.state, self.on_parts()), ("idle", []), t["reply"])

    def test_a_stop_after_the_question_or_during_the_start_wins(self):
        t = self.ask("start isaac with fan")
        self.v.hub.act(KIOSK, PI, "stop")
        self.assertNotEqual(self.yes(t)["state"], "done")
        self.assertEqual(self.r.core.state, "idle")
        t = self.ask("start isaac with fan")
        sleep = self.v.sleep
        self.v.sleep = lambda s: (self.v.hub.act(KIOSK, PI, "stop"), sleep(s))    # Stop between start and confirm
        done = self.yes(t)
        self.assertEqual((self.r.core.state, self.on_parts()), ("idle", []), done["reply"])
        self.assertIn("stopped", done["reply"])


class Heard(unittest.TestCase):
    """The fast recogniser's sentence is passed on whole, with two numbers or "on" at its end."""

    def hear(self, said):
        from fleet.hub import quick_words as Q
        q = Q.QuickWords(client=object())
        q._transcribe = lambda pcm, check=False: said
        Q_pcm, Q.pcm_of = Q.pcm_of, lambda wav: b"\0" * 200000
        try:
            return q.hear(b""), Q
        finally:
            Q.pcm_of = Q_pcm

    def test_combined_sentences_are_not_asked_again(self):
        for said in ("start all", "set heater to one hundred and fan to fifty on yoon pie", "turn all the fans on",
                     "start hung pie and barren pie", "turn the fan on yoon pie on"):
            self.assertEqual(self.hear(said)[0], said)

    def test_an_unknown_word_still_means_ask_again_or_ignore(self):
        got, Q = self.hear("start all [unk] and fan")
        self.assertIn(got, (Q.AGAIN, Q.IGNORE))


class FakeCores:
    def __init__(self):
        self.calls = []
        self.pis = {pi: {"stale": False, "telemetry": {"state": "idle", "parts": {}},
                         "desired": {"temp_c": 95, "fan_pct": 30, "spool_pct": 0, "extruder_rpm": 0}} for pi in ALL}
        self.pis[B]["telemetry"]["state"] = "tripped"

    def view(self):
        return {"pis": self.pis}

    def request(self, me, pi, action):
        self.calls.append((action, pi))
        return {"ok": pi != Y or action != "start", "state": "running", "error": "No reply."}


class FourFreds(Base):
    def test_every_start_then_one_wait_then_every_confirm(self):
        self.assertTrue(self.v.switch(KIOSK, "handsfree", True)["ok"])
        real, fake, waits = self.v.hub.core, FakeCores(), []
        self.v.hub.core, self.v.sleep = fake, lambda s: waits.append(len(fake.calls))
        try:
            t = self.v.say(KIOSK, "start all", "handsfree")["turn"]
            self.assertEqual(t["reply"], "Say confirm to start hung-pi, isaac-pi and yoon-pi: heater 95 degrees. "
                                         "Not baran-pi: tripped.")
            self.assertEqual(fake.calls, [])
            self.v.say(KIOSK, "yes", "handsfree")
        finally:
            self.v.hub.core = real
        self.assertEqual(fake.calls, [("start", H), ("start", I), ("start", Y), ("confirm", H), ("confirm", I)])
        self.assertEqual(waits[0], 3)
        self.assertIn("Failed on yoon-pi: no reply.", self.turn(t["id"], KIOSK)["reply"])


del Base       # so unittest doesn't collect the shared fixture twice

if __name__ == "__main__":
    unittest.main()

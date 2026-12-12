"""Talk asks instead of acting when it isn't sure (fleet/voice/doubt.py): messy or noisy level changes wait for a yes,
a missing piece is asked for, every sentence heard is kept, and a trip is read aloud. The real grammar, the same hub
rig as test_voice_bridge, and no recogniser or mic."""
import array
import io
import random
import unittest
import wave

from fleet.hub import quick_words as Q
from fleet.hub import voice_handsfree as H
from fleet.tests.test_core_bridge import OP, PI
from fleet.tests.test_voice_bridge import KIOSK, Base
from fleet.voice import doubt as D
from fleet.voice import grammar as G


def sound(voice, room, seconds=1.5):
    """A clip with a "voice" (loud noise) in its middle third and the room's noise all through."""
    rnd, n = random.Random(1), int(16000 * seconds)
    a = array.array("h", (rnd.randint(-room, room) + (rnd.randint(-voice, voice) if n // 3 < i < 2 * n // 3 else 0)
                          for i in range(n)))
    return a.tobytes()


def wav(pcm):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return b.getvalue()


class Words(unittest.TestCase):
    def test_a_tidy_level_change_is_clean(self):
        for line in ("fan 40 on hung pie", "set the heater on hung pie to one hundred forty degrees",
                     "turn the fan up on yoon pi", "winding faster on isaac pie", "heater up a little bit",
                     "make it thicker", "heater to one oh five"):
            self.assertTrue(D.clean(line), line)

    def test_the_lines_that_were_misread_on_7_december_are_not(self):
        for line in ("oh thicker", "increase temperature yeah party mode"):
            self.assertFalse(D.clean(line), line)

    def test_only_a_tidy_line_is_questioned(self):
        self.assertEqual(D.gap("set the fan on yoon pi")[0], "number")
        self.assertEqual(D.gap("set it to fifty on yoon pi")[0], "setting")
        self.assertIsNone(D.gap("we should set it up for the demo tomorrow"))
        self.assertIsNone(D.gap("the fan on yoon pi is forty"))

    def test_the_answer_is_put_into_the_sentence(self):
        for piece, line, reply, want in (
                ("number", "set the fan on yoon pi", "forty", ("set", "yoon-pi", "fan_pct", 40.0)),
                ("number", "set the fan on yoon pi", "to forty percent", ("set", "yoon-pi", "fan_pct", 40.0)),
                ("setting", "set it to fifty on yoon pi", "the fan", ("set", "yoon-pi", "fan_pct", 50.0)),
                ("fred", "start", "yoon", ("start", "yoon-pi", None, None))):
            i = G.parse(D.fill(piece, line, reply)).intent
            self.assertEqual((i.action, i.machine, i.setting, i.value), want, (line, reply))

    def test_other_talk_does_not_answer(self):
        for piece, reply in (("number", "lunch"), ("number", "stop"), ("setting", "yes"), ("fred", "everyone"),
                             ("direction", "sideways")):
            self.assertIsNone(D.fill(piece, "set the fan on yoon pi", reply), (piece, reply))

    def test_voice_over_the_room(self):
        self.assertGreater(D.margin_db(sound(8000, 100)), 25)
        self.assertLess(D.margin_db(sound(3000, 2000)), D.NOISY_DB)
        self.assertIsNone(D.margin_db(b"\0\0" * 800))


class Scripted:
    """The recogniser: the command list hears `first`, then each faster copy gets the next of `again`."""

    def __init__(self, first, *again):
        self.heard, self.kinds = [first, *again], {}

    def feed(self, sid, pcm, check=False):
        self.kinds[sid] = check
        return ""

    def end(self, sid):
        if self.kinds[sid]:
            return "[unk]"
        return self.heard.pop(0) if len(self.heard) > 1 else self.heard[0]


class ShutDown(unittest.TestCase):
    def test_shut_something_down_is_a_stop(self):
        for line in ("shut everything down", "shut it down", "shut it all down", "shut all down"):
            self.assertEqual(G.parse(line).intent.action, "stop_all", line)


class Sound(unittest.TestCase):
    def heard(self, pcm, *lines, **kw):
        q = Q.QuickWords(Scripted(*lines))
        said = q.hear(wav(pcm), **kw)
        return said, q.doubt_of(said), q

    def test_the_same_three_times_is_trusted(self):
        said, why, _ = self.heard(sound(8000, 100), "fan forty on hung pie")
        self.assertEqual((said, why), ("fan forty on hung pie", None))

    def test_heard_differently_or_in_noise_is_in_doubt(self):
        quiet, noisy = sound(8000, 100), sound(3000, 2000)
        self.assertEqual(self.heard(quiet, "fan forty on hung pie", "fan fourteen on hung pie")[1], "twice")
        self.assertEqual(self.heard(noisy, "fan forty on hung pie")[1], "noise")

    def test_a_change_with_no_verb_needs_a_fred_to_count(self):
        self.assertEqual(self.heard(sound(8000, 100), "fan forty")[0], Q.IGNORE)
        self.assertEqual(self.heard(sound(8000, 100), "hung heater is five")[0], Q.IGNORE)

    def test_a_bare_answer_gets_through_only_when_asked_for(self):
        self.assertEqual(self.heard(sound(8000, 100), "forty")[0], Q.IGNORE)
        self.assertEqual(self.heard(sound(8000, 100), "forty", answer=lambda s: s == "forty")[0], "forty")
        self.assertEqual(self.heard(sound(8000, 100), "stop", answer=lambda s: True)[0], "stop")


class Talk(Base):
    def setUp(self):
        super().setUp()
        self.v.parse = G.parse
        self.assertTrue(self.v.switch(KIOSK, "handsfree", True)["ok"])

    def hear(self, text, target=None):
        out = self.v.say(KIOSK, text, "handsfree", target)
        self.assertTrue(out["ok"], out)
        self.r.run(0.5)
        return out.get("turn")

    def level(self, key="fan_pct"):
        return self.r.hub.core.view()["pis"][PI]["desired"][key]

    def test_a_clean_change_is_still_immediate(self):
        self.hear("fan to 40 on isaac pi")
        self.assertEqual(self.level(), 40)

    def test_a_messy_change_waits_for_yes(self):
        was = self.level("temp_c")
        t = self.hear("increase temperature yeah party mode on isaac pi")
        self.assertEqual(t["state"], "needs_confirm")
        self.assertTrue(t["reply"].startswith("Say confirm:") and t["reply"].endswith("Not sure I got that."), t["reply"])
        self.assertIn("Say confirm", t["reply"])
        self.assertEqual(self.level("temp_c"), was)
        self.hear("yes")
        self.assertEqual(self.level("temp_c"), was + 5)

    def test_no_and_another_command_drop_a_doubtful_change(self):
        was = self.level("temp_c")
        for then in ("no", "fan to 30 on isaac pi"):
            self.hear("heater up yeah isaac pi")
            self.hear(then)
            self.hear("yes")
            self.assertEqual(self.level("temp_c"), was, then)

    def test_a_noisy_change_waits_for_yes(self):
        self.v.handsfree.words.doubt_of = lambda text: "noise"
        t = self.hear("fan to 40 on isaac pi")
        self.assertTrue(t["reply"].startswith("Say confirm:") and t["reply"].endswith("It's noisy here."), t["reply"])
        self.assertNotEqual(self.level(), 40)

    def test_a_missing_number_is_asked_for(self):
        t = self.hear("set the fan on isaac pi")
        self.assertEqual(t["reply"], "What number?")
        self.hear("forty")
        self.assertEqual(self.level(), 40)

    def test_a_start_without_a_name_asks_then_still_needs_yes(self):
        self.assertEqual(self.hear("start")["reply"], "Which FrED?")
        t = self.hear("isaac")
        self.assertEqual((t["state"], self.r.core.state), ("needs_confirm", "idle"))
        self.hear("yes")
        self.assertEqual(self.r.core.state, "running")

    def test_stop_no_and_time_end_the_question(self):
        was = self.level()
        for then in ("stop", "no", None):
            self.hear("set the fan on isaac pi")
            if then:
                self.hear(then)
            else:
                self.r.clock.t += H.ASK_S + 1
            self.assertIsNone(self.hear("forty"), then)
            self.assertEqual(self.level(), was, then)

    def test_room_talk_is_kept_but_not_answered(self):
        self.assertIsNone(self.hear("we should get lunch"))
        rows = [r[0] for r in self.r.hub.db.execute("SELECT detail FROM audit WHERE action = 'heard'")]
        self.assertEqual(rows, ['"we should get lunch" -> ignored'])
        self.assertNotIn("heard", [a["action"] for a in self.r.hub.audit(50)])     # not on the website's list

    def test_a_trip_is_read_aloud_by_the_screen_only(self):
        self.assertFalse(self.v.switch(KIOSK, "alert", PI)["ok"])                  # nothing has tripped
        self.r.core.guard.trip = "overtemp"
        self.r.run(1)
        self.assertFalse(self.v.switch(OP, "alert", PI)["ok"])
        out = self.v.switch(KIOSK, "alert", PI)
        self.assertIn(f"{PI} tripped", out["turn"]["reply"])
        self.assertTrue(self.v.speak(KIOSK, out["turn"]["id"]).startswith(b"RIFF"))


del Base       # so unittest doesn't collect the shared fixture twice

if __name__ == "__main__":
    unittest.main()

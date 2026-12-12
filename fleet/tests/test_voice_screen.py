"""Talk and the rest of host-pi's screen: what is read (fleet/voice/screen.py), what is done with it
(fleet/hub/voice_screen.py), and how the fast recogniser's second word list is used (fleet/hub/quick_words.py).
Same rig as test_voice_handsfree: only isaac-pi has a fred-core."""
import unittest

from fleet.hub import quick_words as Q
from fleet.tests.test_core_bridge import PI
from fleet.tests.test_voice_bridge import KIOSK, Base
from fleet.voice import contract as C
from fleet.voice import many as M
from fleet.voice import screen as S

H, I, B, Y = C.MACHINES


class Words(unittest.TestCase):
    def test_every_page_has_words(self):
        for text, view in (("go home", "home"), ("back", "back"), ("close", "close"), ("show help", "help"),
                           ("scroll up", "up"), ("scroll down", "down"), ("show learned", "learned"),
                           ("show fleet", "fleet"), ("show fred tab", "fred"), ("open advisor", "tier3"),
                           ("show learnings", "learnings"), ("open control", "control"),
                           ("show storage", "storage"), ("show team", "team"), ("show tests", "tests")):
            page = S.parse(text)
            self.assertEqual((page.kind, page.view), ("view", view), text)
        for text, view in (("show yoon pi", "machine"), ("open yoon pi limits", "limits"),
                           ("show the warnings on yoon pi", "status")):
            page = S.parse(text)
            self.assertEqual((page.view, page.machines), (view, (Y,)), text)

    def test_limits(self):
        for text, key, value, delta in (("set the max temperature to 150 on yoon pi", "cutoff_c", 150, None),
                                        ("raise the max temperature on yoon pi", "cutoff_c", None, 5),
                                        ("lower the hub timeout by 2 on yoon pi", "link_s", None, -2),
                                        ("set the jam time to 3 seconds on yoon pi", "spool_jam_s", 3, None),
                                        ("raise the jam time on yoon pi", "spool_jam_s", None, 0.5),
                                        ("what is the cutoff on yoon pi", "cutoff_c", None, None)):
            page = S.parse(text)
            self.assertEqual((page.kind, page.key, page.value, page.delta, page.machines),
                             ("limit", key, value, delta, (Y,)), text)
        self.assertIn("Out of range", S.parse("set the max temperature to 500 on yoon pi").refuse)

    def test_other_commands(self):
        for text, kind, pis in (("clear trip", "clear_trip", ()), ("dismiss the warning", "ack", ()),
                                ("cancel the start on yoon pi", "cancel_start", (Y,)),
                                ("take a photo of all", "photo", (C.ALL,)),
                                ("status of hung pi and baran pi", "status", (H, B)),
                                ("turn on tier two on hung pi and baran pi", "tier2", (H, B)),
                                ("talk off", "talk_off", ()), ("save it", "save", ())):
            page = S.parse(text)
            self.assertIsNotNone(page, text)
            self.assertEqual((page.kind, set(page.machines)), (kind, set(pis)), text)

    def test_commands_and_chat_stay_with_the_grammar(self):
        for text in ("start all", "stop all", "yes", "no", "fan 40 on hung pi", "photo of yoon pi", "stop listening",
                     "enable tier two on all", "we should show them the storage room", "set the temperature to 100",
                     "the cut off valve is closed", "go home early today"):
            self.assertIsNone(S.parse(text), text)

    def test_up_and_down_on_several(self):
        m = M.parse("turn the fan and spool down on yoon pi by 10")
        self.assertEqual((m.machines, dict(m.nudges), m.refuse), ((Y,), {"fan_pct": -10, "spool_pct": -10}, None))
        m = M.parse("raise the heater and fan on all")
        self.assertEqual((m.machines, [k for k, _ in m.nudges]), (C.MACHINES, ["temp_c", "fan_pct"]))


class Said(Base):
    def hear(self, text, target=None):
        if not self.v.handsfree.on():
            self.assertTrue(self.v.switch(KIOSK, "handsfree", True)["ok"])
        out = self.v.say(KIOSK, text, "handsfree", target)
        self.assertTrue(out["ok"], out)
        return out

    def done(self, card):
        self.r.run(0.6)
        return self.turn(card["id"], KIOSK)

    def limit(self):
        return self.r.core.safety["cutoff_c"]

    def trip(self):
        self.r.core.guard.trip = "overtemp"
        self.r.core.state = "tripped"
        self.r.run(0.6)

    def test_pages_are_handed_to_the_screen_and_change_nothing(self):
        self.assertEqual(self.hear("show storage")["screen"], {"view": "storage", "pi": None})
        self.assertEqual(self.hear("open isaac pi limits")["screen"], {"view": "limits", "pi": PI})
        self.assertEqual(self.hear("show limits", target=PI)["screen"], {"view": "limits", "pi": PI})
        self.assertEqual(self.r.core.state, "idle")

    def test_close_drops_the_question(self):
        t = self.hear("start isaac")["turn"]
        self.hear("close")
        self.assertIsNone(self.hear("yes").get("turn"))
        self.assertNotEqual(self.done(t)["state"], "done")
        self.assertEqual(self.r.core.state, "idle")

    def test_a_safety_limit_needs_save_it_and_a_yes_does_not_do(self):
        before = self.limit()
        t = self.hear("set the max temperature to 150 on isaac pi")["turn"]
        self.assertEqual(t["state"], "needs_confirm", t["reply"])
        self.assertIn("Say save it", t["reply"])
        self.assertEqual(self.hear("yes")["turn"]["reply"], "Say save it, or no.")
        self.r.run(0.6)
        self.assertEqual(self.limit(), before)
        self.hear("save it")
        self.assertEqual(self.done(t)["state"], "done")
        self.assertEqual(self.limit(), 150)
        self.assertIn("150", self.hear("what is the max temperature on isaac pi")["turn"]["reply"])

    def test_a_stop_after_the_limit_question_wins(self):
        before = self.limit()
        t = self.hear("set the max temperature to 150 on isaac pi")["turn"]
        self.v.hub.act(KIOSK, PI, "stop")
        self.hear("save it")
        self.assertNotEqual(self.done(t)["state"], "done")
        self.assertEqual(self.limit(), before)

    def test_clear_trip_waits_for_yes(self):
        self.assertEqual(self.hear("clear trip")["turn"]["reply"], "Nothing there is tripped.")
        self.trip()
        t = self.hear("clear trip")["turn"]
        self.assertEqual(t["state"], "needs_confirm", t["reply"])
        self.assertEqual(self.r.core.state, "tripped")
        self.assertIsNone(self.hear("send").get("turn"))          # "send" is for message cards only
        self.hear("yes")
        self.assertEqual(self.done(t)["state"], "done")
        self.assertEqual(self.r.core.state, "idle")

    def test_dismiss_warning(self):
        self.assertEqual(self.hear("dismiss the warning")["turn"]["reply"], "No warning to dismiss.")
        self.r.core._spool_check = lambda now, rpm: None      # keep the warning up while idle
        self.r.core.spool_warning = True
        self.r.run(0.6)
        self.hear("dismiss the warning")
        self.r.run(0.6)
        self.assertTrue(self.r.core.spool_seen)

    def test_cancel_ends_a_start_pressed_on_the_screen(self):
        for line in ("no", "cancel the start"):
            self.assertTrue(self.v.hub.core.request(KIOSK, PI, "start")["ok"])
            self.r.run(0.6)
            self.assertEqual(self.r.core.state, "armed")
            self.hear(line)
            self.r.run(0.6)
            self.assertEqual(self.r.core.state, "idle", line)

    def test_status_of_several_and_talk_off(self):
        reply = self.hear("status of isaac pi and baran pi")["turn"]["reply"]
        self.assertIn("isaac-pi", reply)
        self.assertIn("baran-pi", reply)
        self.assertIs(self.hear("talk off")["handsfree"], False)
        self.assertFalse(self.v.handsfree.on())

    def test_doctor_words_are_not_a_start(self):
        said = []
        self.v.hub.doctor = type("D", (), {"view": lambda _, me: {"session": {"id": "s"}}})()
        self.assertTrue(self.v.switch(KIOSK, "handsfree", True)["ok"])
        self.v.say, real = lambda me, text, via, target=None: said.append((text, via)) or {"ok": True}, self.v.say
        self.addCleanup(setattr, self.v, "say", real)
        self.v.handsfree.line(KIOSK, "start video")
        self.assertEqual(said, [("start video", "voice")])


class Heard(unittest.TestCase):
    """The screen's word list is a second hearing, used only for a whole screen command."""

    def hear(self, main, page="[unk]"):
        q, asked = Q.QuickWords(client=object()), []

        def transcribe(pcm, check=0):
            asked.append(check)
            return page if check == Q.PAGE_LIST else "[unk]" if check else main

        q._transcribe = transcribe
        real, Q.pcm_of = Q.pcm_of, lambda wav: b"\0" * 200000
        try:
            return q.hear(b""), asked
        finally:
            Q.pcm_of = real

    def test_a_screen_command_comes_from_the_second_list(self):
        self.assertEqual(self.hear("[unk]", "show storage")[0], "show storage")
        self.assertEqual(self.hear("[unk] fan", "close")[0], "close")

    def test_half_a_screen_command_is_room_talk(self):
        self.assertEqual(self.hear("[unk]", "show [unk] storage")[0], Q.IGNORE)
        self.assertEqual(self.hear("[unk]", "the max")[0], Q.IGNORE)

    def test_show_heard_as_kill_is_looked_at_again(self):
        self.assertEqual(self.hear("kill help", "show help")[0], "show help")
        self.assertEqual(self.hear("kill yoon pie", "show yoon pie")[0], "show yoon pie")
        self.assertEqual(self.hear("thicker the tripped on barren pie", "clear the trip on barren pie")[0],
                         "clear the trip on barren pie")

    def test_a_real_stop_stands(self):
        for main, page in (("stop all", "show all"), ("stop yoon pie", "show yoon pie"),
                           ("kill yoon pie", "kill yoon pie"), ("kill all", "help all"), ("kill all", "talk off"),
                           ("kill all", "close"), ("kill all", "show [unk]"), ("kill all", "show all"), ("kill yoon", "show yoon")):
            self.assertEqual(self.hear(main, page)[0], main, (main, page))

    def test_a_command_never_waits_for_it(self):
        for said in ("start hung pie", "stop all", "set hung pie fan to fifty", "stop yoon pie"):
            got, asked = self.hear(said, "show storage")
            self.assertNotEqual(got, "show storage", said)
            self.assertNotIn(Q.PAGE_LIST, asked, said)


del Base       # so unittest doesn't collect the shared fixture twice

if __name__ == "__main__":
    unittest.main()

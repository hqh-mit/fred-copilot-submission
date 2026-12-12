"""Hands-free on host-pi's screen (fleet/hub/voice_handsfree.py): Start and On by voice, only after a spoken yes.
Same rig as test_voice_bridge: a real hub and fred-core on fake hardware, a fake grammar and a fake clock."""
import unittest

from fleet.doctor import contract as D
from fleet.hub import quick_words as Q
from fleet.hub import voice_handsfree as H
from fleet.tests.fake_doctor import FakeMedia
from fleet.tests.test_core_bridge import OP, PI
from fleet.tests.test_voice_bridge import KIOSK, Base


class HandsFree(Base):
    def on(self):
        out = self.v.switch(KIOSK, "handsfree", True)
        self.assertTrue(out["ok"], out)

    def hear(self, text, me=KIOSK):
        out = self.v.say(me, text, "handsfree")
        self.assertTrue(out["ok"], out)
        return out.get("turn")

    def start(self):
        self.on()
        t = self.hear("start isaac")
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"))
        self.assertIn("Say confirm", t["reply"])
        self.assertEqual(self.r.core.state, "idle")             # the question alone switches nothing on
        return t

    def test_start_then_spoken_yes_switches_the_heater_only(self):
        t = self.start()
        self.assertEqual(self.hear("yes")["id"], t["id"])        # the page reads out this card's ending
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "running")
        self.assertEqual([p for p, on in self.r.core.parts.items() if on], ["heater"])
        self.assertEqual(self.turn(t["id"], KIOSK)["reply"], "isaac-pi started: heater on.")

    def test_a_part_on_needs_its_own_yes(self):
        self.start()
        self.hear("yes")
        self.r.run(0.5)
        self.assertEqual(self.hear("fan on please")["state"], "needs_confirm")
        self.assertFalse(self.r.core.parts["fan"])
        self.hear("yes")
        self.r.run(0.5)
        self.assertTrue(self.r.core.parts["fan"])

    def test_loose_yes_and_room_talk_do_not_confirm(self):
        self.start()
        self.assertIsNone(self.hear("ok"))
        self.assertIsNone(self.hear("we should get lunch"))
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "idle")

    def test_no_stop_another_command_and_time_all_cancel_the_question(self):
        for line in ("no", "stop", "fan 40", None):
            t = self.start()
            if line:
                self.hear(line)
            else:
                self.r.clock.t += H.ASK_S + 1
            self.hear("yes")
            self.r.run(0.5)
            self.assertEqual(self.r.core.state, "idle", line)
            self.assertNotEqual(self.turn(t["id"], KIOSK)["state"], "done", line)

    def test_one_named_fred_only(self):
        self.on()
        out = self.v.say(KIOSK, "start", "handsfree", PI)       # a selected tile is not a name
        self.assertEqual((out["turn"]["state"], out["turn"]["reply"]), ("answered", "Which FrED?"))
        self.assertEqual(self.hear("yes"), None)                # a yes to that question switches nothing on
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "idle")

    def test_only_the_host_pi_screen(self):
        for me in (OP, D.ROOM_USER):
            self.assertFalse(self.v.switch(me, "handsfree", True)["ok"])
        self.on()
        for me in (OP, D.ROOM_USER):
            self.assertFalse(self.v.say(me, "start isaac", "handsfree")["ok"])
            self.assertEqual(self.say("start isaac", me=me, via="voice")["state"], "refused")
        self.assertEqual(self.r.core.state, "idle")

    def test_off_by_click_or_by_time_ends_everything(self):
        for end in ("click", "time"):
            self.start()
            if end == "click":
                self.assertTrue(self.v.switch(KIOSK, "handsfree", False)["ok"])
            else:
                self.r.clock.t += H.IDLE_OFF_S + 1
            out = self.v.say(KIOSK, "yes", "handsfree")
            self.assertEqual((out["ok"], out["handsfree"]), (False, False), end)
            self.assertFalse(self.v._switch_on(KIOSK, "control"), end)
            self.assertEqual(self.say("yes", me=KIOSK, via="voice")["reply"], "Nothing is waiting for confirm.")
            self.assertEqual(self.r.core.state, "idle", end)

    # the fast recogniser's answers (fleet/hub/quick_words.py), here scripted
    def mic(self, said):
        self.v.handsfree.words = type("W", (), {"hear": lambda _, wav, doctor_open=False, answer=None: said,
                                                "heard": "", "db": None, "doubt_of": lambda _, text: None})()
        return self.v.audio(KIOSK, b"RIFF", dictate=True)

    def test_fast_words_are_handed_to_the_page_without_whisper(self):
        self.on()
        self.v.stt = lambda wav: self.fail("whisper was used")
        self.assertEqual(self.mic("start isaac"), {"ok": True, "heard": "start isaac"})
        self.assertFalse(self.mic(Q.IGNORE)["ok"])
        self.assertEqual(self.mic(Q.AGAIN)["turn"]["reply"], "Say that again.")

    def test_unclear_while_asking_gets_one_prompt_and_yes_still_works(self):
        t = self.start()
        self.assertEqual(self.mic(Q.UNSURE_YES)["turn"]["reply"], "Say confirm, or cancel.")
        self.assertFalse(self.mic(Q.IGNORE)["ok"])
        self.assertEqual(self.hear("yes")["id"], t["id"])

    def test_a_yes_heard_as_another_word_is_asked_again_not_taken(self):
        t = self.start()
        out = self.mic("nozzle")                       # what host-pi's recogniser made of a bare "yes"
        self.assertEqual(out["turn"]["reply"], "Say confirm, or cancel.")
        self.assertEqual(self.r.core.state, "idle")
        self.assertEqual(self.hear("confirm")["id"], t["id"])

    def test_speaker_words_and_buttons_change_the_volume(self):
        media = FakeMedia()
        self.v.hub.doctor = type("D", (), {"media": media, "view": lambda _, me: {}})()
        self.on()
        self.assertEqual(self.hear("louder")["reply"], "Volume 90 percent.")
        self.assertEqual(self.v.switch(KIOSK, "volume", -1), {"ok": True, "percent": 80})
        self.assertFalse(self.v.switch(OP, "volume", 1)["ok"])


del Base       # so unittest doesn't collect the shared fixture twice

if __name__ == "__main__":
    unittest.main()

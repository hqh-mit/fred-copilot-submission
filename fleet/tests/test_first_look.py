"""The first look at a spoken question (fleet/hub/first_look.py): rough words search the records and do nothing else.
Same rig as test_voice_ask, with a fake recogniser."""
import unittest

from fleet.hub.first_look import FREE
from fleet.tests.test_voice_ask import Asking
from fleet.tests.test_voice_bridge import KIOSK

SID = "0123456789abcdef"


class FakeFree:
    def __init__(self):
        self.text, self.fed, self.dropped, self.down = "", [], [], False

    def feed(self, sid, pcm, check=0):
        if self.down:
            raise OSError("down")
        self.fed.append((sid, len(pcm), check))
        return ""

    def end(self, sid):
        return self.text

    def drop(self, sid):
        self.dropped.append(sid)


class FirstLook(Asking):
    def setUp(self):
        super().setUp()
        self.ear = FakeFree()
        self.v.handsfree.first_look.client = self.ear

    def peek(self, text, me=KIOSK, **kw):
        self.ear.text = text
        self.hub.voice = self.v
        return self.hub.voice_stream.piece(me, SID, None, b"\0\0" * 800, peek=True, **kw)

    def test_a_question_shows_rough_cards_when_the_sentence_ends(self):
        self.assertEqual(self.peek("why is the"), {"ok": True})            # still talking
        self.assertEqual(self.ear.fed, [(SID, 1600, FREE)])
        for said in ("why is the fiber thin", "question why is the fiber thin"):
            ask = self.peek(said, end=True)["ask"]
            self.assertEqual((ask["state"], [c["id"] for c in ask["records"]]), ("cards", ["L-002"]), said)
        self.ask("question")
        self.assertEqual(self.peek("fiber thin again", end=True)["ask"]["records"][0]["id"], "L-002")

    def test_it_only_ever_searches(self):
        for said in ("start hung pi", "stop all", "question stop", "what is for lunch", "task why is the fiber thin"):
            self.assertEqual(self.peek(said, end=True), {"ok": True}, said)
        self.peek("question can I start a fred by voice", end=True)
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "idle")
        self.assertEqual(self.hub.tier3.asked, [])
        self.assertIsNone(self.v.handsfree.asking.last)                    # "send it" takes whisper's words only

    def test_no_first_look_off_the_screen_for_a_task_or_without_the_recogniser(self):
        who = {"user": "someone", "role": "operator", "login": "x"}
        self.assertTrue(self.peek("why is the fiber thin", me=who, end=True)["off"])
        self.ask("task")
        self.assertTrue(self.peek("why is the fiber thin", end=True)["off"])
        self.ask("no")
        self.assertTrue(self.peek("why", cancel=True)["off"])
        self.assertEqual(self.ear.dropped, [SID] * 3)
        self.ear.down = True
        self.assertEqual(self.peek("why is the fiber thin", end=True), {"ok": True, "off": True})
        self.v.switch(KIOSK, "handsfree", False)
        self.assertTrue(self.peek("why is the fiber thin", end=True)["off"])


def load_tests(loader, tests, pattern):
    """Only this file's own tests: the ones it builds on run in their own files."""
    return unittest.TestSuite(FirstLook(n) for n in vars(FirstLook) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()

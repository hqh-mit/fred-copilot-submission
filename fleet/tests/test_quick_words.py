"""The fast way from a sentence to words (fleet/hub/quick_words.py), with a scripted recogniser: no Vosk, no mic."""
import io
import unittest
import wave

from fleet.doctor import volume
from fleet.hub import quick_words as Q


def clip(seconds=1.0):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))
    return b.getvalue()


class Fake:
    def __init__(self, first, second="[unk]"):
        self.answers, self.check = {False: first, True: second, Q.PAGE_LIST: "[unk]"}, {}   # 0 and 1, and the screen list

    def feed(self, sid, pcm, check=False):
        self.check[sid] = check
        return ""

    def end(self, sid):
        return self.answers[self.check[sid]]


class Down:
    def feed(self, sid, pcm, check=False):
        raise OSError("refused")


def hear(first, second="[unk]", **kw):
    return Q.QuickWords(Fake(first, second)).hear(clip(), **kw)


class QuickWords(unittest.TestCase):
    def test_question_and_task(self):
        self.assertEqual(hear("question"), "question")                 # said on its own: no wait for whisper
        self.assertEqual(hear("task"), "task")
        self.assertIsNone(hear("question is the fan on"))              # free speech: whisper writes it down
        self.assertEqual(hear("stop the task"), "stop the task")       # a Stop is not held back for whisper

    def test_a_question_without_the_word_goes_to_whisper(self):
        self.assertIsNone(hear("why is the [unk] [unk]"))
        self.assertIsNone(hear("did hung pie stop"))                   # asked about, so not a Stop here: whisper reads it
        self.assertIsNone(hear("how [unk] the [unk] get"))
        self.assertEqual(hear("how is isaac"), "how is isaac")         # all command words: the fast way, as before
        self.assertEqual(hear("stop [unk] [unk]")[:4], "stop")

    def test_a_command_is_used_as_heard(self):
        self.assertEqual(hear("start hung pie"), "start hung pie")
        self.assertEqual(hear("set the heater on hung pie to one hundred forty degrees")[:3], "set")
        self.assertEqual(hear("stop all"), "stop all")

    def test_yes_needs_both_word_lists(self):
        self.assertEqual(hear("yes", "yes"), "yes")
        self.assertEqual(hear("yes", "chess"), Q.UNSURE_YES)
        self.assertEqual(hear("yes [unk]", "yes"), Q.UNSURE_YES)

    def test_room_talk_does_nothing(self):
        self.assertEqual(hear("[unk]"), Q.IGNORE)
        self.assertEqual(hear("[unk] the fan is [unk]"), Q.IGNORE)
        self.assertEqual(hear("isaac the heater is five"), Q.IGNORE)       # "I think the heater is fine"

    def test_half_caught_is_asked_again_not_sent_to_whisper(self):
        self.assertEqual(hear("start [unk] pie"), Q.AGAIN)

    def test_free_speech_and_no_service_go_to_whisper(self):
        self.assertIsNone(hear("ask [unk] [unk] fan"))
        self.assertIsNone(hear("doctor on"))
        self.assertIsNone(hear("fan", doctor_open=True))
        self.assertIsNone(Q.QuickWords(Down()).hear(clip()))

    def test_a_short_stop_the_first_list_missed(self):
        self.assertEqual(hear("start", "stop"), "stop")
        self.assertEqual(hear("help all", "stop all"), "stop all")

    def test_in_a_doctor_session_stop_with_more_words_is_for_whisper(self):
        self.assertIsNone(hear("stop [unk]", doctor_open=True))
        self.assertEqual(hear("stop all", doctor_open=True), "stop all")

    def test_speaker_words(self):
        for said in ("louder", "turn it down", "volume up"):
            self.assertEqual(hear(said), said)


class Volume(unittest.TestCase):
    def test_steps_clamp_and_report(self):
        level = [0.95]

        def wpctl(*args):
            if args[0] == "set-volume":
                level[0] = float(args[2])
            return f"Volume: {level[0]:.2f}\n"

        self.assertEqual(volume.change(1, wpctl), {"ok": True, "percent": 100})
        self.assertEqual(volume.change(-1, wpctl)["percent"], 90)
        self.assertEqual(volume.change(0, wpctl)["percent"], 90)
        level[0] = 0.12
        self.assertEqual(volume.change(-1, wpctl)["percent"], 10)           # never silent

    def test_no_sound_system(self):
        def missing(*args):
            raise OSError("no wpctl")

        self.assertFalse(volume.change(1, missing)["ok"])


if __name__ == "__main__":
    unittest.main()

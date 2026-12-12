"""The hands-free listener (fleet/doctor/listen.py) with a scripted recogniser: no Vosk, no mic."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fleet.doctor import contract as D
from fleet.doctor import listen as L
from fleet.doctor import media


class ScriptRec:
    """Says a line is final each time a piece of 0x7f bytes arrives; lines come from a list."""
    def __init__(self, lines):
        self.lines, self.fed = list(lines), []

    def AcceptWaveform(self, pcm):
        self.fed.append(pcm)
        return pcm[:1] == b"\x7f"

    def Result(self):
        return json.dumps({"text": self.lines.pop(0) if self.lines else ""})


class ListenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.svc = media.Media(self.tmp.name, fake=True, ffmpeg="none")
        self.sent, self.got = [], threading.Event()

    def tearDown(self):
        self.svc.shutdown()
        self.tmp.cleanup()

    def send(self, body):
        self.sent.append(body)
        self.got.set()

    def say(self, gated=False):
        for s in list(self.svc.mic.sinks):
            s(b"\x01\x00" * 1600, gated)
            s(b"\x7f\x00" * 1600, False)

    def test_wanted(self):
        for t in ("doctor image this", "hey doctor note the wire is loose", "stop all machines", "Stop all the machines", "doctor", "doctor stop"):
            self.assertTrue(L.wanted(t), t)
        for t in ("image this", "the doctor said stop", "set the fan to fifty", "", "stopwatch", "stop", "stop all", "stop hung pi", "please stop all machines"):
            self.assertFalse(L.wanted(t), t)

    def test_only_wake_and_stop_lines_reach_the_hub(self):
        rec = ScriptRec(["set the heater to two hundred", "doctor image this", "stop", "stop all machines"])
        ls = L.Listener(self.svc, make_rec=lambda: rec, send=self.send)
        self.assertIsNone(ls.start())
        self.assertTrue(ls.on)
        for _ in range(4):
            self.say()
        end = time.time() + 5
        while len(self.sent) < 2 and time.time() < end:
            time.sleep(0.02)
        self.assertEqual([b["text"] for b in self.sent], ["doctor image this", "stop all machines"])
        self.assertTrue(all(b["note_file"] is None for b in self.sent))
        ls.stop()
        self.assertFalse(self.svc.mic.sinks)

    def test_speaker_sound_is_never_fed_in(self):
        rec = ScriptRec(["doctor image this"])
        ls = L.Listener(self.svc, make_rec=lambda: rec, send=self.send)
        ls.start()
        self.say(gated=True)
        self.assertTrue(self.got.wait(5))
        self.assertEqual(rec.fed[0], b"\x00" * 3200)          # the gated piece went in as silence
        ls.stop()

    def test_a_note_keeps_its_sound(self):
        rec = ScriptRec(["doctor note the white wire was loose"])
        ls = L.Listener(self.svc, make_rec=lambda: rec, send=self.send)
        ls.start()
        self.say()
        self.assertTrue(self.got.wait(5))
        name = self.sent[0]["note_file"]
        self.assertRegex(name, r"^[0-9a-f]{12}\.wav$")
        self.assertTrue((self.svc.dir / name).read_bytes().startswith(b"RIFF"))
        ls.stop()

    def test_why_not_names_what_is_missing(self):
        with mock.patch.object(L.importlib.util, "find_spec", return_value=None):
            self.assertIn("Vosk", L.why_not())
        with mock.patch.object(L.importlib.util, "find_spec", return_value=object()), \
                mock.patch.object(L, "MODEL_DIR", Path("/nonexistent/model")):
            self.assertIn("model", L.why_not())

    def test_no_model_says_why(self):
        def boom():
            raise RuntimeError("No speech model at /x.")
        ls = L.Listener(self.svc, make_rec=boom, send=self.send)
        self.assertEqual(ls.start(), "No speech model at /x.")
        self.assertFalse(ls.on)
        self.assertEqual(self.svc.listen(True)["ok"], False)   # and through the service: the camera is off


if __name__ == "__main__":
    unittest.main()

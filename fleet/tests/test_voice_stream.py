"""Tests for faster spoken replies (docs/design-memos/voice-mode/FAST-REPLIES.md): the phrase splitter and the common
replies (fleet/voice/phrases.py), the TTS server's phrase cache, pre-render and stream (fleet/voice/tts_server.py),
the speech client's stream (fleet/voice/speech.py) and the hub passing the stream on (fleet/hub/voice.py, hub.py).
No Piper, no Pi: the TTS server gets a fake voice, the hub a fake stream. Waits are for the thing itself (a polled
condition with a 5 s limit), never a fixed time."""
import http.client
import io
import json
import logging
import re
import struct
import tempfile
import threading
import time
import unittest
import wave
from unittest import mock
from http.server import ThreadingHTTPServer
from pathlib import Path

from fleet.hub import hub as hub_mod
from fleet.hub.voice import VoiceBridge
from fleet.tests.test_voice_bridge import VRig, parse
from fleet.tests.test_voice_speech import FakeService, FakeVoice, answer, closed_url
from fleet.voice import contract as V
from fleet.voice import phrases, speech, tts_server
from fleet.voice.speech import SpeechError

REPO = Path(__file__).resolve().parents[2]
STOP2 = "Stopped hung-pi and isaac-pi; not confirmed: baran-pi. Use the 12 volt switch on those."
STOP2_PARTS = ["Stopped hung-pi and isaac-pi;", "not confirmed: baran-pi.", "Use the 12 volt switch on those."]
GAP_FRAMES = round(tts_server.GAP_S * 22050)


def setUpModule():
    for name in ("fred-hub.speech", "fred-tts", "fred-hub"):     # failures are logged on purpose: keep output clean
        handler = logging.NullHandler()
        logging.getLogger(name).addHandler(handler)
        unittest.addModuleCleanup(logging.getLogger(name).removeHandler, handler)


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > end:
            return False
        time.sleep(0.002)
    return True


class Steps:
    """A gate for FakeVoice that lets one synthesis through per go()."""

    def __init__(self):
        self.sem = threading.Semaphore(0)

    def wait(self, timeout):
        return self.sem.acquire(timeout=timeout)

    def go(self, n=1):
        for _ in range(n):
            self.sem.release()


def frames(wav):
    with wave.open(io.BytesIO(wav), "rb") as w:
        return w.getnframes()


def read_piece(resp):
    """The next WAV of a stream, None at the end mark, or b"" when the stream stopped without one."""
    head = resp.read(4)
    if len(head) < 4:
        return b""
    n = struct.unpack(">I", head)[0]
    return None if n == 0 else resp.read(n)


def line(logs, needle):
    """The log line holding `needle` (a server may log a request just after its client has read the answer)."""
    found = [x for x in logs.output if needle in x]
    return found[-1] if found else ""


def read_all(resp):
    out = []
    while (p := read_piece(resp)):
        out.append(p)
    return out, p is None


# ---------------------------------------------------------------------------------------------- phrases
class Split(unittest.TestCase):
    def test_cuts_at_sentence_ends_and_pauses(self):
        self.assertEqual(phrases.split(STOP2), STOP2_PARTS)
        self.assertEqual(phrases.split("4 of 4 FrEDs online: hung-pi idle at 20 degrees; isaac-pi idle at 19 "
                                       "degrees."),
                         ["4 of 4 FrEDs online:", "hung-pi idle at 20 degrees;", "isaac-pi idle at 19 degrees."])
        self.assertEqual(phrases.split("Is it hot? Yes it is! Fine then."), ["Is it hot?", "Yes it is! Fine then."])

    def test_never_inside_a_number(self):
        self.assertEqual(phrases.split("Diameter on hung-pi is 0.41 mm, target 0.40 millimetres."),
                         ["Diameter on hung-pi is 0.41 mm,", "target 0.40 millimetres."])
        self.assertEqual(phrases.split("Fan on hung-pi set to 55 percent."), ["Fan on hung-pi set to 55 percent."])
        self.assertEqual(phrases.split("It ran 1,000 metres of fibre today."), ["It ran 1,000 metres of fibre today."])
        self.assertEqual(phrases.split("Extruder on yoon-pi is at 2.5 RPM."), ["Extruder on yoon-pi is at 2.5 RPM."])

    def test_never_inside_brackets(self):
        self.assertEqual(phrases.split("hung-pi is at 25 degrees (fred-core, 2 seconds ago)."),
                         ["hung-pi is at 25 degrees (fred-core, 2 seconds ago)."])

    def test_short_pieces_join_a_neighbour(self):
        self.assertEqual(phrases.split("Cancelled: nothing was sent."), ["Cancelled: nothing was sent."])
        self.assertEqual(phrases.split("Checks on hung-pi: all fine."), ["Checks on hung-pi: all fine."])
        self.assertEqual(phrases.split("Done."), ["Done."])
        self.assertEqual(phrases.split("Yes, no, maybe, so."), ["Yes, no, maybe, so."])
        for text in (STOP2, "Name a setting and a FrED, ask for status, or say stop.", "a, b. c; d: e f g, h"):
            for part in phrases.split(text)[:-1]:
                self.assertGreaterEqual(len(part.split()), phrases.MIN_WORDS, part)

    def test_joined_again_gives_the_text(self):
        for text in (STOP2, "  Fan  on\nhung-pi, set. ", "x", "a; b; c; d; e; f; g; h; i; j", "(a, b, c) d, e f g."):
            self.assertEqual(" ".join(phrases.split(text)), " ".join(text.split()))
        self.assertEqual(phrases.split(""), [])
        self.assertEqual(phrases.split("   "), [])
        self.assertEqual(phrases.split(None), [])


class Common(unittest.TestCase):
    def test_fixed_replies_are_still_worded_so_in_the_hub(self):
        src = (REPO / "fleet/hub/voice.py").read_text() + (REPO / "fleet/hub/voice_words.py").read_text()
        for text in phrases.FIXED:
            self.assertIn(f'"{text}"', src)
        for template, _ in phrases.FIXED_NUMBERS:
            self.assertIn(f'f"{template}"', src)
        for template in phrases.PER_MACHINE:
            pattern = re.escape(template).replace(r"\{pi\}", r"\{pi\}").replace(r"\{arm\}", r"\{C\.ARM_WINDOW_S:g\}")
            self.assertRegex(src, pattern, template)

    def test_common_replies(self):
        replies = phrases.common_replies()
        self.assertEqual(replies[0], "Stopped all 4 FrEDs.")                 # STOP ALL first
        self.assertEqual(len(replies), len(set(replies)))
        for pi in V.MACHINES:
            self.assertIn(f"{pi} stopped.", replies)
            self.assertIn(f"Checks on {pi}: all fine.", replies)
        self.assertIn("Name a setting and a FrED, ask for status, or say stop.", replies)     # help
        for r in replies:
            self.assertLessEqual(len(r), V.MAX_SPEAK_CHARS)
            self.assertNotRegex(r, "[°%→·]")                                     # already speakable

    def test_common_phrases(self):
        ph = phrases.common_phrases()
        self.assertEqual(len(ph), len(set(ph)))
        self.assertLessEqual(len(ph), tts_server.MAX_KEPT)
        self.assertIn("Use the 12 volt switch on those.", ph)
        self.assertEqual(ph[0], "Stopped all 4 FrEDs.")
        self.assertEqual({p for r in phrases.common_replies() for p in phrases.split(r)}, set(ph))


# ---------------------------------------------------------------------------------------------- the TTS server
class Server(unittest.TestCase):
    def start(self, voice=None, cache_size=tts_server.CACHE_SIZE):
        voice = voice or FakeVoice()
        srv = tts_server.make_server(voice, port=0, name="fake-voice", cache_size=cache_size)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.speaker.stop_prerender.set)
        return srv, voice

    def setUp(self):
        self.srv, self.voice = self.start()

    def post(self, path, text, srv=None):
        """An open http.client response (read it piece by piece)."""
        conn = http.client.HTTPConnection("127.0.0.1", (srv or self.srv).server_address[1], timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", path, json.dumps({"text": text}), {"Content-Type": "application/json"})
        return conn, conn.getresponse()

    def stream(self, text, srv=None):
        conn, resp = self.post("/speak-stream", text, srv)
        self.assertEqual((resp.status, resp.getheader("Content-Type")), (200, tts_server.STREAM_TYPE))
        self.assertIsNone(resp.getheader("Content-Length"))
        return read_all(resp)


class Stream(Server):
    def test_phrases_in_order_with_a_gap_between_and_an_end_mark(self):
        pieces, ended = self.stream(STOP2)
        self.assertTrue(ended)
        self.assertEqual(self.voice.calls, STOP2_PARTS)
        self.assertEqual([speech.wav_info(p)[:3] for p in pieces], [(22050, 1, 16)] * 3)
        self.assertEqual([frames(p) for p in pieces], [2205 + GAP_FRAMES, 2205 + GAP_FRAMES, 2205])

    def test_the_first_phrase_comes_while_the_rest_is_made(self):
        steps = self.voice.gate = Steps()
        self.addCleanup(steps.go, 50)
        steps.go(1)
        _, resp = self.post("/speak-stream", STOP2)
        first = read_piece(resp)
        self.assertTrue(first)
        self.assertTrue(wait_for(lambda: len(self.voice.calls) == 2))    # the second phrase is being made now
        self.assertEqual(self.voice.calls, STOP2_PARTS[:2])
        steps.go(2)
        rest, ended = read_all(resp)
        self.assertEqual((len(rest), ended), (2, True))

    def test_stops_making_phrases_when_the_hub_hangs_up(self):
        steps = self.voice.gate = Steps()
        self.addCleanup(steps.go, 50)
        steps.go(1)
        text = "One two three, four five six, seven eight nine, ten eleven twelve."
        with self.assertLogs("fred-tts", level="INFO") as logs:
            conn, resp = self.post("/speak-stream", text)
            self.assertTrue(read_piece(resp))
            self.assertTrue(wait_for(lambda: len(self.voice.calls) == 2))
            resp.close()
            conn.close()                                # the page cancelled: the hub hangs up
            steps.go(50)                                # had it carried on, it would make all four
            self.assertTrue(wait_for(lambda: any("client left" in line for line in logs.output)))
        self.assertEqual(len(self.voice.calls), 2)
        self.assertIn("4 phrases", line(logs, "client left"))
        self.assertFalse([x for x in logs.output if "seven" in x])     # never the text

    def test_each_phrase_is_kept(self):
        self.stream(STOP2)
        self.stream("Stopped hung-pi and yoon-pi; not confirmed: baran-pi. Use the 12 volt switch on those.")
        self.assertEqual(self.voice.calls, STOP2_PARTS + ["Stopped hung-pi and yoon-pi;"])
        with self.assertLogs("fred-tts", level="INFO") as logs:
            self.stream(STOP2)
            self.assertTrue(wait_for(lambda: line(logs, f"{len(STOP2)} chars")))
        self.assertIn("3 phrases (3 cached)", line(logs, f"{len(STOP2)} chars"))
        self.assertEqual(len(self.voice.calls), 4)

    def test_a_failure_before_any_sound_is_500_and_later_it_cuts_off(self):
        self.voice.fail = True
        with self.assertLogs("fred-tts", level="WARNING"):
            _, resp = self.post("/speak-stream", STOP2)
            self.assertEqual((resp.status, json.loads(resp.read())), (500, {"ok": False, "error": "Speech failed."}))
        self.voice.fail = False
        self.stream("Stopped hung-pi and isaac-pi;")    # now kept: the next one fails on its second phrase
        self.voice.fail = True
        with self.assertLogs("fred-tts", level="INFO") as logs:
            _, resp = self.post("/speak-stream", STOP2)
            self.assertEqual(resp.status, 200)
            pieces, ended = read_all(resp)
            self.assertTrue(wait_for(lambda: line(logs, "cut off")))
        self.assertEqual((len(pieces), ended), (1, False))   # no end mark: the reader knows it was cut
        self.assertIn("cut off (RuntimeError)", line(logs, "cut off"))
        self.voice.fail = False
        self.assertTrue(self.stream(STOP2)[1])            # and the server carries on

    def test_bad_requests_get_400(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        self.addCleanup(conn.close)
        for body, ctype in ((b'{"text": " "}', "application/json"), (b'{"text": "hi"}', "text/plain"),
                            (json.dumps({"text": "x" * (V.MAX_SPEAK_CHARS + 1)}).encode(), "application/json")):
            with self.subTest(body=body[:20]):
                conn.request("POST", "/speak-stream", body, {"Content-Type": ctype})
                resp = conn.getresponse()
                self.assertEqual((resp.status, json.loads(resp.read())["ok"]), (400, False))
                conn.close()
        self.assertEqual(self.voice.calls, [])

    def test_the_whole_wav_endpoint_is_unchanged(self):
        _, resp = self.post("/speak", STOP2)
        self.assertEqual((resp.status, resp.getheader("Content-Type")), (200, "audio/wav"))
        self.assertEqual(frames(resp.read()), 2205)
        self.assertEqual(self.voice.calls, [STOP2])     # one synthesis of the whole text, as before


class Cache(Server):
    def test_prerendered_phrases_answer_at_once_and_stay(self):
        srv, voice = self.start(cache_size=1)
        replies = ["Stopped all 4 FrEDs.", STOP2]
        srv.speaker.start_prerender(p for r in replies for p in phrases.split(r))
        self.assertTrue(srv.speaker.prerendered.wait(5))
        self.assertEqual(len(voice.calls), 4)
        for text in ("a", "b", "c"):                    # the recent cache holds 1; kept phrases never leave
            self.stream(text, srv)
        with self.assertLogs("fred-tts", level="INFO") as logs:
            self.assertTrue(self.stream(STOP2, srv)[1])
            _, resp = self.post("/speak", "Stopped all 4 FrEDs.", srv)
            self.assertEqual(resp.status, 200)
            resp.read()
            self.assertTrue(wait_for(lambda: line(logs, f"{len(STOP2)} chars") and line(logs, "POST /speak 20")))
        self.assertIn("(3 cached)", line(logs, f"{len(STOP2)} chars"))
        self.assertIn("(cached)", line(logs, "POST /speak 20 chars"))
        self.assertEqual(len(voice.calls), 7)

    def test_a_live_request_goes_before_the_prerender(self):
        voice = FakeVoice()
        steps = voice.gate = Steps()
        self.addCleanup(steps.go, 50)
        sp = tts_server.Speaker(voice)
        sp.start_prerender(["p1", "p2", "p3"])
        self.assertTrue(wait_for(lambda: voice.calls == ["p1"]))
        got = {}
        live = threading.Thread(target=lambda: got.update(r=sp.wav("live")))
        live.start()
        self.assertTrue(wait_for(lambda: sp._live == 1))
        steps.go(50)
        live.join(5)
        self.assertTrue(sp.prerendered.wait(5))
        self.assertEqual(voice.calls, ["p1", "live", "p2", "p3"])
        self.assertIs(got["r"][1], False)
        self.assertEqual(voice.most_active, 1)

    def test_prerender_skips_a_phrase_that_fails_and_reuses_what_is_kept(self):
        voice = FakeVoice()
        sp = tts_server.Speaker(voice)
        sp.wav("recent")
        real = voice.synthesize_wav

        def picky(text, w):
            if text == "bad":
                raise RuntimeError("no")
            real(text, w)
        voice.synthesize_wav = picky
        with self.assertLogs("fred-tts", level="INFO") as logs:
            self.assertEqual(sp.prerender(["recent", "bad", "  good  ", "good"]), 1)
        self.assertEqual(voice.calls, ["recent", "good"])
        self.assertIn("(RuntimeError)", logs.output[0])
        self.assertIn("pre-rendered 2 phrases (1 made", logs.output[-1])
        self.assertIs(sp.wav("recent")[1], True)

    def test_one_cache_per_voice(self):
        a, voice_a = self.start()
        b, voice_b = self.start()
        self.stream(STOP2, a)
        self.stream(STOP2, b)
        self.assertEqual((voice_a.calls, voice_b.calls), (STOP2_PARTS, STOP2_PARTS))


# ---------------------------------------------------------------------------------------------- the speech client
class Client(Server):
    def url(self, srv=None):
        return f"http://127.0.0.1:{(srv or self.srv).server_address[1]}/speak-stream"

    def test_stream_through_the_client(self):
        self.assertEqual(speech.STREAM_TYPE, tts_server.STREAM_TYPE)
        self.assertEqual(speech.TTS_STREAM_URL, "http://127.0.0.1:8092/speak-stream")
        pieces = list(speech.speak_stream(f"  {STOP2}\n", url=self.url()))
        self.assertEqual(len(pieces), 3)
        self.assertEqual([speech.wav_info(p)[0] for p in pieces], [22050] * 3)
        self.assertEqual(self.voice.calls, STOP2_PARTS)

    def test_the_first_phrase_is_there_before_it_returns_and_close_hangs_up(self):
        steps = self.voice.gate = Steps()
        self.addCleanup(steps.go, 50)
        steps.go(1)
        with self.assertLogs("fred-tts", level="INFO") as logs:
            it = speech.speak_stream("One two three, four five six, seven eight nine.", url=self.url())
            self.assertLessEqual(len(self.voice.calls), 2)  # the first phrase came; the second may be under way
            self.assertTrue(next(it))
            it.close()
            steps.go(50)
            self.assertTrue(wait_for(lambda: any("client left" in line for line in logs.output)))
        self.assertLessEqual(len(self.voice.calls), 2)

    def test_errors_become_plain_words(self):
        with self.assertRaises(SpeechError) as e:
            speech.speak_stream("Done.", url=closed_url("/speak-stream"))
        self.assertEqual(str(e.exception), "Text-to-speech is not running on host-pi.")
        for text in ("", "   "):
            with self.assertRaises(SpeechError):
                speech.speak_stream(text, url=self.url())
        self.voice.fail = True
        with self.assertLogs("fred-tts", level="WARNING"), self.assertLogs("fred-hub.speech", level="WARNING"):
            with self.assertRaises(SpeechError) as e:
                speech.speak_stream("Done.", url=self.url())
        self.assertEqual(str(e.exception), "Text-to-speech failed.")

    def test_a_broken_or_odd_stream(self):
        fake = FakeService()
        self.addCleanup(fake.close)
        wav = tts_server.synthesize(FakeVoice(), "x")
        cases = {
            "wrong type": answer(b"RIFF", ctype="audio/wav"),
            "cut short": answer(tts_server.piece(wav) + struct.pack(">I", 999) + b"abc", ctype=speech.STREAM_TYPE),
            "not a wav": answer(tts_server.piece(b"hello there") + tts_server.END, ctype=speech.STREAM_TYPE),
            "too big": answer(struct.pack(">I", speech.MAX_PIECE_BYTES + 1), ctype=speech.STREAM_TYPE),
            "empty": answer(tts_server.END, ctype=speech.STREAM_TYPE),
        }
        for name, fn in cases.items():
            fake.routes[("POST", "/s")] = fn
            with self.subTest(name), self.assertLogs("fred-hub.speech", level="WARNING"):
                with self.assertRaises(SpeechError):
                    list(speech.speak_stream("Done.", url=fake.url + "/s"))
        fake.routes[("POST", "/s")] = answer(tts_server.piece(wav) + tts_server.END, ctype=speech.STREAM_TYPE)
        self.assertEqual(list(speech.speak_stream("Done.", url=fake.url + "/s")), [wav])


# ---------------------------------------------------------------------------------------------- the hub
class HubStream(unittest.TestCase):
    def setUp(self):
        self.r = VRig()
        self.addCleanup(self.r.hub.db.close)
        self.r.run(1)
        self.wav = tts_server.synthesize(FakeVoice(), "x")
        self.second, self.closed, self.asked = threading.Event(), threading.Event(), []
        self.v = VoiceBridge(self.r.hub, stt=lambda w: "help", tts=lambda text: self.wav, parse=parse,
                             health=lambda: {"stt": True, "tts": True, "model": False}, executor=lambda fn: fn(),
                             sleep=self.r.sleep, tts_stream=self.fake_stream)
        self.r.hub.voice = self.v
        self.v.speech = speech

    def fake_stream(self, text):
        """Two pieces; the second only once self.second is set. Records being closed (the hub hung up)."""
        self.asked.append(text)
        if text.startswith("Nothing"):
            raise SpeechError("Text-to-speech is not running on host-pi.")

        def gen():
            try:
                yield self.wav
                if not self.second.wait(5):
                    raise SpeechError("Text-to-speech took too long.")
                yield self.wav[:44] + self.wav[44:]
            finally:
                self.closed.set()
        return gen()

    def serve(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [f.unlink() for f in tmp.iterdir()] and tmp.rmdir())
        (tmp / "roles.toml").write_text('default_role = "operator"\n')
        srv = ThreadingHTTPServer(("127.0.0.1", 0), hub_mod.make_handler(self.r.hub, str(tmp / "roles.toml"), tmp,
                                                                         kiosk=False))
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.port = srv.server_address[1]

    def post(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json", "X-Fred": "1"})
        return conn, conn.getresponse()

    def turn(self, text="help"):
        _, resp = self.post("/api/voice/say", {"text": text, "via": "voice"})
        return json.loads(resp.read())["turn"]

    def test_bridge_holds_the_speech_lock_until_closed(self):
        me = {"user": "Isaac", "login": "i@x", "role": "operator"}
        t = self.v.say(me, "help", "voice")["turn"]
        held = self.v.speak_stream(me, t["id"])
        self.assertEqual(next(held), self.wav)
        self.assertTrue(speech.LOCK.locked())
        self.assertEqual(self.v.busy, 1)
        held.close()
        held.close()                                    # twice is fine
        self.assertTrue(self.closed.is_set())
        self.assertFalse(speech.LOCK.locked())
        self.assertEqual(self.v.busy, 0)
        self.assertEqual(self.asked, ["Name a setting and a FrED, ask for status, or say stop."])
        self.second.set()
        self.assertEqual(list(self.v.speak_stream(me, t["id"])), [self.wav, self.wav])   # to the end: released
        self.assertFalse(speech.LOCK.locked())

    def test_bridge_errors(self):
        me = {"user": "Isaac", "login": "i@x", "role": "operator"}
        self.assertEqual(self.v.speak_stream(me, "nope"), {"ok": False, "error": "That card is gone."})
        t = self.v.say(me, "again", "voice")["turn"]                        # "Nothing to say again."
        self.assertEqual(self.v.speak_stream(me, t["id"]),
                         {"ok": False, "error": "Text-to-speech is not running on host-pi."})
        self.assertFalse(speech.LOCK.locked())
        with speech.LOCK, mock.patch("fleet.hub.voice.SPEECH_WAIT_S", 0.01):
            self.assertEqual(self.v.speak_stream(me, t["id"]), {"ok": False, "error": "Speech is busy: try again."})

    def test_the_hub_passes_each_piece_on_at_once(self):
        self.serve()
        t = self.turn()
        _, resp = self.post("/api/voice/speak", {"id": t["id"], "stream": True})
        self.assertEqual((resp.status, resp.getheader("Content-Type")), (200, hub_mod.SPEECH_STREAM_TYPE))
        self.assertEqual(hub_mod.SPEECH_STREAM_TYPE, speech.STREAM_TYPE)
        self.assertIsNone(resp.getheader("Content-Length"))
        self.assertEqual(read_piece(resp), self.wav)    # here before the second piece is even made
        self.assertTrue(speech.LOCK.locked())
        self.second.set()
        self.assertEqual(read_all(resp), ([self.wav], True))
        self.assertTrue(wait_for(lambda: not speech.LOCK.locked()))
        self.assertEqual(self.v.busy, 0)

    def test_a_page_that_hangs_up_frees_the_speech_lock(self):
        self.serve()
        t = self.turn()
        conn, resp = self.post("/api/voice/speak", {"id": t["id"], "stream": True})
        self.assertEqual(read_piece(resp), self.wav)
        resp.close()
        conn.close()
        self.second.set()                               # the hub's next write finds the page gone
        self.assertTrue(self.closed.wait(5))
        self.assertTrue(wait_for(lambda: not speech.LOCK.locked()))

    def test_a_stream_cut_off_has_no_end_mark(self):
        self.serve()
        t = self.turn()
        with mock.patch.object(self.second, "wait", return_value=False):
            _, resp = self.post("/api/voice/speak", {"id": t["id"], "stream": True})
            self.assertEqual(read_all(resp), ([self.wav], False))
        self.assertTrue(wait_for(lambda: not speech.LOCK.locked()))

    def test_errors_and_the_old_route(self):
        self.serve()
        t = self.turn()
        _, resp = self.post("/api/voice/speak", {"id": t["id"]})            # no "stream": one WAV, as before
        self.assertEqual((resp.status, resp.getheader("Content-Type"), resp.read()), (200, "audio/wav", self.wav))
        _, resp = self.post("/api/voice/speak", {"id": "gone", "stream": True})
        self.assertEqual(json.loads(resp.read()), {"ok": False, "error": "That card is gone."})
        t = self.turn("again")
        _, resp = self.post("/api/voice/speak", {"id": t["id"], "stream": True})
        self.assertEqual((resp.getheader("Content-Type"), json.loads(resp.read())["ok"]), ("application/json", False))


if __name__ == "__main__":
    unittest.main()

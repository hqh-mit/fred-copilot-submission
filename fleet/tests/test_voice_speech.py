"""Tests for voice mode's speech client (fleet/voice/speech.py) and the Piper wrapper (fleet/voice/tts_server.py).
No whisper, Piper, model or Pi needed: fake services run on 127.0.0.1 on spare ports, and the TTS server gets a fake
voice. Nothing waits a fixed time; the one timeout test waits 0.2 s for the client's own timeout."""
import contextlib
import email.parser
import email.policy
import inspect
import io
import json
import logging
import socket
import struct
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from fleet.voice import contract as V
from fleet.voice import phrases, speech, tts_server
from fleet.voice.speech import SpeechError

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def setUpModule():
    # The failure tests make speech.py and the TTS server log warnings on purpose; keep them off the test output.
    # (assertLogs still sees them: it puts its own handler on the logger for the test.)
    for name in ("fred-hub.speech", "fred-tts"):
        handler = logging.NullHandler()
        logging.getLogger(name).addHandler(handler)
        unittest.addModuleCleanup(logging.getLogger(name).removeHandler, handler)


def make_wav(seconds=2.0, rate=16000, channels=1, width=2):
    """A PCM WAV whose sample bytes run through every value, so CR and LF bytes appear in uploads."""
    n = round(seconds * rate) * channels * width
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes((bytes(range(256)) * (n // 256 + 1))[:n])
    return buf.getvalue()


def float_wav():
    """A 32-bit float WAV (format 3): a real WAV file, but not PCM."""
    data = b"\0" * 6400
    fmt = struct.pack("<HHIIHH", 3, 1, 16000, 64000, 4, 32)
    return (b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(data)) + b"WAVE"
            + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data)


def closed_url(path="/"):
    """A URL where nothing listens, so the connection is refused."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}{path}"


def answer(obj, status=200, ctype="application/json"):
    """A FakeService route that answers with this JSON object (or these bytes)."""
    body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    return lambda headers, data: (status, ctype, body)


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):    # a client that gave up (timeout test): not news
        pass


class FakeService:
    """Stands in for whisper-server, the TTS server and copilot-adapter at once.
    routes[(method, path)] = fn(headers, body) -> (status, content type, body). Every request is recorded."""

    def __init__(self):
        self.routes, self.requests = {}, []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def handle_one(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size) if size else b""
                path = urlsplit(self.path).path
                fake.requests.append({"method": self.command, "path": path, "headers": self.headers, "body": body})
                fn = fake.routes.get((self.command, path))
                status, ctype, data = fn(self.headers, body) if fn else (404, "text/plain", b"not found")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = handle_one

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class WithFake(unittest.TestCase):
    """One fake service for the class; routes and recorded requests are cleared before each test."""

    @classmethod
    def setUpClass(cls):
        cls.fake = FakeService()

    @classmethod
    def tearDownClass(cls):
        cls.fake.close()

    def setUp(self):
        self.fake.routes.clear()
        self.fake.requests.clear()

    def route(self, method, path, fn):
        self.fake.routes[(method, path)] = fn

    def form(self, request):
        """The fields of a multipart/form-data request, read by Python's own MIME parser:
        {name: (file name, content type, bytes)}."""
        head = b"Content-Type: " + request["headers"]["Content-Type"].encode() + b"\r\n\r\n"
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + request["body"])
        self.assertTrue(msg.is_multipart())
        return {p.get_param("name", header="content-disposition"):
                (p.get_filename(), p.get_content_type(), p.get_payload(decode=True)) for p in msg.iter_parts()}


# ---------------------------------------------------------------------------------------------- WAV files
class WavInfo(unittest.TestCase):
    def test_reads_a_pcm_wav(self):
        self.assertEqual(speech.wav_info(make_wav(2.0)), (16000, 1, 16, 2.0))
        self.assertEqual(speech.wav_info(make_wav(0.5, rate=44100, channels=2, width=1)), (44100, 2, 8, 0.5))
        self.assertEqual(speech.wav_info(bytearray(make_wav(1.0))), (16000, 1, 16, 1.0))

    def test_rejects_what_isnt_a_pcm_wav(self):
        good = make_wav(1.0)
        for bad in (b"", b"hello", b"RIFF\0\0\0\0WAVE", good[:30], b"RIFX" + good[4:], float_wav(), "text", None):
            with self.subTest(bad=bad[:16] if isinstance(bad, bytes) else bad):
                with self.assertRaises(SpeechError) as e:
                    speech.wav_info(bad)
                self.assertEqual(str(e.exception), "The recording isn't a WAV file.")

    def test_counts_only_the_sound_really_there(self):
        clipped = make_wav(2.0)[:44 + 3200]             # the header still says 2 s
        self.assertEqual(speech.wav_info(clipped), (16000, 1, 16, 0.1))


# ---------------------------------------------------------------------------------------------- speech to text
class Transcribe(WithFake):
    def setUp(self):
        super().setUp()
        self.route("POST", "/inference", answer({"text": " Fan on isaac-pi to 40 percent.\n"}))
        self.url = self.fake.url + "/inference"

    def test_sends_the_clip_its_window_the_prompt_and_the_format(self):
        wav = make_wav(2.0)
        self.assertEqual(speech.transcribe(wav, url=self.url), "Fan on isaac-pi to 40 percent.")
        [req] = self.fake.requests
        self.assertTrue(req["headers"]["Content-Type"].startswith("multipart/form-data; boundary="))
        f = self.form(req)
        self.assertEqual(set(f), {"file", "response_format", "audio_ctx", "temperature", "prompt"})
        name, ctype, data = f["file"]
        self.assertTrue(name.endswith(".wav"))
        self.assertEqual(ctype, "audio/wav")
        self.assertEqual(data, wav)                     # byte for byte, CR and LF bytes included
        self.assertEqual(f["response_format"][2], b"json")
        self.assertEqual(f["audio_ctx"][2], b"320")     # 2 s x 50 + 128 = 228, raised to the 320 minimum
        self.assertEqual(float(f["temperature"][2]), 0.0)
        self.assertEqual(f["prompt"][2].decode(), V.STT_PROMPT)

    def test_the_window_follows_each_clip(self):
        # whisper-server keeps the last audio_ctx, so every request must carry its own
        for seconds, ctx in ((6.0, 428), (0.5, V.STT_CTX_MIN), (3.3, 320), (5.0, 378), (V.MAX_AUDIO_S, 878),
                             (2.0, 320)):
            speech.transcribe(make_wav(seconds), url=self.url)
            self.assertEqual(self.form(self.fake.requests[-1])["audio_ctx"][2], str(ctx).encode(), seconds)
        self.assertEqual(len(self.fake.requests), 6)
        self.assertEqual(speech.audio_ctx_for(40.0), V.STT_CTX_MAX)
        self.assertEqual(speech.audio_ctx_for(0.0), V.STT_CTX_MIN)

    def test_prompt_can_be_changed(self):
        speech.transcribe(make_wav(1.0), url=self.url, prompt="FrED, yoon-pi")
        self.assertEqual(self.form(self.fake.requests[0])["prompt"][2], b"FrED, yoon-pi")

    def test_one_tidy_line_without_sound_tags(self):
        for heard, text in ((" [BLANK_AUDIO]\n", ""), (" (wind blowing) stop all \n", "stop all"),
                            (" Slow down\n the winding.\n", "Slow down the winding."), ("[ Silence ] *sigh*", "")):
            self.route("POST", "/inference", answer({"text": heard}))
            self.assertEqual(speech.transcribe(make_wav(1.0), url=self.url), text)

    def test_wrong_recordings_are_refused_before_whisper(self):
        cases = {
            "stereo": (make_wav(1.0, channels=2), "The recording must be 16 kHz mono 16-bit WAV."),
            "44.1 kHz": (make_wav(1.0, rate=44100), "The recording must be 16 kHz mono 16-bit WAV."),
            "8-bit": (make_wav(1.0, width=1), "The recording must be 16 kHz mono 16-bit WAV."),
            "too long": (make_wav(V.MAX_AUDIO_S + 0.5), "The recording is longer than 15 s."),
            "empty": (make_wav(0.0), "The recording is empty."),
            "not a WAV": (b"\x1aE\xdf\xa3webm", "The recording isn't a WAV file."),
        }
        for what, (wav, words) in cases.items():
            with self.subTest(what):
                with self.assertRaises(SpeechError) as e:
                    speech.transcribe(wav, url=self.url)
                self.assertEqual(str(e.exception), words)
        self.assertEqual(self.fake.requests, [])

    def test_whisper_errors_become_plain_words(self):
        for route in (answer({"error": "failed to read audio data"}),               # older whisper-server
                      answer({"error": "failed to read audio data"}, status=400),   # newer
                      answer(b"<html>oops</html>", status=500, ctype="text/html"),
                      answer(b"not json", ctype="text/plain"),
                      answer({"result": "no text field"})):
            self.route("POST", "/inference", route)
            with self.assertRaises(SpeechError) as e:
                speech.transcribe(make_wav(1.0), url=self.url)
            self.assertEqual(str(e.exception), "Speech-to-text failed.")

    def test_not_running(self):
        with self.assertRaises(SpeechError) as e:
            speech.transcribe(make_wav(1.0), url=closed_url("/inference"))
        self.assertEqual(str(e.exception), "Speech-to-text is not running on host-pi.")

    def test_too_slow(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def stuck(headers, body):
            release.wait(5)
            return 200, "application/json", b'{"text": "late"}'
        self.route("POST", "/inference", stuck)
        with self.assertRaises(SpeechError) as e:
            speech.transcribe(make_wav(1.0), url=self.url, timeout=0.2)
        self.assertEqual(str(e.exception), "Speech-to-text took too long.")

    def test_the_caller_holds_the_lock(self):
        self.assertTrue(callable(speech.LOCK.acquire) and callable(speech.LOCK.release))
        out = []
        with speech.LOCK:                               # transcribe() must not try to take it again
            t = threading.Thread(target=lambda: out.append(speech.transcribe(make_wav(1.0), url=self.url)))
            t.start()
            t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(out, ["Fan on isaac-pi to 40 percent."])


# ---------------------------------------------------------------------------------------------- text to speech
class Speak(WithFake):
    def setUp(self):
        super().setUp()
        self.wav = make_wav(0.5, rate=22050)
        self.route("POST", "/speak", answer(self.wav, ctype="audio/wav"))
        self.url = self.fake.url + "/speak"

    def sent(self):
        req = self.fake.requests[-1]
        self.assertEqual(req["headers"]["Content-Type"], "application/json")
        return json.loads(req["body"])["text"]

    def test_returns_the_wav(self):
        self.assertEqual(speech.speak("Fan on isaac-pi set to 40 percent.", url=self.url), self.wav)
        self.assertEqual(self.sent(), "Fan on isaac-pi set to 40 percent.")

    def test_tidies_spaces_and_cuts_long_text_at_a_word(self):
        speech.speak("  Done.\n  Heater   on hung-pi. ", url=self.url)
        self.assertEqual(self.sent(), "Done. Heater on hung-pi.")
        long = " ".join(f"word{i}" for i in range(80))  # 509 characters
        speech.speak(long, url=self.url)
        text = self.sent()
        self.assertLessEqual(len(text), V.MAX_SPEAK_CHARS)
        self.assertGreater(len(text), V.MAX_SPEAK_CHARS - 10)
        self.assertTrue(long.startswith(text + " "))    # whole words only

    def test_nothing_to_say(self):
        for text in ("", "   \n ", None):
            with self.assertRaises(SpeechError) as e:
                speech.speak(text, url=self.url)
            self.assertEqual(str(e.exception), "Nothing to say.")
        self.assertEqual(self.fake.requests, [])

    def test_the_answer_must_be_sound(self):
        for body in (b"not a wav", make_wav(0.0, rate=22050)):
            self.route("POST", "/speak", answer(body, ctype="audio/wav"))
            with self.assertRaises(SpeechError) as e:
                speech.speak("Done.", url=self.url)
            self.assertEqual(str(e.exception), "Text-to-speech gave no sound.")

    def test_errors_become_plain_words(self):
        self.route("POST", "/speak", answer({"ok": False, "error": "No text."}, status=400))
        with self.assertRaises(SpeechError) as e:
            speech.speak("Done.", url=self.url)
        self.assertEqual(str(e.exception), "Text-to-speech failed.")
        with self.assertRaises(SpeechError) as e:
            speech.speak("Done.", url=closed_url("/speak"))
        self.assertEqual(str(e.exception), "Text-to-speech is not running on host-pi.")


# ---------------------------------------------------------------------------------------------- health
class Health(WithFake):
    def setUp(self):
        super().setUp()
        self.route("GET", "/", answer(b"<html>whisper.cpp</html>", ctype="text/html"))
        self.route("GET", "/health", answer({"ok": True, "voice": "en_US-lessac-medium"}))
        self.route("GET", "/v1/models", answer({"object": "list", "data": [{"id": "dllama"}]}))
        for name, value in (("STT_URL", self.fake.url + "/inference"), ("TTS_HEALTH_URL", self.fake.url + "/health"),
                            ("MODEL_HEALTH_URL", self.fake.url + "/v1/models"), ("_health_cache", None)):
            p = mock.patch.object(speech, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.now = 1000.0

    def fresh(self):
        """health() measured again: the clock moves past the cache."""
        self.now += speech.HEALTH_TTL_S
        return speech.health(now=self.now)

    def test_all_up_then_cached_for_10_s(self):
        self.assertEqual(speech.health(now=1000.0), {"stt": True, "tts": True, "model": True})
        self.assertEqual(sorted(r["path"] for r in self.fake.requests), ["/", "/health", "/v1/models"])
        self.route("GET", "/v1/models", answer({"error": {"message": "upstream unreachable"}}, status=502))
        h = speech.health(now=1009.9)
        self.assertEqual(h, {"stt": True, "tts": True, "model": True})
        self.assertEqual(len(self.fake.requests), 3)    # from the cache: nothing asked
        h["stt"] = False                                # a copy: the cache can't be changed from outside
        self.assertTrue(speech.health(now=1009.95)["stt"])
        self.assertEqual(speech.health(now=1010.0), {"stt": True, "tts": True, "model": False})
        self.assertEqual(len(self.fake.requests), 6)

    def test_model_up_only_with_a_data_list_and_no_error(self):
        for route, up in ((answer({"error": {"message": "upstream unreachable: refused"}}, status=502), False),
                          (answer({"error": "upstream HTTP 500", "data": []}), False),
                          (answer({"data": "none"}), False),
                          (answer([1, 2]), False),
                          (answer(b"not json", ctype="text/plain"), False),
                          (answer({"object": "list", "data": []}), True)):
            self.route("GET", "/v1/models", route)
            self.assertIs(self.fresh()["model"], up)

    def test_down_services(self):
        self.route("GET", "/health", answer({"ok": False}))
        self.route("GET", "/", answer(b"busy", status=503, ctype="text/plain"))
        self.assertEqual(self.fresh(), {"stt": False, "tts": False, "model": True})
        with mock.patch.object(speech, "STT_URL", closed_url("/inference")), \
                mock.patch.object(speech, "TTS_HEALTH_URL", closed_url("/health")), \
                mock.patch.object(speech, "MODEL_HEALTH_URL", closed_url("/v1/models")):
            self.assertEqual(self.fresh(), {"stt": False, "tts": False, "model": False})

    def test_a_slow_service_counts_as_down(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def stuck(headers, body):
            release.wait(5)
            return 200, "application/json", b'{"ok": true}'
        self.route("GET", "/health", stuck)
        with mock.patch.object(speech, "HEALTH_TIMEOUT_S", 0.1):
            self.assertEqual(self.fresh(), {"stt": True, "tts": False, "model": True})

    def test_real_clock_when_no_time_given(self):
        self.assertEqual(speech.health(), {"stt": True, "tts": True, "model": True})


# ---------------------------------------------------------------------------------------------- the model
class AskModel(WithFake):
    MESSAGES = [{"role": "system", "content": "Answer in one short sentence."},
                {"role": "user", "content": "why does the fiber get thinner?"}]

    def setUp(self):
        super().setUp()
        self.url = self.fake.url + "/v1/chat/completions"

    def reply(self, content, status=200):
        self.route("POST", "/v1/chat/completions",
                   answer({"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}, status))

    def test_one_reply_not_streamed(self):
        self.reply("  The spool pulls faster than the extruder feeds.\n")
        self.assertEqual(speech.ask_model(self.MESSAGES, url=self.url),
                         "The spool pulls faster than the extruder feeds.")
        sent = json.loads(self.fake.requests[0]["body"])
        self.assertEqual(sent["messages"], self.MESSAGES)
        self.assertEqual(sent["max_tokens"], 200)
        self.assertIs(sent["stream"], False)
        self.assertEqual(self.fake.requests[0]["headers"]["Content-Type"], "application/json")
        self.assertEqual(self.fake.requests[0]["headers"]["X-Fred-Lookup"], "1")   # or a 4B refuses it

    def test_hidden_reasoning_is_dropped(self):
        self.reply("<think>\nthe user asks...\n</think>\n\nIt is about 92 degrees.")
        self.assertEqual(speech.ask_model(self.MESSAGES, url=self.url), "It is about 92 degrees.")

    def test_errors_become_plain_words(self):
        cases = [
            (answer({"error": {"message": "upstream unreachable: [Errno 111]"}}, status=502), "The model is offline."),
            (answer({"error": {"message": "bad JSON"}}, status=400), "The model didn't answer."),
            (answer({"error": "busy"}), "The model didn't answer."),
            (answer({"choices": []}), "The model didn't answer."),
            (answer(b"not json", ctype="text/plain"), "The model didn't answer."),
        ]
        for route, words in cases:
            self.route("POST", "/v1/chat/completions", route)
            with self.assertRaises(SpeechError) as e:
                speech.ask_model(self.MESSAGES, url=self.url)
            self.assertEqual(str(e.exception), words)
        for content in (None, "   ", "<think>still thinking when the tokens ran out"):
            self.reply(content)
            with self.assertRaises(SpeechError) as e:
                speech.ask_model(self.MESSAGES, url=self.url)
            self.assertEqual(str(e.exception), "The model didn't answer.")
        with self.assertRaises(SpeechError) as e:
            speech.ask_model(self.MESSAGES, url=closed_url("/v1/chat/completions"))
        self.assertEqual(str(e.exception), "The model is offline.")

    def test_nothing_to_ask(self):
        for messages in ([], None):
            with self.assertRaises(SpeechError):
                speech.ask_model(messages, url=self.url)
        self.assertEqual(self.fake.requests, [])


class Interface(unittest.TestCase):
    def test_signatures_match_the_contract(self):
        def shape(fn):
            return [(p.name, p.kind.name, p.default) for p in inspect.signature(fn).parameters.values()]
        kw, pos, empty = "KEYWORD_ONLY", "POSITIONAL_OR_KEYWORD", inspect.Parameter.empty
        self.assertEqual(shape(speech.transcribe), [("wav", pos, empty), ("url", kw, V.STT_URL),
                                                    ("prompt", kw, V.STT_PROMPT), ("timeout", kw, 30.0)])
        self.assertEqual(shape(speech.speak), [("text", pos, empty), ("url", kw, V.TTS_URL), ("timeout", kw, 15.0)])
        self.assertEqual(shape(speech.health), [("now", kw, None)])
        self.assertEqual(shape(speech.ask_model), [("messages", pos, empty), ("url", kw, V.MODEL_URL),
                                                   ("timeout", kw, 60.0)])
        self.assertTrue(issubclass(SpeechError, Exception))


# ---------------------------------------------------------------------------------------------- the TTS server
class FakeVoice:
    """Stands in for piper.PiperVoice: synthesize_wav() sets the WAV format, as Piper 1.8 does, and writes 0.1 s."""

    def __init__(self):
        self.calls, self.fail, self.gate = [], False, None   # gate: an Event that holds each synthesis until set
        self.inside = threading.Event()                       # set when a synthesis starts
        self.active = self.most_active = 0
        self._lock = threading.Lock()

    def synthesize_wav(self, text, wav_file):
        with self._lock:
            self.calls.append(text)
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        self.inside.set()
        try:
            if self.gate is not None:
                self.gate.wait(5)
            if self.fail:
                raise RuntimeError("piper broke")
            wav_file.setframerate(22050)
            wav_file.setsampwidth(2)
            wav_file.setnchannels(1)
            wav_file.writeframes(b"\x01\x02" * 2205)
        finally:
            with self._lock:
                self.active -= 1


class SpyLock:
    """A lock that tells when a second user had to wait for it."""

    def __init__(self):
        self._lock = threading.Lock()
        self.waited = threading.Event()

    def __enter__(self):
        if not self._lock.acquire(blocking=False):
            self.waited.set()
            self._lock.acquire()
        return self

    def __exit__(self, *exc):
        self._lock.release()


class TtsServer(unittest.TestCase):
    def start(self, cache_size=tts_server.CACHE_SIZE):
        self.voice = FakeVoice()
        self.srv = tts_server.make_server(self.voice, port=0, name="fake-voice", cache_size=cache_size)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def setUp(self):
        self.start()

    def call(self, method, path, data=None, ctype="application/json"):
        """(status, content type, body), error statuses included."""
        req = urllib.request.Request(self.url + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", ctype)
        try:
            with OPENER.open(req, timeout=5) as resp:
                return resp.status, resp.headers.get_content_type(), resp.read()
        except urllib.error.HTTPError as e:
            with contextlib.closing(e):
                return e.code, e.headers.get_content_type(), e.read()

    def speak(self, text):
        return self.call("POST", "/speak", json.dumps({"text": text}).encode())

    def test_health(self):
        status, ctype, body = self.call("GET", "/health")
        self.assertEqual((status, ctype, json.loads(body)), (200, "application/json", {"ok": True, "voice": "fake-voice"}))

    def test_speaks_a_wav_and_keeps_it(self):
        status, ctype, body = self.speak("Fan on isaac-pi set to 40 percent.")
        self.assertEqual((status, ctype), (200, "audio/wav"))
        self.assertEqual(speech.wav_info(body), (22050, 1, 16, 0.1))
        self.assertEqual(self.speak("Fan on isaac-pi set to 40 percent.")[2], body)
        self.assertEqual(self.speak("  Fan on isaac-pi\nset to 40 percent. ")[2], body)   # same words, tidied
        self.assertEqual(self.voice.calls, ["Fan on isaac-pi set to 40 percent."])

    def test_the_cache_keeps_the_newest_texts(self):
        self.start(cache_size=2)
        for text in ("a", "b", "a", "c", "b"):          # "a" used again stays; "b" is the oldest when "c" comes
            self.assertEqual(self.speak(text)[0], 200)
        self.assertEqual(self.voice.calls, ["a", "b", "c", "b"])

    def test_bad_requests_get_400_and_plain_words(self):
        too_long = "x" * (V.MAX_SPEAK_CHARS + 1)
        cases = [
            (b'{"text": "Done."}', "text/plain", "Send JSON"),
            (b"Done.", "application/json", "Send JSON"),
            (b"\xff\xfe\x00", "application/json", "Send JSON"),
            (b'["Done."]', "application/json", "Send JSON"),
            (b'{"words": "Done."}', "application/json", "Send JSON"),
            (b'{"text": 42}', "application/json", "Send JSON"),
            (b'{"text": "  \\n "}', "application/json", "No text."),
            (json.dumps({"text": too_long}).encode(), "application/json", "Text is longer than 240 characters."),
            (json.dumps({"text": "a" * 9000}).encode(), "application/json", "Text is longer than 240 characters."),
        ]
        for data, ctype, words in cases:
            with self.subTest(data=data[:24], ctype=ctype):
                status, rtype, body = self.call("POST", "/speak", data, ctype)
                self.assertEqual((status, rtype), (400, "application/json"))
                reply = json.loads(body)
                self.assertIs(reply["ok"], False)
                self.assertTrue(reply["error"].startswith(words), reply["error"])
        self.assertEqual(self.speak("x" * V.MAX_SPEAK_CHARS)[0], 200)   # exactly at the limit is fine
        self.assertEqual(len(self.voice.calls), 1)

    def test_unknown_paths(self):
        self.assertEqual(self.call("GET", "/speak")[0], 404)
        self.assertEqual(self.call("POST", "/health", b"{}")[0], 404)
        self.assertEqual(self.call("GET", "/")[0], 404)

    def test_a_failed_synthesis_is_500_and_the_server_carries_on(self):
        self.voice.fail = True
        with self.assertLogs("fred-tts", level="WARNING") as logs:
            status, _, body = self.speak("Done.")
        self.assertEqual((status, json.loads(body)), (500, {"ok": False, "error": "Speech failed."}))
        self.assertIn("(RuntimeError)", logs.output[0])  # Piper's own error, not wave's complaint about the file
        self.voice.fail = False
        self.assertEqual(self.speak("Done.")[0], 200)   # the failure wasn't cached

    def test_synthesize_and_has_sound(self):
        voice = FakeVoice()
        self.assertTrue(tts_server.has_sound(tts_server.synthesize(voice, "Ready.")))
        voice.fail = True
        with self.assertRaises(RuntimeError):
            tts_server.synthesize(voice, "Ready.")

        class Mute:
            def synthesize_wav(self, text, wav_file):  # Piper with no sentence to say writes nothing at all
                pass
        with self.assertRaises(wave.Error):
            tts_server.synthesize(Mute(), "...")
        self.assertEqual(tts_server.error_name(wave.Error()), "wave.Error")
        self.assertEqual(tts_server.error_name(RuntimeError()), "RuntimeError")

    def test_one_synthesis_at_a_time(self):
        spy = self.srv.speaker.synth_lock = SpyLock()
        self.voice.gate = threading.Event()
        self.addCleanup(self.voice.gate.set)
        status = {}

        def ask(text):
            status[text] = self.speak(text)[0]
        first = threading.Thread(target=ask, args=("first",))
        first.start()
        self.assertTrue(self.voice.inside.wait(5))
        second = threading.Thread(target=ask, args=("second",))
        second.start()
        self.assertTrue(spy.waited.wait(5))             # the second request is waiting for the first
        self.assertEqual(self.voice.calls, ["first"])
        self.voice.gate.set()
        first.join(5)
        second.join(5)
        self.assertEqual(status, {"first": 200, "second": 200})
        self.assertEqual(self.voice.calls, ["first", "second"])
        self.assertEqual(self.voice.most_active, 1)

    def test_one_log_line_per_request_never_the_text(self):
        with self.assertLogs("fred-tts", level="INFO") as logs:
            self.speak("my secret words")
            self.speak("my secret words")
            self.call("POST", "/speak", b'{"text": "secret but bad"', "application/json")
        self.assertEqual(len(logs.output), 3)
        self.assertFalse([line for line in logs.output if "secret" in line])
        self.assertIn("15 chars", logs.output[0])
        self.assertIn("(cached)", logs.output[1])
        self.assertIn("400", logs.output[2])
        with self.assertNoLogs("fred-tts", level="INFO"):    # the hub's health checks every 10 s stay quiet
            self.call("GET", "/health")

    def test_with_the_speech_client(self):
        wav = speech.speak("Stopped all FrEDs.", url=self.url + "/speak")
        self.assertEqual(speech.wav_info(wav)[0], 22050)
        with mock.patch.object(speech, "TTS_HEALTH_URL", self.url + "/health"), \
                mock.patch.object(speech, "_health_cache", None):
            self.assertIs(speech.health(now=5.0)["tts"], True)

    def test_loopback_only(self):
        for host, ok in (("127.0.0.1", True), ("127.0.0.2", True), ("localhost", True), ("0.0.0.0", False),
                         ("10.0.0.5", False), ("::1", False), ("host-pi", False), ("", False)):
            self.assertIs(tts_server.is_loopback(host), ok, host)
        with self.assertRaises(ValueError):
            tts_server.make_server(FakeVoice(), host="0.0.0.0", port=0)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            tts_server.main(["--voice", "voice.onnx", "--host", "0.0.0.0"])    # refused before loading anything
        self.assertIn("loopback", err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            tts_server.main(["--voice", "/nonexistent/voice.onnx"])
        self.assertIn("no voice file", err.getvalue())


class TtsMain(unittest.TestCase):
    """main(), as fred-tts.service runs it, with a fake piper module."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [f.unlink() for f in folder.iterdir()] and folder.rmdir())
        self.onnx = folder / "en_US-test-medium.onnx"
        self.onnx.write_bytes(b"not really onnx")
        Path(f"{self.onnx}.json").write_text("{}")
        self.voice = FakeVoice()
        self.loaded = []
        piper = types.ModuleType("piper")
        piper.PiperVoice = types.SimpleNamespace(load=lambda path: self.loaded.append(path) or self.voice)
        self.made, self.serving = [], threading.Event()
        make_server = tts_server.make_server

        def keep(*args, **kwargs):
            self.calls_before_port = list(self.voice.calls)
            self.made.append(make_server(*args, **kwargs))
            self.serving.set()
            return self.made[-1]
        for p in (mock.patch.dict(sys.modules, {"piper": piper}), mock.patch.object(tts_server, "make_server", keep),
                  mock.patch.object(logging, "basicConfig")):     # leave the test run's logging alone
            p.start()
            self.addCleanup(p.stop)

    def test_loads_once_warms_up_then_serves(self):
        with self.assertLogs("fred-tts", level="INFO") as logs:
            t = threading.Thread(target=tts_server.main, args=(["--voice", str(self.onnx), "--port", "0"],),
                                 daemon=True)
            t.start()
            self.assertTrue(self.serving.wait(5))       # main() makes the server only after the warm-up
            [srv] = self.made
            self.addCleanup(srv.server_close)
            url = f"http://127.0.0.1:{srv.server_address[1]}"
            with OPENER.open(url + "/health", timeout=5) as resp:
                self.assertEqual(json.loads(resp.read()), {"ok": True, "voice": "en_US-test-medium"})
            srv.shutdown()
            t.join(5)
            self.assertTrue(srv.speaker.prerendered.wait(5))    # then made the common phrases in the background
        self.assertFalse(t.is_alive())
        self.assertEqual(self.loaded, [str(self.onnx)])
        self.assertEqual(self.calls_before_port, [tts_server.WARM_UP_TEXT])  # spoke once before it opened the port
        self.assertEqual(self.voice.calls, [tts_server.WARM_UP_TEXT] + phrases.common_phrases())
        self.assertTrue([line for line in logs.output if "fred-tts up on http://127.0.0.1:" in line])

    def test_no_prerender(self):
        with self.assertLogs("fred-tts", level="INFO"):
            t = threading.Thread(target=tts_server.main, daemon=True,
                                 args=(["--voice", str(self.onnx), "--port", "0", "--no-prerender"],))
            t.start()
            self.assertTrue(self.serving.wait(5))
            [srv] = self.made
            self.addCleanup(srv.server_close)
            srv.shutdown()
            t.join(5)
        self.assertEqual(self.voice.calls, [tts_server.WARM_UP_TEXT])
        self.assertFalse(srv.speaker.prerendered.is_set())

    def test_stops_when_the_voice_cant_speak(self):
        self.voice.fail = True
        with self.assertLogs("fred-tts", level="ERROR"), self.assertRaises(SystemExit) as e:
            tts_server.main(["--voice", str(self.onnx), "--port", "0"])
        self.assertEqual(e.exception.code, 1)
        self.assertEqual(self.made, [])                 # never opened a port


if __name__ == "__main__":
    unittest.main()

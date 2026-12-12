"""Voice mode: speech to text while the person speaks, on host-pi (deploy/fred-stt-stream.service). A small HTTP
server around Vosk (small en-us model), restricted to the command words (fleet/voice/stream_rules.py).

    python -m fleet.voice.stt_stream_server --model <vosk model folder> [--host 127.0.0.1] [--port 8094] [--verbose]

    GET  /health            -> {"ok": true, "model": name, "words": n, "missing": [...], "sessions": n}
    POST /feed?sid=<id>     body: raw 16 kHz mono 16-bit little-endian PCM, at most MAX_PIECE_BYTES
                            -> {"ok": true, "text": "<running guess>"}   (a new sid starts a session; with &check=1
                            the session uses stream_rules.CHECK_WORDS, to double-check a spoken "yes" or "stop"; with &check=2
                            it uses stream_rules.PAGE_WORDS, the words of the rest of the screen; with &check=3 it has no word list, for a
                            first look at a spoken question, fleet/hub/first_look.py)
    POST /flush?sid=<id>    -> {"ok": true, "text": "<running guess>"} with the words so far made final (Vosk's
                            FinalResult); the session goes on with the next piece
    POST /end?sid=<id>      -> {"ok": true, "text": "<final text>"}; the session is gone
    POST /drop?sid=<id>     -> {"ok": true}; the session is gone (nothing decoded)
    Bad input -> 400 {"ok": false, "error": "<plain words>"}.

Why a separate service and not inside the hub: the hub runs /usr/bin/python3 with only paho-mqtt, Vosk is a native
library, and a crash or a stall here must never touch Stop. The hub (fleet/hub/voice_stream.py) gives every request
a short timeout; when this service is down the hub sends the recording to whisper as before.

The running guess is all the text Vosk has fixed so far plus its current partial result. Vosk's own end-of-speech
(0.83 s after speech on host-pi) only splits the text; the hub decides when to act (stream_rules.decide()). The
partial result can lag the speech by 0.4 s ("which machines" while "are online" is being said), so after a short
quiet the hub asks for /flush: Vosk's final words for the audio so far ("which machines are online"), a few ms.
At start the service logs the grammar words the model doesn't know (they are left out of the word list; the
sounds-like table in stream_rules.py maps what Vosk hears instead, e.g. "extrude" -> "extruder").

Sessions: one recogniser per recording. One that hasn't been fed for IDLE_S is dropped; at most MAX_SESSIONS (the
oldest goes). Listens on a loopback address only; never keeps audio; logs one line per finished session (length,
time spent decoding; never the words).

Standard library plus `vosk` (on host-pi: /opt/fred-voice/vosk-site with the voice service's Python). vosk is
imported only in load_model(), so the tests run without it and give make_server() a fake recogniser.
Missing vosk or model: one log line, exit code 3 (the unit doesn't restart on it), and the hub uses whisper only.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fleet.voice import stream_rules
from fleet.voice.contract import STT_SAMPLE_RATE
from fleet.voice.tts_server import is_loopback

log = logging.getLogger("fred-stt-stream")

DEFAULT_PORT = 8094             # 8093 is Doctor mode's fred-doctor
STREAM_URL = f"http://127.0.0.1:{DEFAULT_PORT}"     # the hub's default (fleet/hub/voice_stream.py)
MAX_PIECE_BYTES = 64 * 1024     # 2 s of audio; the page sends about 0.1 s at a time
IDLE_S = 30.0
MAX_SESSIONS = 8
SID_RE = re.compile(r"[0-9a-f]{8,64}")
EXIT_NOT_INSTALLED = 3


class Session:
    def __init__(self, rec, now):
        self.rec = rec
        self.fixed = []             # text Vosk has fixed (its own end-of-speech), oldest first
        self.partial = ""
        self.last = now
        self.started = now
        self.audio_s = 0.0
        self.busy_s = 0.0
        self.lock = threading.Lock()

    def text(self) -> str:
        return " ".join(t for t in self.fixed + [self.partial] if t)

    def feed(self, pcm: bytes) -> str:
        """Under self.lock."""
        t0 = time.perf_counter()
        if self.rec.AcceptWaveform(pcm):
            fixed = _text(self.rec.Result(), "text")
            if fixed:
                self.fixed.append(fixed)
            self.partial = ""
        else:
            self.partial = _text(self.rec.PartialResult(), "partial")
        self.busy_s += time.perf_counter() - t0
        self.audio_s += len(pcm) / (2 * STT_SAMPLE_RATE)
        return self.text()

    def finish(self) -> str:
        """Under self.lock."""
        t0 = time.perf_counter()
        last = _text(self.rec.FinalResult(), "text")
        self.busy_s += time.perf_counter() - t0
        self.partial = ""
        if last:
            self.fixed.append(last)
        return self.text()


def _text(answer: str, key: str) -> str:
    try:
        return " ".join(str(json.loads(answer).get(key) or "").split())
    except (ValueError, AttributeError):
        return ""


def make_server(new_recogniser, *, host: str = "127.0.0.1", port: int = DEFAULT_PORT, name: str = "vosk",
                words: int = 0, missing: tuple = (), clock=time.monotonic) -> ThreadingHTTPServer:
    """A server, bound but not yet serving (call serve_forever()). new_recogniser() -> an object with Vosk's
    KaldiRecognizer methods (AcceptWaveform, Result, PartialResult, FinalResult). Tests pass a fake and port 0."""
    if not is_loopback(host):
        raise ValueError(f"{host} is not a loopback address: the speech service is for the hub on this Pi only.")
    sessions: dict[str, Session] = {}
    lock = threading.Lock()

    def reap(now):
        """Under lock: drop idle sessions, and the oldest beyond MAX_SESSIONS."""
        for sid in [k for k, s in sessions.items() if now - s.last > IDLE_S]:
            log.info("session dropped after %.0f s without audio", IDLE_S)
            del sessions[sid]
        while len(sessions) >= MAX_SESSIONS:
            del sessions[min(sessions, key=lambda k: sessions[k].last)]
            log.info("session dropped: more than %d at once", MAX_SESSIONS)

    def done(s: Session, how: str):
        log.info("session %s: %.1f s of audio, %.0f ms decoding (%.1f %% of real time)", how, s.audio_s,
                 1000 * s.busy_s, 100 * s.busy_s / s.audio_s if s.audio_s else 0.0)

    class Handler(BaseHTTPRequestHandler):
        server_version = "fred-stt-stream"
        sys_version = ""
        timeout = 10

        def log_message(self, fmt, *args):      # our own logs instead, never with the words
            pass

        def reply(self, code: int, obj: dict) -> None:
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if urlsplit(self.path).path != "/health":
                return self.reply(404, {"ok": False, "error": "Unknown endpoint."})
            with lock:
                n = len(sessions)
            log.debug("health")
            return self.reply(200, {"ok": True, "model": name, "words": words, "missing": list(missing),
                                    "sessions": n})

        def do_POST(self):
            u = urlsplit(self.path)
            sid = (parse_qs(u.query).get("sid") or [""])[0]
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_PIECE_BYTES:
                self.close_connection = True
                return self.reply(400, {"ok": False, "error": f"A piece is at most {MAX_PIECE_BYTES} bytes."})
            body = self.rfile.read(n) if n else b""
            if u.path not in ("/feed", "/flush", "/end", "/drop"):
                return self.reply(404, {"ok": False, "error": "Unknown endpoint."})
            if not SID_RE.fullmatch(sid):
                return self.reply(400, {"ok": False, "error": "Bad session id."})
            if len(body) % 2:
                return self.reply(400, {"ok": False, "error": "16-bit audio has an even number of bytes."})
            now = clock()
            with lock:
                s = sessions.pop(sid, None) if u.path in ("/drop", "/end") else sessions.get(sid)
                if s is None and u.path == "/feed":     # a new sid starts a session
                    reap(now)
                    check = {"1": 1, "2": 2, "3": 3}.get((parse_qs(u.query).get("check") or [""])[0])
                    s = sessions[sid] = Session(new_recogniser(check=check) if check else new_recogniser(), now)
                if s is not None:
                    s.last = now
            if u.path == "/drop":
                if s is not None:
                    done(s, "dropped")
                return self.reply(200, {"ok": True})
            if s is None:                       # /end or /flush of a session that is gone: nothing more to say
                return self.reply(200, {"ok": True, "text": ""})
            try:
                with s.lock:
                    if u.path == "/feed":
                        text = s.feed(body) if body else s.text()
                    else:
                        text = s.finish()
            except Exception as e:  # noqa: BLE001  a decoder error ends this session, not the server
                log.warning("decoder failed (%s); session dropped", type(e).__name__)
                with lock:
                    sessions.pop(sid, None)
                return self.reply(500, {"ok": False, "error": "The recogniser failed."})
            if u.path == "/end":
                done(s, "ended")
            return self.reply(200, {"ok": True, "text": text})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.sessions = sessions
    return server


def load_model(path: str):
    """(new_recogniser, word count, missing words). vosk is imported here, not at the top, so the tests run without
    it. Raises ImportError (no vosk) or OSError (no model)."""
    import vosk
    vosk.SetLogLevel(-1)
    if not (Path(path) / "am").is_dir():
        raise OSError(f"no Vosk model in {path}")
    model = vosk.Model(path)
    words_file = Path(path) / "graph" / "words.txt"
    if words_file.is_file():        # big models list their words; the small one only answers find_word
        vocab = {line.split()[0] for line in words_file.read_text(encoding="utf-8").splitlines() if line.strip()}
        known = vocab.__contains__
    else:
        def known(w):
            return model.vosk_model_find_word(w) >= 0
    words, missing = stream_rules.vosk_words(known)
    grammar = json.dumps(words)

    second = json.dumps([w for w in stream_rules.CHECK_WORDS if w == stream_rules.UNK or known(w)])

    third = json.dumps([w for w in stream_rules.PAGE_WORDS if known(w)] + [stream_rules.UNK])

    def new_recogniser(check=0):
        if int(check) == 3:
            return vosk.KaldiRecognizer(model, STT_SAMPLE_RATE)
        return vosk.KaldiRecognizer(model, STT_SAMPLE_RATE, {1: second, 2: third}.get(int(check), grammar))
    return new_recogniser, len(words) - 1, missing


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m fleet.voice.stt_stream_server",
                                 description="Speech to text while the person speaks (Vosk) for the FrED hub.")
    ap.add_argument("--model", required=True, help="Vosk model folder (vosk-model-small-en-us-0.15)")
    ap.add_argument("--host", default="127.0.0.1", help="loopback address to listen on (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port (default {DEFAULT_PORT})")
    ap.add_argument("--verbose", action="store_true", help="also log every health check")
    args = ap.parse_args(argv)
    if not is_loopback(args.host):
        ap.error(f"--host {args.host}: only a loopback address such as 127.0.0.1 is allowed.")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    t0 = time.monotonic()
    try:
        new_recogniser, n, missing = load_model(args.model)
        for check in (0, 3):                     # the first recogniser and decode are the slow ones
            warm = new_recogniser(check=check)
            warm.AcceptWaveform(b"\0\0" * (STT_SAMPLE_RATE // 2))
            warm.FinalResult()
    except ImportError:
        log.error("vosk is not installed for this Python: streaming speech to text is off (the hub uses whisper)")
        sys.exit(EXIT_NOT_INSTALLED)
    except OSError as e:
        log.error("%s: streaming speech to text is off (the hub uses whisper)", e)
        sys.exit(EXIT_NOT_INSTALLED)
    if missing:
        mapped = sorted(w for w in missing if w in stream_rules.SOUNDS_LIKE.values())
        log.warning("grammar words not in the Vosk model, left out: %s%s", ", ".join(missing),
                    f" (heard through the sounds-like table: {', '.join(mapped)})" if mapped else "")
    server = make_server(new_recogniser, host=args.host, port=args.port, name=Path(args.model).name, words=n,
                         missing=tuple(missing))
    log.info("model %s loaded in %.1f s with %d command words; fred-stt-stream up on http://%s:%d",
             Path(args.model).name, time.monotonic() - t0, n, *server.server_address[:2])
    server.serve_forever()


if __name__ == "__main__":
    main()

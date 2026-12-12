"""Voice mode: text to speech on host-pi, a small HTTP server around Piper (deploy/fred-tts.service).

    python -m fleet.voice.tts_server --voice <file.onnx> [--host 127.0.0.1] [--port 8092] [--no-prerender] [--verbose]

    GET  /health                -> {"ok": true, "voice": "<voice file name without .onnx>"}
    POST /speak {"text"}        -> audio/wav: the whole text in one WAV file (as before).
    POST /speak-stream {"text"} -> STREAM_TYPE: the text phrase by phrase (fleet/voice/phrases.py), each phrase sent
                                   as soon as it is made, so the first one plays while the rest is made.
    Text: 1 to MAX_SPEAK_CHARS characters (fleet/voice/contract.py), sent as JSON.
    Bad input -> 400 {"ok": false, "error": "<plain words>"}; a failed synthesis before any sound -> 500.

The stream (STREAM_TYPE) is a row of pieces, each a 4-byte big-endian length and then that many bytes of a complete
WAV file (16-bit PCM, the voice's own rate), and a length of 0 at the end. Why small WAV files and not raw PCM: each
piece is a file the browser's decodeAudioData() and Python's wave module already read, it carries its own rate (a
"low" voice is 16 kHz, medium 22.05 kHz), and a piece is exactly a cached phrase. The 4-byte length lets the reader
find the pieces whatever way the network cuts the bytes. A phrase that isn't the last ends with GAP_S of silence,
a short pause at the joint on top of Piper's own. A stream that stops without the 0 at the end was cut off (Piper
failed mid-way): play what came, then stop.

The voice is loaded once at start (3.3 s on host-pi) and speaks one word before the port opens, so /health
answering means it can speak. After that a short sentence takes about 0.7 s (lead's check C2). One synthesis at a
time (host-pi heats up, and the hub asks for one at a time anyway).

Cache (one per server, so one per voice: a different --voice starts with its own): every phrase and whole text made
is kept, the newest `cache_size` of them, plus the common replies' phrases (phrases.common_phrases(), about 100),
made once at start in a background thread and kept for good. That thread starts after the port opens and steps aside
for every live request (one phrase of waiting at most), so it never delays an answer.

Listens on a loopback address only: the hub on the same Pi (fleet/voice/speech.py) is the only client. Logs one line
per request (length, size, time; never the text); health checks are logged only with --verbose, because the hub
asks every 10 s. A stream stops making phrases as soon as the hub has gone (the page cancelled it).

Standard library plus Piper (`piper-tts`, in /opt/fred-voice/piper-env on host-pi). piper is imported only in
load_voice(), so the tests run without it and give make_server() a fake voice.
"""
from __future__ import annotations

import argparse
import io
import ipaddress
import json
import logging
import select
import socket
import struct
import sys
import threading
import time
import wave
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from fleet.voice import phrases
from fleet.voice.phrase_store import PhraseStore, voice_key
from fleet.voice.contract import MAX_SPEAK_CHARS, TTS_URL

log = logging.getLogger("fred-tts")

DEFAULT_PORT = urlsplit(TTS_URL).port or 8092
CACHE_SIZE = 128                # recent phrases and texts kept, newest used last (about 90 KB each: ~12 MB at most)
MAX_KEPT = 256                  # common phrases kept for good (common_phrases() gives about 100: ~9 MB)
MAX_BODY_BYTES = 8192           # a JSON body with MAX_SPEAK_CHARS characters, even all escaped, fits easily
DRAIN_BYTES = 65536             # a refused body up to this size is still read, so the client gets the answer cleanly
WARM_UP_TEXT = "Ready."
STREAM_TYPE = "application/x-fred-wav-stream"
GAP_S = 0.05                    # silence added after each phrase but the last (Piper leaves 0.15-0.3 s of its own)
END = struct.pack(">I", 0)      # the stream's last 4 bytes


def tidy(text: str) -> str:
    return " ".join(str(text).split())


class Speaker:
    """One loaded voice: one synthesis at a time, and its cache (the newest `cache_size` texts, plus the phrases
    made by prerender(), kept for good).

    `voice` is a piper.PiperVoice, or anything with synthesize_wav(text, wave_writer) that sets the WAV format
    and writes the frames (Piper 1.8 does both)."""

    def __init__(self, voice, cache_size: int = CACHE_SIZE, store: PhraseStore | None = None):
        self.voice = voice
        self.store = store                      # ready-made phrases on disk (phrase_store.py), or None
        self.cache_size = cache_size
        self.synth_lock = threading.Lock()      # one synthesis at a time
        self._cache_lock = threading.Lock()
        self._cache: OrderedDict[str, bytes] = OrderedDict()
        self._kept: dict[str, bytes] = {}       # made by prerender(): never dropped
        self._live = 0                          # live requests waiting for or holding synth_lock
        self._live_done = threading.Condition()
        self.prerendered = threading.Event()    # set when prerender() has finished
        self.stop_prerender = threading.Event()

    def wav(self, text: str) -> tuple[bytes, bool]:
        """(the WAV file, True if it came from the cache). A live request: prerender() waits for it."""
        data = self._cached(text)
        if data is not None:
            return data, True
        with self._live_done:
            self._live += 1
        try:
            with self.synth_lock:
                data = self._cached(text)       # made by another request while this one waited
                if data is not None:
                    return data, True
                data = synthesize(self.voice, text)
        finally:
            with self._live_done:
                self._live -= 1
                self._live_done.notify_all()
        with self._cache_lock:
            self._cache[text] = data
            self._cache.move_to_end(text)
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return data, False

    def _cached(self, text: str) -> bytes | None:
        with self._cache_lock:
            data = self._kept.get(text)
            if data is None:
                data = self._cache.get(text)
                if data is not None:
                    self._cache.move_to_end(text)
            return data

    def prerender(self, texts) -> int:
        """Make each text (tidied) and keep it for good, at most MAX_KEPT, stepping aside whenever a live request
        waits. Returns how many were made. A text Piper can't say is skipped (logged by kind, never the text)."""
        made, loaded, t0, size = 0, 0, time.monotonic(), 0
        try:
            for text in texts:
                text = tidy(text)
                if self.stop_prerender.is_set() or len(self._kept) >= MAX_KEPT:
                    break
                if not text or text in self._kept:
                    continue
                with self._cache_lock:
                    data = self._cache.pop(text, None)
                if data is None and self.store is not None:
                    data = self.store.load(text)
                    loaded += data is not None
                if data is None:
                    with self._live_done:       # live requests first
                        self._live_done.wait_for(lambda: self._live == 0)
                    try:
                        with self.synth_lock:
                            data = synthesize(self.voice, text)
                    except Exception as e:      # noqa: BLE001  one bad phrase must not stop the rest
                        log.warning("pre-render: one phrase failed (%s)", error_name(e))
                        continue
                    made += 1
                    if self.store is not None:
                        self.store.save(text, data)
                with self._cache_lock:
                    self._kept[text] = data
                size += len(data)
            log.info("pre-rendered %d phrases (%d made, %d from disk, %.1f MB) in %.1f s", len(self._kept), made,
                     loaded, size / 1e6, time.monotonic() - t0)
        finally:
            self.prerendered.set()
        return made

    def start_prerender(self, texts) -> threading.Thread:
        """prerender(texts) in a background thread (daemon: it never holds the service up at stop)."""
        th = threading.Thread(target=self.prerender, args=(list(texts),), name="tts-prerender", daemon=True)
        th.start()
        return th


def synthesize(voice, text: str) -> bytes:
    """One WAV file of `text` spoken by `voice`. Raises whatever the voice raises (not wave's complaint about the
    unfinished file), or wave.Error when the voice wrote nothing at all."""
    buf = io.BytesIO()
    w = wave.open(buf, "wb")
    try:
        voice.synthesize_wav(text, w)
    except BaseException:
        try:
            w.close()
        except wave.Error:
            pass
        raise
    w.close()                                   # writes the real length into the header
    return buf.getvalue()


def has_sound(data: bytes) -> bool:
    """True when this WAV file holds at least one frame."""
    with wave.open(io.BytesIO(data), "rb") as w:
        return w.getnframes() > 0


def with_gap(data: bytes, seconds: float) -> bytes:
    """The same WAV file with `seconds` of silence at the end."""
    with wave.open(io.BytesIO(data), "rb") as r:
        params, frames = r.getparams(), r.readframes(r.getnframes())
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams(params)
        w.writeframes(frames + b"\0" * (round(seconds * params.framerate) * params.sampwidth * params.nchannels))
    return buf.getvalue()


def piece(data: bytes) -> bytes:
    """One piece of the stream: the 4-byte big-endian length, then the WAV file."""
    return struct.pack(">I", len(data)) + data


def peer_closed(sock) -> bool:
    """True when the other end has closed this connection (it would read as end of file now)."""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        return bool(readable) and sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def error_name(e: BaseException) -> str:
    """The kind of error, for the log ("RuntimeError", "wave.Error"); never its message, which may hold the text."""
    kind = type(e)
    return kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__}.{kind.__qualname__}"


def is_loopback(host: str) -> bool:
    """True for localhost and 127.x.x.x addresses."""
    if host == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.version == 4 and addr.is_loopback


def make_server(voice, *, host: str = "127.0.0.1", port: int = DEFAULT_PORT, name: str = "voice",
                cache_size: int = CACHE_SIZE, store: PhraseStore | None = None) -> ThreadingHTTPServer:
    """A server for one loaded voice, bound but not yet serving (call serve_forever()). Its Speaker is
    server.speaker (call server.speaker.start_prerender(...) to fill the cache). Tests pass a fake voice and port 0."""
    if not is_loopback(host):
        raise ValueError(f"{host} is not a loopback address: the speech service is for the hub on this Pi only.")
    speaker = Speaker(voice, cache_size, store)

    class Handler(BaseHTTPRequestHandler):
        server_version = "fred-tts"
        sys_version = ""
        timeout = 15                            # seconds a client may take to send its request

        def log_message(self, fmt, *args):      # our own one-line logs instead, never with the text
            pass

        def head(self, code: int, ctype: str, length: int | None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

        def reply(self, code: int, body: bytes, ctype: str) -> None:
            self.head(code, ctype, len(body))
            self.wfile.write(body)

        def fail(self, code: int, error: str) -> None:
            log.info("%s %s -> %d %s", self.command, urlsplit(self.path).path[:40], code, error)
            self.reply(code, json.dumps({"ok": False, "error": error}).encode(), "application/json")

        def do_GET(self):
            if urlsplit(self.path).path != "/health":
                return self.fail(404, "Not found.")
            log.debug("GET /health -> 200")
            self.reply(200, json.dumps({"ok": True, "voice": name}).encode(), "application/json")

        def do_POST(self):
            t0 = time.monotonic()
            path = urlsplit(self.path).path
            if path not in ("/speak", "/speak-stream"):
                return self.fail(404, "Not found.")
            text, error = self.read_text()
            if error:
                return self.fail(400, error)
            if path == "/speak-stream":
                return self.stream(text, t0)
            try:
                data, cached = speaker.wav(text)
            except Exception as e:              # Piper failed: say so, keep serving
                log.warning("POST /speak %d chars -> 500 (%s)", len(text), error_name(e))
                return self.reply(500, json.dumps({"ok": False, "error": "Speech failed."}).encode(),
                                  "application/json")
            log.info("POST /speak %d chars -> %d bytes in %.2f s%s", len(text), len(data), time.monotonic() - t0,
                     " (cached)" if cached else "")
            self.reply(200, data, "audio/wav")

        def stream(self, text: str, t0: float) -> None:
            """The text phrase by phrase (see the module notes). The first phrase is made before the 200, so a
            Piper that fails at once still gets a plain 500."""
            parts = phrases.split(text)
            sent = hits = size = 0
            first_s, how = 0.0, "all"
            try:
                for n, part in enumerate(parts):
                    if n and peer_closed(self.connection):
                        how = "client left"
                        break
                    try:
                        data, cached = speaker.wav(part)
                    except Exception as e:      # Piper failed on this phrase
                        if not sent:
                            log.warning("POST /speak-stream %d chars -> 500 (%s)", len(text), error_name(e))
                            return self.reply(500, json.dumps({"ok": False, "error": "Speech failed."}).encode(),
                                              "application/json")
                        how = f"cut off ({error_name(e)})"
                        break
                    if n < len(parts) - 1:
                        data = with_gap(data, GAP_S)
                    if not sent:
                        self.head(200, STREAM_TYPE, None)
                        first_s = time.monotonic() - t0
                    self.wfile.write(piece(data))
                    sent, hits, size = sent + 1, hits + cached, size + len(data)
                else:
                    self.wfile.write(END)
            except OSError:                     # the hub went away mid-write (the page cancelled)
                how = "client left"
            log.info("POST /speak-stream %d chars, %d phrases (%d cached) -> %s: %d sent, %d bytes, first in %.2f s, "
                     "last in %.2f s", len(text), len(parts), hits, how, sent, size, first_s, time.monotonic() - t0)
            self.close_connection = True

        def read_text(self) -> tuple[str, str | None]:
            """(the text, spaces tidied, None) or ("", what is wrong with the request)."""
            try:
                size = int(self.headers.get("Content-Length") or "")
            except ValueError:
                size = -1
            if size < 0:
                return "", "Send JSON: {\"text\": \"...\"}."
            raw = self.rfile.read(min(size, DRAIN_BYTES))     # read it even when refusing (else Linux may reset)
            if size > MAX_BODY_BYTES:
                return "", f"Text is longer than {MAX_SPEAK_CHARS} characters."
            if self.headers.get_content_type() != "application/json":
                return "", "Send JSON: {\"text\": \"...\"}."
            try:
                body = json.loads(raw)
            except ValueError:                  # not JSON, or not UTF-8
                return "", "Send JSON: {\"text\": \"...\"}."
            text = body.get("text") if isinstance(body, dict) else None
            if not isinstance(text, str):
                return "", "Send JSON: {\"text\": \"...\"}."
            text = tidy(text)
            if not text:
                return "", "No text."
            if len(text) > MAX_SPEAK_CHARS:
                return "", f"Text is longer than {MAX_SPEAK_CHARS} characters."
            return text, None

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.speaker = speaker
    return server


def load_voice(path: str):
    """Piper's voice from an .onnx file (its .onnx.json must be next to it). Piper is imported here, not at the top,
    so the tests run without it."""
    from piper import PiperVoice
    return PiperVoice.load(path)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m fleet.voice.tts_server",
                                 description="Text to speech for the FrED hub: Piper behind a small HTTP server.")
    ap.add_argument("--voice", required=True, help="Piper voice file (.onnx, with its .onnx.json next to it)")
    ap.add_argument("--host", default="127.0.0.1", help="loopback address to listen on (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port (default {DEFAULT_PORT})")
    ap.add_argument("--no-prerender", action="store_true", help="don't make the common replies at start")
    ap.add_argument("--store", metavar="FOLDER", help="keep the common replies' audio in this folder, so later starts "
                    "load them instead of making them again (host-pi: /var/cache/fred-voice/tts)")
    ap.add_argument("--verbose", action="store_true", help="also log every health check")
    args = ap.parse_args(argv)
    if not is_loopback(args.host):
        ap.error(f"--host {args.host}: only a loopback address such as 127.0.0.1 is allowed (the hub on this Pi is "
                 "the only client).")
    voice_path = Path(args.voice)
    for p in (voice_path, Path(f"{voice_path}.json")):
        if not p.is_file():
            ap.error(f"no voice file {p}")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    t0 = time.monotonic()
    voice = load_voice(str(voice_path))
    t1 = time.monotonic()
    try:
        ok = has_sound(synthesize(voice, WARM_UP_TEXT))  # the first one is the slow one; /health must mean "can speak"
    except Exception as e:
        log.error("the voice %s could not speak (%s); stopping", voice_path.stem, error_name(e))
        sys.exit(1)
    if not ok:
        log.error("the voice %s made no sound for %r; stopping", voice_path.stem, WARM_UP_TEXT)
        sys.exit(1)
    store = PhraseStore(Path(args.store), voice_key(voice_path)) if args.store and not args.no_prerender else None
    server = make_server(voice, host=args.host, port=args.port, name=voice_path.stem, store=store)
    log.info("voice %s loaded in %.1f s, first sentence in %.1f s; fred-tts up on http://%s:%d", voice_path.stem,
             t1 - t0, time.monotonic() - t1, *server.server_address[:2])
    if not args.no_prerender:
        server.speaker.start_prerender(phrases.common_phrases())
    try:
        server.serve_forever()
    finally:
        server.speaker.stop_prerender.set()


if __name__ == "__main__":
    main()

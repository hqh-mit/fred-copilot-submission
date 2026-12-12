"""Voice mode on the hub: speech to text while the person speaks (design: docs/design-memos/voice-mode/STREAMING-STT.md).

After the Talk press the page sends the recording in pieces of about 0.1 s (POST /api/voice/stream, raw 16 kHz mono
16-bit PCM). Each piece goes to the Vosk service (fleet/voice/stt_stream_server.py, 127.0.0.1:8094); the answer is
the running guess, shown live in the voice bar. stream_rules.decide() says when to act; then the guess goes through
VoiceBridge.say() like any typed or heard line, so the safety rules are exactly the ones of today. If no complete
command was found when the person stops, the whole recording (kept here, in memory, until the session ends) goes to
whisper through VoiceBridge.audio(), as before.

Why short HTTP POSTs and not a WebSocket: the hub's server (http.server) has no WebSocket, and plain POSTs pass
through `tailscale serve` (an HTTPS reverse proxy) and the kiosk's direct http://127.0.0.1:8081 alike. The page keeps
one request in flight; audio that piles up meanwhile goes in the next one, so a slow network delays the guess but
never builds a backlog.

Stop never waits on anything slow: the Vosk call has a FEED_TIMEOUT_S timeout, and the moment it fails the session
stops using it (and new sessions skip it for DOWN_RETRY_S); the rest of the recording just goes to whisper at the end.
Nothing here holds speech.LOCK: Vosk is light (6.5-7.3 % of one core on host-pi) and runs beside whisper and Piper.

When to act (stream_rules.decide()): "stop all" and "stop <machine>" on the running guess (Vosk's partial result) at
once. Everything else after a quiet: once the sound has stayed low for stream_rules.QUIET_S, the hub asks Vosk to
/flush (its final words for the audio so far, a few ms) and decides on those. Why not on the partial: it can lag the
speech by 0.4 s ("which machines" while "are online" is said), and acting on it gave wrong commands in the replay.
"Low" is below max(ABS_MIN_RMS, FLOOR_TIMES x the recording's quiet level), the quiet level being the 10th
percentile of its 20 ms loudness values so far, and never above LOUD_SHARE of its loud level (90th percentile).
"""
from __future__ import annotations

import array
import io
import json
import logging
import math
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import wave

from fleet.voice import contract as VC
from fleet.voice import stream_rules

log = logging.getLogger("fred-hub.voice-stream")

STREAM_URL = "http://127.0.0.1:8094"   # = fleet.voice.stt_stream_server.STREAM_URL (fred-stt-stream.service)
RATE = VC.STT_SAMPLE_RATE
MAX_PIECE_BYTES = 64 * 1024            # one request: 2 s of audio (the page sends about 0.1 s)
MAX_BYTES = int(VC.MAX_AUDIO_S * RATE) * 2     # one recording, the same cap as a whole clip (15 s)
SESSION_IDLE_S = 6.0                   # a recording without a piece for this long is dropped (page closed, network)
MAX_SESSIONS = 8
FEED_TIMEOUT_S = 1.0                   # longest wait for Vosk on one piece
DOWN_RETRY_S = 10.0                    # after a Vosk failure, new recordings skip it this long
MIN_WHISPER_S = 0.3                    # shorter recordings aren't worth whisper's 4 s
FRAME = RATE // 50                     # 20 ms, for loudness
ABS_MIN_RMS = 250                      # 16-bit units (-42 dB of full scale): never "speech" below this
FLOOR_TIMES = 2.0
LOUD_SHARE = 0.3                       # ... and never above this share of the recording's loud level
SID_RE = re.compile(r"[0-9a-f]{8,64}")


class VoskClient:
    """The hub's client for fleet/voice/stt_stream_server.py. Every call raises OSError or ValueError on failure."""

    def __init__(self, url: str = STREAM_URL, timeout: float = FEED_TIMEOUT_S):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 127.0.0.1: never a proxy

    def _post(self, path: str, sid: str, body: bytes = b"", check: bool = False) -> dict:
        req = urllib.request.Request(f"{self.url}{path}?sid={sid}{f'&check={int(check)}' if check else ''}", data=body,
                                     method="POST")
        req.add_header("Content-Type", "application/octet-stream")
        with self.opener.open(req, timeout=self.timeout) as resp:
            answer = json.loads(resp.read(65536))
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            raise ValueError("the recogniser refused the piece")
        return answer

    def feed(self, sid: str, pcm: bytes, check: bool = False) -> str:
        return str(self._post("/feed", sid, pcm, check).get("text") or "")

    def flush(self, sid: str) -> str:
        return str(self._post("/flush", sid).get("text") or "")

    def end(self, sid: str) -> str:
        return str(self._post("/end", sid).get("text") or "")

    def drop(self, sid: str) -> None:
        self._post("/drop", sid)


class Loudness:
    """Trailing quiet of a recording, from its 20 ms loudness values (see the module notes)."""

    def __init__(self):
        self.rms = []               # every 20 ms frame so far
        self.rest = b""             # bytes not yet a whole frame
        self.quiet_frames = 0       # low frames at the end

    def add(self, pcm: bytes) -> None:
        data = self.rest + pcm
        whole = len(data) // (2 * FRAME) * 2 * FRAME
        self.rest = data[whole:]
        samples = array.array("h")
        samples.frombytes(data[:whole])
        if sys.byteorder == "big":
            samples.byteswap()
        new = [math.sqrt(sum(x * x for x in samples[i:i + FRAME]) / FRAME) for i in range(0, len(samples), FRAME)]
        if not new:
            return
        self.rms += new
        low = self.threshold()
        for v in new:
            self.quiet_frames = self.quiet_frames + 1 if v < low else 0

    def threshold(self) -> float:
        """Below this a frame is "low". Never more than LOUD_SHARE of the loud level (the 90th percentile): a
        recording that starts in the middle of speech has no quiet level yet, and its speech must not count as
        quiet (a command would act before its last words)."""
        if not self.rms:
            return ABS_MIN_RMS
        ordered = sorted(self.rms)
        floor, loud = ordered[len(ordered) // 10], ordered[len(ordered) * 9 // 10]
        return max(ABS_MIN_RMS, min(FLOOR_TIMES * floor, LOUD_SHARE * loud))

    @property
    def quiet_s(self) -> float:
        return self.quiet_frames * FRAME / RATE


class Session:
    def __init__(self, sid, who, target, now, live):
        self.sid, self.who, self.target = sid, who, target
        self.seq = 0                    # the next piece expected
        self.pcm = bytearray()          # the whole recording, for whisper
        self.loud = Loudness()
        self.guess = ""                 # the running guess (sounds-like mapped)
        self.flushed = ""               # the guess at the last /flush: no second flush until it changes
        self.live = live                # Vosk in use for this recording
        self.last = now
        self.answer = None              # the final answer, once acted on, sent to whisper or cancelled
        self.prev = None                # the answer to the newest piece (for a repeated piece)
        self.lock = threading.Lock()

    @property
    def audio_s(self) -> float:
        return len(self.pcm) / (2 * RATE)

    def quiet_s(self) -> float:
        return self.loud.quiet_s


class VoiceStream:
    """Hub.voice_stream: the recordings in progress. piece() is the only entry (POST /api/voice/stream)."""

    def __init__(self, hub, client=None, clock=time.monotonic, decide=None):
        self.hub = hub                  # VoiceBridge is hub.voice, looked up on each call (tests swap it)
        self.client = client if client is not None else VoskClient()
        self.clock = clock
        self.decide = decide or stream_rules.decide
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()
        self.down_until = -math.inf
        self.said_down = False

    # ------------------------------------------------------------ Vosk, never allowed to block for long
    def _vosk(self, s, call, *args):
        """call(*args) on the client, or None when it fails: then this recording goes on without Vosk."""
        try:
            return call(*args)
        except Exception as e:  # noqa: BLE001  down, slow, or a bad answer: whisper covers it
            s.live = False
            with self.lock:
                self.down_until = self.clock() + DOWN_RETRY_S
                first, self.said_down = not self.said_down, True
            (log.warning if first else log.debug)(
                "voice stream: the streaming recogniser failed (%s); this recording goes to whisper", type(e).__name__)
            return None

    def _release(self, s):
        """The recording is over: its audio goes, and Vosk forgets it (best effort). The session stays here with its
        answer until it is reaped, so a piece sent again (its answer was lost on the way) gets the same answer and
        nothing is done twice."""
        s.pcm = bytearray()
        if s.live:
            s.live = False
            try:
                self.client.drop(s.sid)
            except Exception:  # noqa: BLE001  Vosk drops idle sessions itself
                pass

    def _drop(self, s):
        """Forget a session here and in Vosk."""
        with self.lock:
            if self.sessions.get(s.sid) is s:
                del self.sessions[s.sid]
        self._release(s)

    def _reap(self, now):
        with self.lock:
            old = [s for s in self.sessions.values() if now - s.last > SESSION_IDLE_S]
        for s in old:
            if s.answer is None:
                log.info("voice stream: a recording was dropped after %.0f s without audio", SESSION_IDLE_S)
            self._drop(s)

    # ------------------------------------------------------------ pieces in
    def piece(self, me, sid, seq, pcm, target=None, end=False, cancel=False, peek=False) -> dict:
        """One piece of a recording. Answers:
        {"ok": True, "state": "listening", "guess", "stream": bool}   keep sending (stream False: Vosk is off,
                                                                      the end goes to whisper)
        {"ok": bool, "state": "done", "by": "stream"|"whisper", "heard", "turn", "error"?}   acted on, or whisper's
                                                                      answer; stop sending
        {"ok": True, "state": "cancelled"}
        {"ok": False, "error"}                                        a bad request: the page falls back to
                                                                      sending the whole clip to /api/voice/audio
        peek: not a command at all, only a first look at a spoken question (first_look.py)."""
        if peek:
            return self.hub.voice.handsfree.first_look.piece(me, sid, pcm, end=end, cancel=cancel)
        now = self.clock()
        self._reap(now)
        who = self.hub.voice.key(me)
        if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
            return {"ok": False, "error": "Bad recording id."}
        try:
            seq = int(seq)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Bad piece number."}
        if not isinstance(pcm, (bytes, bytearray)) or len(pcm) > MAX_PIECE_BYTES:
            return {"ok": False, "error": "Bad piece."}
        target = target if target in VC.MACHINES else None
        with self.lock:
            s = self.sessions.get(sid)
            if s is None and seq == 0 and not cancel:
                mine = [x for x in self.sessions.values() if x.who == who]
                s = self.sessions[sid] = Session(sid, who, target, now, live=now >= self.down_until)
                if len(self.sessions) > MAX_SESSIONS:
                    mine.append(min(self.sessions.values(), key=lambda x: x.last))
            else:
                mine = []
        for old in mine:                # one recording per person (a new Talk press), at most MAX_SESSIONS in all
            self._drop(old)
        if s is None:
            return {"ok": True, "state": "cancelled"} if cancel else {"ok": False, "error": "That recording is gone."}
        if s.who != who:
            return {"ok": False, "error": "That recording is gone."}
        with s.lock:
            if seq == s.seq - 1 and (s.answer or s.prev) is not None:
                return s.answer or s.prev   # the page sent it again (its answer was lost): nothing is done twice
            if s.answer is not None or seq != s.seq:
                self._drop(s)
                return {"ok": False, "error": "A piece of the recording was lost."}
            s.seq += 1
            s.last = now
            s.target = target or s.target
            if cancel:
                s.answer = {"ok": True, "state": "cancelled"}
                self._release(s)
                return s.answer
            room = MAX_BYTES - len(s.pcm)
            if len(pcm) >= room:
                pcm, end = pcm[:room], True
            pcm = bytes(pcm[:len(pcm) // 2 * 2])
            s.pcm += pcm
            s.loud.add(pcm)
            d = None
            if s.live and pcm:
                guess = self._vosk(s, self.client.feed, sid, pcm)
                if guess is not None:
                    s.guess = stream_rules.map_heard(guess)
                    d = self.decide(s.guess, 0.0)          # only "stop all" and "stop <machine>" act without quiet
            if d is None and s.live and s.quiet_s() >= stream_rules.QUIET_S and s.guess != s.flushed:
                text = self._vosk(s, self.client.flush, sid)
                if text is None and s.guess:    # Vosk failed just now: a stop still acts on what was heard
                    d = self.decide(s.guess, s.quiet_s())
                    d = d if d is not None and d.why.startswith("stop") else None
                elif text is not None:
                    s.guess = s.flushed = stream_rules.map_heard(text)
                    d = self.decide(s.guess, s.quiet_s())
            if d is not None:
                return self._act(me, s, d)
            if end:
                return self._finish(me, s)
            s.prev = {"ok": True, "state": "listening", "guess": s.guess, "stream": s.live}
            return s.prev

    # ------------------------------------------------------------ the end of a recording
    def _act(self, me, s, d):
        """Under s.lock: the guess goes in as a heard line, with every rule VoiceBridge.say() applies."""
        log.info("voice stream: %s after %.2f s of audio (quiet %.2f s)", d.why, s.audio_s, s.quiet_s())
        r = self.hub.voice.say(me, d.text, "voice", s.target)
        s.answer = {"ok": bool(r.get("ok")), "state": "done", "by": "stream", "heard": d.text,
                    "turn": r.get("turn")}
        if not r.get("ok"):
            s.answer["error"] = r.get("error") or "That failed on the hub."
        self._release(s)
        return s.answer

    def _finish(self, me, s):
        """Under s.lock: the person stopped. A complete last guess is used; otherwise the recording goes to whisper."""
        if s.live:
            final = self._vosk(s, self.client.end, s.sid)
            s.live = False              # Vosk has forgotten this session either way
            if final is not None:
                s.guess = stream_rules.map_heard(final)
                d = self.decide(s.guess, s.quiet_s(), final=True)
                if d is not None:
                    return self._act(me, s, d)
        pcm = bytes(s.pcm)
        self._release(s)
        if len(pcm) < MIN_WHISPER_S * RATE * 2:
            s.answer = {"ok": False, "state": "done", "by": "whisper", "error": "I didn't hear anything."}
            return s.answer
        r = self.hub.voice.audio(me, _wav(pcm), s.target)
        s.answer = {"ok": bool(r.get("ok")), "state": "done", "by": "whisper", "heard": r.get("heard"),
                    "turn": r.get("turn")}
        if not r.get("ok"):
            s.answer["error"] = r.get("error") or "Couldn't transcribe that audio."
        return s.answer


def _wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()

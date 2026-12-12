"""Hands-free listening inside fred-doctor: lines that start with "doctor" (and stop lines) with no button press.

Off unless someone turns "Hands-free" on for the session; the hub turns it off after LISTEN_S. Speech to text is
Vosk (small English model, on the Pi's CPU, nothing leaves host-pi). The mic's gated pieces (the speaker is playing)
are never fed in, so a remote caller's voice cannot become a command. Only lines that begin with a wake word, and
the whole line "stop all machines", are sent to the hub (kiosk door, POST /api/doctor/heard); everything else said in the room is dropped
here. The hub decides what a line means (fleet/hub/doctor.py heard()).

Needs:  pip install vosk   and a model folder at FRED_VOSK_MODEL (default ~/.local/share/fred-doctor/vosk-model).
NOT yet tried with real voices in the room: see docs/design-memos/doctor-mode/REPORT.md.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import queue
import secrets
import threading
import urllib.request

from fleet.doctor import contract as D

log = logging.getLogger("fred-doctor")
MODEL_DIR = os.environ.get("FRED_VOSK_MODEL") or os.path.expanduser("~/.local/share/fred-doctor/vosk-model")
KEEP_S = D.NOTE_MAX_S            # sound kept for the line being said (a note keeps its sound)
_WAKE = sorted(D.WAKE_WORDS, key=len, reverse=True)


def wanted(text: str) -> bool:
    """Is this line for us: it starts with a wake word, or it is exactly "stop all machines"."""
    t = " ".join(text.lower().split())
    return t in D.ROOM_STOP_LINES or any(t == w or t.startswith(w + " ") for w in _WAKE)


def why_not() -> str | None:
    """Why hands-free can't be turned on here, without loading the speech model. None when it can."""
    if importlib.util.find_spec("vosk") is None:
        return "Hands-free needs the Vosk speech program, which is not installed on host-pi."
    if not os.path.isdir(MODEL_DIR):
        return f"Hands-free needs a speech model at {MODEL_DIR} on host-pi."
    return None


def vosk_recognizer():
    """-> an object with AcceptWaveform(bytes) -> bool and Result() -> JSON text. Raises with a plain reason."""
    try:
        import vosk
    except ImportError:
        raise RuntimeError("Vosk is not installed on host-pi (pip install vosk).") from None
    if not os.path.isdir(MODEL_DIR):
        raise RuntimeError(f"No speech model at {MODEL_DIR}.")
    vosk.SetLogLevel(-1)
    return vosk.KaldiRecognizer(vosk.Model(MODEL_DIR), D.SOUND_RATE)


class Listener:
    def __init__(self, svc, make_rec=vosk_recognizer, send=None):
        self.svc, self.make_rec = svc, make_rec
        self.send = send or self._post
        self.on = False
        self.q: queue.Queue = queue.Queue(maxsize=200)
        self.thread = None

    def start(self) -> str | None:
        """-> None when listening, else why not."""
        if self.on:
            return None
        try:
            rec = self.make_rec()
        except Exception as e:  # noqa: BLE001  shown to the person who pressed the switch
            return str(e)
        self.on = True
        while not self.q.empty():
            self.q.get_nowait()
        with self.svc.mic.lock:
            self.svc.mic.sinks.append(self._sound)
        self.thread = threading.Thread(target=self._run, args=(rec,), name="doctor-listen", daemon=True)
        self.thread.start()
        return None

    def stop(self) -> None:
        if not self.on:
            return
        self.on = False
        with self.svc.mic.lock:
            if self._sound in self.svc.mic.sinks:
                self.svc.mic.sinks.remove(self._sound)
        try:
            self.q.put_nowait(None)
        except queue.Full:
            pass

    def _sound(self, pcm, gated):
        try:
            self.q.put_nowait(None if not self.on else (b"\x00" * len(pcm) if gated else pcm))
        except queue.Full:
            pass                                    # the recogniser fell behind: drop sound, never block the mic

    def _run(self, rec):
        kept = bytearray()
        while self.on:
            pcm = self.q.get()
            if pcm is None:
                break
            kept += pcm
            del kept[:max(0, len(kept) - int(KEEP_S * D.SOUND_RATE) * 2)]
            try:
                final = rec.AcceptWaveform(pcm)
                text = (json.loads(rec.Result()).get("text") or "").strip() if final else ""
            except Exception:  # noqa: BLE001
                log.exception("listener failed")
                break
            if not final:
                continue
            sound, kept = bytes(kept), bytearray()
            if text and wanted(text):
                self._line(text, sound)
        self.on = False

    def _line(self, text, sound):
        note_file = None
        words = text.lower().split()
        if "note" in words[:4]:       # "doctor, note ...": keep how it was said
            name = f"{secrets.token_hex(6)}.wav"
            import io
            import wave
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(D.SOUND_RATE)
                w.writeframes(sound)
            if self.svc.store(name, buf.getvalue()).get("ok"):
                note_file = name
        try:
            self.send({"text": text, "note_file": note_file})
        except Exception as e:  # noqa: BLE001
            log.warning("could not tell the hub what was heard: %s", e)

    def _post(self, body):
        req = urllib.request.Request(self.svc.hub_url + "/api/doctor/heard", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "X-Fred": "1"})
        with urllib.request.urlopen(req, timeout=5) as r:
            r.read()

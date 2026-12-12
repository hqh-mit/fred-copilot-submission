"""FakeMedia: an in-memory fred-doctor for hub tests. Same methods as fleet/doctor/client.py MediaClient.

MediaClient's methods never raise on network trouble: they answer {"ok": False, "error": ...} (or None / (n, b"")).
    status() -> dict                               see contract "GET /status"
    open() -> dict ; close() -> dict
    frame(size="live") -> bytes | None
    sound(after: int, wait: float) -> (last_seq: int, pcm: bytes)
    speak(pcm: bytes) -> dict
    capture(id, kind, seconds=None, sound=True, at=None) -> dict
    stop_capture(id) -> dict                       a CaptureResult
    store(name, data: bytes) -> dict
    file(name, range_header=None) -> (status: int, headers: dict, body: bytes) | None
    delete(name) -> dict ; tone(name) -> dict ; listen(on: bool) -> dict
"""
from __future__ import annotations

import threading
import time

from fleet.doctor import contract as D

# A valid 16x9 JPEG (so pages and browsers can decode it).
TINY_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010200000100010000fffe000f4c61766336332e312e31303200ffdb0043000804040404040505050505050606"
    "060606060606060606060607070708080807070706060707080808080909090808080809090a0a0a0c0c0b0b0e0e0e111114ffc4004c0001"
    "0100000000000000000000000000000007010101000000000000000000000000000003041001000000000000000000000000000000001101"
    "00000000000000000000000000000000ffc00011080009001003012200021100031100ffda000c03010002110311003f009a8054efffd9")


def silent_pcm(seconds: float) -> bytes:
    return b"\x00\x00" * int(D.SOUND_RATE * seconds)


class FakeMedia:
    def __init__(self, clock=time.time, up=True):
        self.clock = clock
        self.up = up                    # False: every call answers like a service that is down
        self.lock = threading.Lock()
        self.calls: list[tuple] = []    # (method, args) in order, for assertions
        self.is_open = False
        self.recording: dict | None = None
        self.done: list[dict] = []
        self.files: dict[str, bytes] = {}
        self.trash: dict[str, bytes] = {}
        self.played: list[bytes] = []   # PCM given to speak()
        self.seq = 0
        self.pieces: list[tuple[int, bytes]] = []
        self.listening = False
        self.listen_why = None
        self.bytes_cap = D.CAP_BYTES
        self.temp_c = 50.0

    # helpers for tests ------------------------------------------------
    def mic(self, pcm: bytes = b"\x01\x00" * (D.PIECE_BYTES // 2)) -> int:
        """Pretend the mic produced one piece; returns its seq."""
        with self.lock:
            self.seq += 1
            self.pieces.append((self.seq, pcm))
            return self.seq

    def finish(self, ok=True, error=None) -> dict | None:
        """End the running video/audio capture as if its time ran out."""
        with self.lock:
            r = self.recording
            if not r:
                return None
            self.recording = None
            return self._finish(r, ok, error)

    def _finish(self, r, ok, error):
        dur = max(0.0, self.clock() - r["started"])
        name = f'{r["id"]}.{D.EXT[r["kind"]]}'
        body = b"\x00" * 1000 if ok else b""
        if ok:
            self.files[name] = body
        res = {"id": r["id"], "ok": ok, "file": name if ok else None, "bytes": len(body), "duration_s": round(dur, 2),
               "has_sound": r["kind"] == "audio" or r["sound"], "error": error}
        self.done.append(res)
        self.done = self.done[-20:]
        return res

    def _down(self):
        return {"ok": False, "error": "fred-doctor is not running."}

    # MediaClient ------------------------------------------------------
    def status(self) -> dict:
        self.calls.append(("status", ()))
        if not self.up:
            return self._down()
        with self.lock:
            return {"ok": True, "open": self.is_open, "camera": "on" if self.is_open else "off", "mic": self.is_open,
                    "speaker": True, "speaking": False,
                    "recording": dict(self.recording) if self.recording else None,
                    "done": [dict(d) for d in self.done], "bytes_used": sum(len(b) for b in self.files.values()),
                    "bytes_cap": self.bytes_cap, "temp_c": self.temp_c, "listen": self.listening, "listen_why": self.listen_why, "error": None,
                    "fake": True}

    def open(self) -> dict:
        self.calls.append(("open", ()))
        if not self.up:
            return self._down()
        self.is_open = True
        return {"ok": True}

    def close(self) -> dict:
        self.calls.append(("close", ()))
        if not self.up:
            return self._down()
        with self.lock:
            if self.recording:
                r, self.recording = self.recording, None
                self._finish(r, True, None)
        self.is_open = False
        return {"ok": True}

    def frame(self, size="live"):
        self.calls.append(("frame", (size,)))
        return TINY_JPEG if (self.up and self.is_open) else None

    def sound(self, after: int, wait: float = D.SOUND_WAIT_S):
        self.calls.append(("sound", (after,)))
        if not self.up:
            return after, b""
        with self.lock:
            new = [(s, p) for s, p in self.pieces if s > after]
        if not new:
            return after, b""
        return new[-1][0], b"".join(p for _, p in new)

    def speak(self, pcm: bytes) -> dict:
        self.calls.append(("speak", (len(pcm),)))
        if not self.up:
            return self._down()
        self.played.append(pcm)
        return {"ok": True, "playing_s": len(pcm) / 2 / D.SOUND_RATE}

    def capture(self, id, kind, seconds=None, sound=True, at=None) -> dict:
        self.calls.append(("capture", (id, kind, seconds, sound, at)))
        if not self.up:
            return self._down()
        if not self.is_open:
            return {"ok": False, "error": "The camera is off."}
        with self.lock:
            if kind == "photo":
                name = f"{id}.jpg"
                self.files[name] = TINY_JPEG
                return {"ok": True, "file": name, "bytes": len(TINY_JPEG)}
            if self.recording:
                return {"ok": False, "error": "Already recording."}
            self.recording = {"id": id, "kind": kind, "started": self.clock(),
                              "max_s": min(seconds or D.MAX_CLIP_S, D.MAX_CLIP_S), "sound": sound}
            return {"ok": True, "started": self.recording["started"]}

    def stop_capture(self, id) -> dict:
        self.calls.append(("stop_capture", (id,)))
        if not self.up:
            return self._down()
        with self.lock:
            r = self.recording
            if not r or r["id"] != id:
                return {"id": id, "ok": False, "file": None, "bytes": 0, "duration_s": 0, "has_sound": False,
                        "error": "Not recording that."}
            self.recording = None
            return self._finish(r, True, None)

    def store(self, name, data: bytes) -> dict:
        self.calls.append(("store", (name, len(data))))
        if not self.up:
            return self._down()
        self.files[name] = bytes(data)
        return {"ok": True, "bytes": len(data)}

    def file(self, name, range_header=None):
        self.calls.append(("file", (name, range_header)))
        if not self.up or name not in self.files:
            return None
        body = self.files[name]
        ctype = D.MIME.get(name.rsplit(".", 1)[-1], "application/octet-stream")
        return 200, {"Content-Type": ctype, "Accept-Ranges": "bytes"}, body

    def delete(self, name) -> dict:
        self.calls.append(("delete", (name,)))
        if not self.up:
            return self._down()
        if name in self.files:
            self.trash[name] = self.files.pop(name)
        return {"ok": True}

    def tone(self, name) -> dict:
        self.calls.append(("tone", (name,)))
        return {"ok": True} if self.up else self._down()

    def volume(self, step) -> dict:
        self.calls.append(("volume", (step,)))
        if not self.up:
            return self._down()
        self.percent = max(10, min(100, getattr(self, "percent", 80) + 10 * step))
        return {"ok": True, "percent": self.percent}

    def listen(self, on: bool) -> dict:
        self.calls.append(("listen", (on,)))
        if not self.up:
            return self._down()
        self.listening = bool(on)
        return {"ok": True, "listen": self.listening}

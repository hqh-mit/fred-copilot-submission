"""The device ends of fred-doctor: camera frames, mic pieces, speaker, tones. Real devices or generated ones (--fake).

Nothing here knows about HTTP or files. fleet/doctor/media.py owns one Camera, one Mic and one Speaker.
"""
from __future__ import annotations

import collections
import io
import logging
import math
import os
import shutil
import struct
import subprocess
import threading
import time

from fleet.doctor import contract as D

log = logging.getLogger("fred-doctor")
SOI, EOI = b"\xff\xd8", b"\xff\xd9"
MAX_JPEG = 8 * 1024 * 1024


def find_ffmpeg() -> str | None:
    p = os.environ.get("FRED_FFMPEG") or shutil.which("ffmpeg")
    if p:
        return p
    try:                                    # a dev machine without ffmpeg: the pip package carries one
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return None


def _jpeg_end(buf: bytearray) -> int:
    """buf starts with SOI. -> length of that picture, 0 = not all here yet, -1 = not a picture.
    The header blocks are stepped over by their stated lengths (one may hold a thumbnail with its own end mark);
    after the picture data starts (marker DA), the first end mark is the real one."""
    i = 2
    while i + 4 <= len(buf):
        if buf[i] != 0xFF:
            return -1
        marker = buf[i + 1]
        if marker == 0xFF:                  # a filler byte
            i += 1
            continue
        i += 2 + int.from_bytes(buf[i + 2:i + 4], "big")
        if marker == 0xDA:
            e = buf.find(EOI, i)
            return e + 2 if e >= 0 else 0
    return 0


def split_jpegs(buf: bytearray) -> list[bytes]:
    """Take whole JPEG pictures off the front of a stream buffer. Webcams put junk bytes between pictures, so each
    picture is cut at its own end mark and never by looking for the next one touching it."""
    out = []
    while True:
        a = buf.find(SOI)
        if a < 0:
            del buf[:max(0, len(buf) - 1)]
            return out
        del buf[:a]
        n = _jpeg_end(buf)
        if n == 0 and len(buf) <= MAX_JPEG:
            return out
        if n <= 0:                          # damaged, or impossibly long: look for the next picture
            del buf[:2]
            continue
        out.append(bytes(buf[:n]))
        del buf[:n]


def shrink(jpeg: bytes, size) -> bytes:
    """A smaller JPEG for the live picture. Needs Pillow; without it the full frame is sent."""
    try:
        from PIL import Image
    except ImportError:
        return jpeg
    try:
        im = Image.open(io.BytesIO(jpeg))
        im.draft("RGB", size)               # decode at half or quarter size straight away: cheap
        im = im.resize(size) if im.size != tuple(size) else im
        out = io.BytesIO()
        im.save(out, "JPEG", quality=70)
        return out.getvalue()
    except Exception:  # noqa: BLE001  a damaged frame
        return jpeg


class Camera:
    """One ffmpeg reads the webcam's MJPEG and copies it; this thread cuts it into frames.
    newest: the last frame. ring: one frame per 0.5 s for the last RING_S (for "when the command began").
    sinks: callables given every frame (a recording)."""

    def __init__(self, ffmpeg, device="/dev/video0", fake=False, size=D.CAMERA_SIZE, fps=D.CAMERA_FPS):
        self.ffmpeg, self.device, self.fake, self.size, self.fps = ffmpeg, device, fake, size, fps
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.newest: tuple[float, bytes] | None = None
        self.ring = collections.deque()
        self.sinks: list = []
        self.proc = None
        self.state = "off"
        self.error = None
        self.frames = 0
        self._want = False
        self._small: tuple[float, bytes] | None = None

    def _cmd(self, in_fps):
        w, h = self.size
        if self.fake:
            return [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-re", "-f", "lavfi", "-i",
                    f"testsrc2=size={w}x{h}:rate={self.fps}", "-c:v", "mjpeg", "-q:v", "6", "-f", "mjpeg", "-"]
        return [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", f"{w}x{h}", "-framerate", str(in_fps), "-i", self.device,
                "-c:v", "copy", "-f", "mjpeg", "-"]

    def start(self) -> None:
        with self.lock:
            if self._want:
                return
            self._want, self.state, self.error = True, "starting", None
        threading.Thread(target=self._run, name="doctor-camera", daemon=True).start()

    def stop(self) -> None:
        with self.lock:
            self._want = False
            p = self.proc
        if p:
            p.terminate()

    def _run(self):
        tries = 0
        while True:
            with self.lock:
                if not self._want:
                    break
            in_fps = 30                      # the webcam only offers 30 fps; every second frame is kept
            try:
                p = subprocess.Popen(self._cmd(in_fps), stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            except OSError as e:
                with self.lock:
                    self.state, self.error = "error", f"ffmpeg did not start: {e}"
                return
            with self.lock:
                self.proc = p
            keep_every = 1 if self.fake else max(1, round(in_fps / self.fps))
            buf, n = bytearray(), 0
            while True:
                chunk = p.stdout.read(65536)
                if not chunk:
                    break
                buf += chunk
                for jpg in split_jpegs(buf):
                    n += 1
                    if n % keep_every == 0:
                        self._frame(jpg)
            err = (p.stderr.read() or b"").decode(errors="replace").strip()[-300:]
            p.wait()
            p.stdout.close()
            p.stderr.close()
            with self.lock:
                self.proc = None
                if not self._want:
                    break
                tries += 1
                self.state = "error"
                self.error = err or "The camera stopped."
            log.warning("camera stopped: %s", err)
            if tries >= 5:
                return
            time.sleep(1.0)
        with self.lock:
            self.state, self.newest, self._small = "off", None, None
            self.ring.clear()

    def _frame(self, jpg: bytes) -> None:
        now = time.time()
        with self.cond:
            self.newest = (now, jpg)
            self.frames += 1
            self.state, self.error = "on", None
            if not self.ring or now - self.ring[-1][0] >= 0.5:
                self.ring.append((now, jpg))
                while self.ring and now - self.ring[0][0] > D.RING_S:
                    self.ring.popleft()
            sinks = list(self.sinks)
            self.cond.notify_all()
        for s in sinks:
            try:
                s(now, jpg)
            except Exception:  # noqa: BLE001  one broken recording must not stop the camera
                log.exception("frame sink failed")

    def wait_frame(self, timeout=4.0):
        with self.cond:
            self.cond.wait_for(lambda: self.newest is not None or self.state in ("error", "off"), timeout)
            return self.newest

    def frame_at(self, at: float | None):
        """The kept frame nearest to time `at` (None = the newest)."""
        f = self.wait_frame()
        if f is None:
            return None
        with self.lock:
            if at is None or not self.ring:
                return self.newest
            return min([*self.ring, self.newest], key=lambda x: abs(x[0] - at))

    def small(self) -> bytes | None:
        """The live picture: the newest frame at LIVE_SIZE, made at most once per frame."""
        with self.lock:
            f, s = self.newest, self._small
        if f is None:
            return None
        if s and s[0] == f[0]:
            return s[1]
        jpg = shrink(f[1], D.LIVE_SIZE)
        with self.lock:
            self._small = (f[0], jpg)
        return jpg


class Mic:
    """16 kHz mono pieces of PIECE_S, numbered. `gate()` says whether the speaker is (or just was) playing: gated
    pieces are kept out of what callers and the listener get, so the caller's own voice never comes back or becomes
    a command. Recordings get every piece."""

    def __init__(self, gate, fake=False, cmd=None):
        self.gate, self.fake = gate, fake
        self.cmd = cmd or ["pw-record", "--rate", str(D.SOUND_RATE), "--channels", "1", "--format", "s16",
                           "--latency", "50ms", "--raw", "-"]
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.seq = 0
        self.pieces = collections.deque()          # (seq, pcm, gated)
        self.sinks: list = []                      # callables given (pcm, gated)
        self.proc = None
        self.on = False
        self.error = None
        self._want = False

    def start(self) -> None:
        with self.lock:
            if self._want:
                return
            self._want, self.error = True, None
        threading.Thread(target=self._run, name="doctor-mic", daemon=True).start()

    def stop(self) -> None:
        with self.lock:
            self._want = False
            p = self.proc
        if p:
            p.terminate()

    def _run(self):
        if self.fake:
            return self._run_fake()
        try:
            p = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        except OSError as e:
            with self.lock:
                self.error, self._want = f"The mic did not start: {e}", False
            return
        with self.lock:
            self.proc, self.on = p, True
        buf = bytearray()
        while True:
            chunk = p.stdout.read(D.PIECE_BYTES)
            if not chunk:
                break
            buf += chunk
            while len(buf) >= D.PIECE_BYTES:
                self._piece(bytes(buf[:D.PIECE_BYTES]))
                del buf[:D.PIECE_BYTES]
        err = (p.stderr.read() or b"").decode(errors="replace").strip()[-200:]
        p.wait()
        p.stdout.close()
        p.stderr.close()
        with self.lock:
            self.proc, self.on = None, False
            if self._want:
                self.error, self._want = err or "The mic stopped.", False

    def _run_fake(self):
        with self.lock:
            self.on = True
        n, t0, k = int(D.SOUND_RATE * D.PIECE_S), time.time(), 0
        while True:
            with self.lock:
                if not self._want:
                    self.on = False
                    return
            # a quiet 220 Hz hum, so a recording isn't silence
            pcm = struct.pack(f"<{n}h", *(int(1500 * math.sin(2 * math.pi * 220 * (k * n + i) / D.SOUND_RATE))
                                           for i in range(n)))
            self._piece(pcm)
            k += 1
            time.sleep(max(0.0, t0 + k * D.PIECE_S - time.time()))

    def _piece(self, pcm: bytes) -> None:
        gated = bool(self.gate())
        with self.cond:
            self.seq += 1
            self.pieces.append((self.seq, pcm, gated))
            while len(self.pieces) > D.SOUND_KEEP_S / D.PIECE_S:
                self.pieces.popleft()
            sinks = list(self.sinks)
            self.cond.notify_all()
        for s in sinks:
            try:
                s(pcm, gated)
            except Exception:  # noqa: BLE001
                log.exception("sound sink failed")

    def after(self, seq: int, wait: float) -> tuple[int, bytes]:
        """Ungated sound after piece `seq`, waiting up to `wait` s for something new. -> (last seq seen, pcm)."""
        with self.cond:
            if seq > self.seq or seq < 0:
                seq = self.seq                          # a caller from before a restart starts from now
            self.cond.wait_for(lambda: self.seq > seq, max(0.0, min(wait, 5.0)))
            new = [(s, p, g) for s, p, g in self.pieces if s > seq]
            last = self.seq if self.seq > seq else seq
        return last, b"".join(p for _, p, g in new if not g)


class Speaker:
    """PCM out. Keeps track of when the sound it was given will have finished: the mic gate asks `gated()`."""

    def __init__(self, fake=False, cmd=None):
        self.fake = fake
        self.cmd = cmd or ["pw-play", "--rate", str(D.SOUND_RATE), "--channels", "1", "--format", "s16",
                           "--latency", "50ms", "--raw", "-"]
        self.lock = threading.Lock()
        self.proc = None
        self.play_end = 0.0
        self.error = None
        self.played = 0                      # bytes ever given (tests)

    def _ensure(self):
        if self.fake:
            return True
        if self.proc and self.proc.poll() is None:
            return True
        try:
            self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            self.error = None
            return True
        except OSError as e:
            self.error = f"The speaker did not start: {e}"
            return False

    def play(self, pcm: bytes) -> float:
        """Queue PCM; -> seconds until all sound given so far has played (0 if the speaker is broken)."""
        with self.lock:
            if not self._ensure():
                return 0.0
            if not self.fake:
                try:
                    self.proc.stdin.write(pcm)
                except OSError as e:
                    self.error, self.proc = f"The speaker stopped: {e}", None
                    return 0.0
            now = time.time()
            self.play_end = max(self.play_end, now) + len(pcm) / 2 / D.SOUND_RATE
            self.played += len(pcm)
            return self.play_end - now

    def speaking(self) -> bool:
        return time.time() < self.play_end

    def gated(self) -> bool:
        return time.time() < self.play_end + D.GATE_TAIL_S

    def stop(self) -> None:
        with self.lock:
            p, self.proc = self.proc, None
        if p:
            try:
                p.stdin.close()
            except OSError:
                pass
            p.terminate()


def tone(name: str) -> bytes:
    """Short sounds the room hears, as PCM: (frequency Hz, seconds) steps."""
    steps = {"chime": [(660, 0.12), (880, 0.18)], "shutter": [(1400, 0.05), (0, 0.03), (1000, 0.05)],
             "start": [(520, 0.1), (780, 0.14)], "stop": [(780, 0.1), (520, 0.14)],
             "warn": [(900, 0.1), (0, 0.08), (900, 0.1), (0, 0.08), (900, 0.1)], "buzz": [(180, 0.3)]}.get(name)
    if not steps:
        return b""
    out = []
    for f, secs in steps:
        n = int(D.SOUND_RATE * secs)
        for i in range(n):
            fade = min(1.0, i / 80, (n - i) / 80)
            out.append(int(9000 * fade * math.sin(2 * math.pi * f * i / D.SOUND_RATE)) if f else 0)
    return struct.pack(f"<{len(out)}h", *out)


def cpu_temp() -> float | None:
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None

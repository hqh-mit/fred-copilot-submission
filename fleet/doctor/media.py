"""fred-doctor: the one program on host-pi that opens the webcam, the mic and the speaker (Doctor mode).

Runs as host-user (it needs that login's PipeWire), listens on 127.0.0.1 only. The hub is its only caller
(fleet/doctor/client.py). HTTP API: see fleet/doctor/contract.py. It never touches a FrED: no GPIO, no MQTT.

    python3 -m fleet.doctor.media                 # real devices
    python3 -m fleet.doctor.media --fake --port 18693 --dir /tmp/x     # test picture + hum, no devices
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import re
import subprocess
import threading
import time
import urllib.parse
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fleet.doctor import contract as D
from fleet.doctor import listen as L
from fleet.doctor import pipes, volume

log = logging.getLogger("fred-doctor")
_ID = re.compile(D.ID_RE)
_FILE = re.compile(r"^[0-9a-f]{12}\.(?:jpg|mp4|wav)$")
SPEAK_MAX = 2_000_000            # bytes per POST /speak (about a minute)


def write_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(D.SOUND_RATE)
        w.writeframes(pcm)


class Recording:
    """One video or audio capture in progress. Video: frames go to an encoder ffmpeg through a small queue (a slow
    encoder drops frames, never stalls the camera); sound is kept as PCM and joined on at the end."""

    def __init__(self, svc: "Media", id: str, kind: str, max_s: float, sound: bool, timed: bool):
        self.svc, self.id, self.kind, self.max_s, self.sound, self.timed = svc, id, kind, max_s, sound, timed
        self.started = time.time()
        self.pcm = bytearray()
        self.q: queue.Queue = queue.Queue(maxsize=30)
        self.proc = None
        self.dropped = 0
        self.tmp_v = svc.dir / f".{id}.v.mp4"
        self.tmp_a = svc.dir / f".{id}.a.wav"
        self.done = threading.Event()
        self.result: dict | None = None
        self._end = threading.Lock()

    def start(self) -> str | None:
        if self.kind == "video":
            hot = (pipes.cpu_temp() or 0) >= D.HOT_C
            cmd = [self.svc.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-use_wallclock_as_timestamps", "1",
                   "-f", "mjpeg", "-i", "pipe:0", *(["-vf", f"scale=-2:{D.HOT_SIZE[1]}"] if hot else []),
                   "-r", str(D.CAMERA_FPS), *self.svc.encoder_args(), "-an", str(self.tmp_v)]
            try:
                self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            except OSError as e:
                return f"The video encoder did not start: {e}"
            threading.Thread(target=self._feed, name="doctor-rec", daemon=True).start()
            with self.svc.camera.lock:
                self.svc.camera.sinks.append(self._frame)
        if self.kind == "audio" or self.sound:
            with self.svc.mic.lock:
                self.svc.mic.sinks.append(self._sound)
        threading.Thread(target=self._clock, name="doctor-rec-clock", daemon=True).start()
        return None

    def _frame(self, _ts, jpg):
        try:
            self.q.put_nowait(jpg)
        except queue.Full:
            self.dropped += 1

    def _sound(self, pcm, _gated):
        self.pcm += pcm                     # a recording keeps everything the room heard, the caller's voice too

    def _feed(self):
        while True:
            jpg = self.q.get()
            if jpg is None:
                break
            try:
                self.proc.stdin.write(jpg)
            except OSError:
                break
        try:
            self.proc.stdin.close()
        except OSError:
            pass

    def _clock(self):
        warn_at = self.max_s - D.WARN_BEFORE_S
        warned = self.timed or warn_at <= 0          # only a start/stop clip that runs into the limit is warned
        while not self.done.wait(0.1):
            age = time.time() - self.started
            if not warned and age >= warn_at:
                warned = True
                self.svc.tone("warn")
            if age >= self.max_s:
                self.svc.end_recording(self)
                return

    def finish(self) -> dict:
        """Stop, write the file, -> CaptureResult. Safe to call twice."""
        with self._end:
            if self.result is None:
                self.result = self._finish()
                self.done.set()
            return self.result

    def _finish(self) -> dict:
        svc, dur = self.svc, round(time.time() - self.started, 2)
        with svc.camera.lock:
            if self._frame in svc.camera.sinks:
                svc.camera.sinks.remove(self._frame)
        with svc.mic.lock:
            if self._sound in svc.mic.sinks:
                svc.mic.sinks.remove(self._sound)
        has_sound = bool(self.pcm) and (self.kind == "audio" or self.sound)
        name = f"{self.id}.{D.EXT[self.kind]}"
        out, err = svc.dir / name, None
        try:
            if self.kind == "audio":
                if not self.pcm:
                    err = "The mic gave no sound."
                else:
                    write_wav(out, bytes(self.pcm))
            else:
                err = self._finish_video(out, has_sound)
        except OSError as e:
            err = f"Could not write the file: {e}"
        for p in (self.tmp_v, self.tmp_a):
            p.unlink(missing_ok=True)
        ok = err is None and out.exists() and out.stat().st_size > 0
        if not ok:
            out.unlink(missing_ok=True)
            err = err or "The recording came out empty."
        svc.used_changed()
        return {"id": self.id, "ok": ok, "file": name if ok else None, "bytes": out.stat().st_size if ok else 0,
                "duration_s": dur, "has_sound": has_sound if ok else False, "error": err}

    def _finish_video(self, out: Path, has_sound: bool) -> str | None:
        self.q.put(None)
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return "The video encoder did not finish."
        enc_err = (self.proc.stderr.read() or b"").decode(errors="replace").strip()[-200:]
        self.proc.stderr.close()
        if self.proc.returncode != 0 or not self.tmp_v.exists() or self.tmp_v.stat().st_size == 0:
            return "The video encoder failed: " + enc_err
        base = [self.svc.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(self.tmp_v)]
        if has_sound:
            write_wav(self.tmp_a, bytes(self.pcm))
            cmd = [*base, "-i", str(self.tmp_a), "-c:v", "copy", "-c:a", "aac", "-b:a", "64k", "-shortest"]
        else:
            cmd = [*base, "-c", "copy"]
        r = subprocess.run([*cmd, "-movflags", "+faststart", str(out)], capture_output=True, timeout=60)
        if r.returncode != 0:
            return "Joining picture and sound failed: " + r.stderr.decode(errors="replace").strip()[-200:]
        return None


class Media:
    def __init__(self, data_dir, fake=False, ffmpeg=None, cap=D.CAP_BYTES, close_after=D.CLOSE_AFTER_S,
                 device="/dev/video0", hub_url=D.HUB_KIOSK_URL):
        self.dir = Path(data_dir)
        self.trash = self.dir / "trash"
        self.trash.mkdir(parents=True, exist_ok=True)
        self.fake, self.cap, self.close_after, self.hub_url = fake, cap, close_after, hub_url
        self.ffmpeg = ffmpeg or pipes.find_ffmpeg()
        self.speaker = pipes.Speaker(fake=fake)
        self.mic = pipes.Mic(self.speaker.gated, fake=fake)
        self.camera = pipes.Camera(self.ffmpeg, device=device, fake=fake)
        self.lock = threading.RLock()
        self.is_open = False
        self.rec: Recording | None = None
        self.done: list[dict] = []
        self.listener = None
        self.listen_why = L.why_not()               # said on the page instead of a switch that would fail
        self._close_timer = None
        self._used: tuple[float, int] | None = None
        self._enc = None
        for p in self.dir.glob(".*.mp4"):           # half-made files from a crash
            p.unlink(missing_ok=True)
        for p in self.dir.glob(".*.wav"):
            p.unlink(missing_ok=True)
        self.purge_trash()

    # -- helpers ---------------------------------------------------------
    def encoder_args(self) -> list[str]:
        """The Pi's hardware H.264 encoder when it is there, else libx264."""
        if self._enc is None:
            want = os.environ.get("FRED_DOCTOR_ENCODER")
            if not want:
                want = "libx264"
                if os.path.exists("/dev/video11"):
                    try:
                        r = subprocess.run([self.ffmpeg, "-hide_banner", "-encoders"], capture_output=True, timeout=10)
                        if b"h264_v4l2m2m" in r.stdout:
                            want = "h264_v4l2m2m"
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            extra = ["-preset", "veryfast"] if want == "libx264" else []
            self._enc = ["-c:v", want, *extra, "-b:v", D.VIDEO_BITRATE, "-pix_fmt", "yuv420p"]
        return self._enc

    def used(self) -> int:
        with self.lock:
            if self._used and time.time() - self._used[0] < 5:
                return self._used[1]
        n = 0
        for p in (*self.dir.iterdir(), *self.trash.iterdir()):
            try:
                if p.is_file():
                    n += p.stat().st_size
            except OSError:
                pass
        with self.lock:
            self._used = (time.time(), n)
        return n

    def used_changed(self) -> None:
        with self.lock:
            self._used = None

    def purge_trash(self) -> None:
        old = time.time() - D.TRASH_DAYS * 86400
        for p in self.trash.iterdir():
            try:
                if p.stat().st_mtime < old:
                    p.unlink()
            except OSError:
                pass

    def path(self, name: str) -> Path | None:
        return self.dir / name if _FILE.match(name or "") else None

    # -- the API ---------------------------------------------------------
    def status(self) -> dict:
        with self.lock:
            r = self.rec
            rec = ({"id": r.id, "kind": r.kind, "started": r.started, "max_s": r.max_s, "sound": r.sound}
                   if r and r.result is None else None)
            done = [dict(d) for d in self.done]
            is_open = self.is_open
        cam = self.camera
        return {"ok": True, "open": is_open, "camera": cam.state, "mic": self.mic.on,
                "speaker": self.speaker.error is None, "speaking": self.speaker.speaking(), "recording": rec,
                "done": done, "bytes_used": self.used(), "bytes_cap": self.cap, "temp_c": pipes.cpu_temp(),
                "listen": bool(self.listener and self.listener.on), "listen_why": self.listen_why,
                "error": cam.error or self.mic.error or self.speaker.error, "fake": self.fake,
                "played_bytes": self.speaker.played}

    def open(self) -> dict:
        if not self.ffmpeg:
            return {"ok": False, "error": "ffmpeg is not installed on host-pi."}
        with self.lock:
            if self._close_timer:
                self._close_timer.cancel()
                self._close_timer = None
            self.is_open = True
        self.camera.start()
        self.mic.start()
        return {"ok": True}

    def close(self) -> dict:
        with self.lock:
            r = self.rec
            self.is_open = False
        if r:
            self.end_recording(r)
        self.listen(False)
        with self.lock:
            if self._close_timer:
                self._close_timer.cancel()
            self._close_timer = threading.Timer(self.close_after, self._really_close)
            self._close_timer.daemon = True
            self._close_timer.start()
        return {"ok": True}

    def _really_close(self):
        with self.lock:
            if self.is_open:
                return
        self.camera.stop()
        self.mic.stop()

    def frame(self, size: str) -> bytes | None:
        if not self.is_open:
            return None
        if size == "full":
            f = self.camera.wait_frame(2.0)
            return f[1] if f else None
        self.camera.wait_frame(2.0)
        return self.camera.small()

    def speak(self, pcm: bytes) -> dict:
        if len(pcm) % 2:
            pcm = pcm[:-1]
        secs = self.speaker.play(pcm)
        if not secs and pcm:
            return {"ok": False, "error": self.speaker.error or "The speaker is not working."}
        return {"ok": True, "playing_s": round(secs, 2)}

    def tone(self, name: str) -> dict:
        pcm = pipes.tone(name)
        if not pcm:
            return {"ok": False, "error": "No such tone."}
        self.speaker.play(pcm)
        return {"ok": True}

    def capture(self, id, kind, seconds=None, sound=True, at=None) -> dict:
        if not _ID.match(str(id or "")) or kind not in ("photo", "video", "audio"):
            return {"ok": False, "error": "Bad capture request."}
        if not self.is_open:
            return {"ok": False, "error": "The camera is off."}
        if self.used() >= self.cap:
            return {"ok": False, "error": "Storage is full."}
        if kind == "photo":
            f = self.camera.frame_at(float(at) if at else None)
            if not f:
                return {"ok": False, "error": self.camera.error or "The camera gave no picture."}
            name = f"{id}.jpg"
            try:
                (self.dir / name).write_bytes(f[1])
            except OSError as e:
                return {"ok": False, "error": f"Could not write the file: {e}"}
            self.used_changed()
            return {"ok": True, "file": name, "bytes": len(f[1])}
        if kind == "video" and not self.camera.wait_frame(4.0):
            return {"ok": False, "error": self.camera.error or "The camera gave no picture."}
        try:
            secs = float(seconds) if seconds else None
        except (TypeError, ValueError):
            secs = None
        with self.lock:
            if self.rec and self.rec.result is None:
                return {"ok": False, "error": "Already recording."}
            r = Recording(self, id, kind, min(secs or D.MAX_CLIP_S, D.MAX_CLIP_S), bool(sound), timed=bool(secs))
            err = r.start()
            if err:
                return {"ok": False, "error": err}
            self.rec = r
        return {"ok": True, "started": r.started}

    def end_recording(self, r: Recording) -> dict:
        res = r.finish()
        with self.lock:
            if self.rec is r:
                self.rec = None
            if not any(d is res for d in self.done):
                self.done.append(res)
                self.done = self.done[-20:]
        return res

    def stop_capture(self, id) -> dict:
        with self.lock:
            r = self.rec
        if not r or r.id != id:
            for d in reversed(self.done):           # it ended by itself a moment ago: give that result
                if d["id"] == id:
                    return d
            return {"id": id, "ok": False, "file": None, "bytes": 0, "duration_s": 0, "has_sound": False,
                    "error": "Not recording that."}
        return self.end_recording(r)

    def store(self, name: str, data: bytes) -> dict:
        p = self.path(name)
        if not p or not name.endswith(".wav"):
            return {"ok": False, "error": "Bad file name."}
        if len(data) > D.NOTE_MAX_BYTES + 4096:
            return {"ok": False, "error": "That note is too long."}
        if self.used() >= self.cap:
            return {"ok": False, "error": "Storage is full."}
        try:
            p.write_bytes(data)
        except OSError as e:
            return {"ok": False, "error": f"Could not write the file: {e}"}
        self.used_changed()
        return {"ok": True, "bytes": len(data)}

    def delete(self, name: str) -> dict:
        p = self.path(name)
        if not p:
            return {"ok": False, "error": "Bad file name."}
        self.purge_trash()
        try:
            if p.exists():
                dest = self.trash / name
                p.replace(dest)
                os.utime(dest, None)                # the 7 days count from now
        except OSError as e:
            return {"ok": False, "error": f"Could not move the file: {e}"}
        self.used_changed()
        return {"ok": True}

    def volume(self, step) -> dict:
        if self.fake:                       # practice: no sound system, so keep a pretend level
            self._volume = max(10, min(100, getattr(self, "_volume", 80) + 10 * (step if step in (1, -1) else 0)))
            return {"ok": True, "percent": self._volume}
        return volume.change(step if step in (1, -1) else 0)

    def listen(self, on: bool) -> dict:
        if not on:
            if self.listener:
                self.listener.stop()
            return {"ok": True, "listen": False}
        if not self.is_open:
            return {"ok": False, "listen": False, "error": "The camera is off."}
        if not self.listener:
            self.listener = L.Listener(self)
        err = self.listener.start()
        return {"ok": not err, "listen": not err, **({"error": err} if err else {})}

    def shutdown(self) -> None:
        with self.lock:
            r = self.rec
        if r:
            self.end_recording(r)
        if self.listener:
            self.listener.stop()
        self.camera.stop()
        self.mic.stop()
        self.speaker.stop()


def byte_range(header: str | None, size: int):
    """'bytes=a-b' -> (start, end inclusive), None for no/unknown header, False when it cannot be met."""
    m = re.match(r"^bytes=(\d*)-(\d*)$", (header or "").strip())
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if not m.group(1):                               # the last n bytes
        n = int(m.group(2))
        return (max(0, size - n), size - 1) if n and size else False
    a = int(m.group(1))
    b = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    return (a, b) if a <= b and a < size else False


def make_handler(svc: Media):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def _send(self, code, body: bytes, ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode())

        def _body(self, limit):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > limit:
                self.close_connection = True
                self._json({"ok": False, "error": "Too big."}, 413)
                return None
            return self.rfile.read(n) if n else b""

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            q = urllib.parse.parse_qs(u.query)
            try:
                if u.path == "/status":
                    return self._json(svc.status())
                if u.path == "/frame":
                    jpg = svc.frame((q.get("size") or ["live"])[0])
                    if not jpg:
                        return self._json({"ok": False, "error": "The camera is off."}, 404)
                    return self._send(200, jpg, "image/jpeg")
                if u.path == "/sound":
                    after = int((q.get("after") or ["0"])[0])
                    wait = float((q.get("wait") or [str(D.SOUND_WAIT_S)])[0])
                    seq, pcm = svc.mic.after(after, wait)
                    return self._send(200, pcm, "audio/L16", {"X-Seq": str(seq), "X-Rate": str(D.SOUND_RATE)})
                if u.path.startswith("/files/"):
                    return self._file(urllib.parse.unquote(u.path[7:]))
            except (ValueError, BrokenPipeError, ConnectionResetError):
                return self._json({"ok": False, "error": "Bad request."}, 400)
            self._json({"ok": False, "error": "Not found."}, 404)

        def _file(self, name):
            p = svc.path(name)
            if not p or not p.is_file():
                return self._json({"ok": False, "error": "Not found."}, 404)
            size = p.stat().st_size
            rng = byte_range(self.headers.get("Range"), size)
            ctype = D.MIME[name.rsplit(".", 1)[-1]]
            if rng is False:
                return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
            a, b = rng or (0, size - 1)
            with open(p, "rb") as f:
                f.seek(a)
                body = f.read(b - a + 1)
            extra = {"Accept-Ranges": "bytes"}
            if rng:
                extra["Content-Range"] = f"bytes {a}-{b}/{size}"
            self._send(206 if rng else 200, body, ctype, extra)

        def do_POST(self):
            u = urllib.parse.urlsplit(self.path)
            q = urllib.parse.parse_qs(u.query)
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                return self._json({"ok": False, "error": "Local only."}, 403)
            if u.path == "/speak":
                data = self._body(SPEAK_MAX)
                return None if data is None else self._json(svc.speak(data))
            if u.path == "/store":
                data = self._body(D.NOTE_MAX_BYTES + 4096)
                return None if data is None else self._json(svc.store((q.get("name") or [""])[0], data))
            data = self._body(4096)
            if data is None:
                return None
            try:
                b = json.loads(data or b"{}")
                if not isinstance(b, dict):
                    raise ValueError
            except ValueError:
                return self._json({"ok": False, "error": "Bad JSON."}, 400)
            if u.path == "/open":
                return self._json(svc.open())
            if u.path == "/close":
                return self._json(svc.close())
            if u.path == "/capture":
                return self._json(svc.capture(b.get("id"), b.get("kind"), b.get("seconds"), b.get("sound", True),
                                              b.get("at")))
            if u.path == "/capture/stop":
                return self._json(svc.stop_capture(b.get("id")))
            if u.path == "/delete":
                return self._json(svc.delete(str(b.get("file") or "")))
            if u.path == "/tone":
                return self._json(svc.tone(str(b.get("name") or "")))
            if u.path == "/listen":
                return self._json(svc.listen(bool(b.get("on"))))
            if u.path == "/volume":
                return self._json(svc.volume(b.get("step")))
            self._json({"ok": False, "error": "Not found."}, 404)

    return H


def serve(svc: Media, port: int) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((D.MEDIA_HOST, port), make_handler(svc))
    srv.daemon_threads = True
    return srv


def main() -> None:
    ap = argparse.ArgumentParser(description="fred-doctor: camera, mic and speaker for Doctor mode")
    ap.add_argument("--port", type=int, default=D.MEDIA_PORT)
    ap.add_argument("--dir", default=os.environ.get("FRED_DOCTOR_DIR") or
                    os.path.expanduser("~/.local/share/fred-doctor"))
    ap.add_argument("--device", default=os.environ.get("FRED_DOCTOR_CAMERA", "/dev/video0"))
    ap.add_argument("--hub", default=os.environ.get("FRED_DOCTOR_HUB", D.HUB_KIOSK_URL))
    ap.add_argument("--fake", action="store_true", help="test picture and hum instead of real devices")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    svc = Media(a.dir, fake=a.fake, device=a.device, hub_url=a.hub,
                cap=int(os.environ.get("FRED_DOCTOR_CAP") or D.CAP_BYTES))
    srv = serve(svc, a.port)
    log.info("fred-doctor on %s:%s, files in %s%s", D.MEDIA_HOST, a.port, a.dir, " (FAKE devices)" if a.fake else "")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        svc.shutdown()
        srv.server_close()


if __name__ == "__main__":
    main()

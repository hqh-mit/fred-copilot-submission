"""MediaClient: how the hub talks to fred-doctor (fleet/doctor/media.py) on 127.0.0.1. Standard library only.

No method raises on network trouble: JSON calls answer {"ok": False, "error": ...}; frame() and file() answer None;
sound() answers (after, b""). The fake for tests has the same methods (fleet/tests/fake_doctor.py).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from fleet.doctor import contract as D

DOWN = "The camera service (fred-doctor) on host-pi is not answering."


class MediaClient:
    def __init__(self, url: str | None = None, timeout: float = 4.0):
        self.url = (url or os.environ.get("FRED_DOCTOR_URL") or D.MEDIA_URL).rstrip("/")
        self.timeout = timeout

    def _open(self, path, data=None, headers=None, timeout=None):
        req = urllib.request.Request(self.url + path, data=data, headers=headers or {},
                                     method="POST" if data is not None else "GET")
        return urllib.request.urlopen(req, timeout=timeout or self.timeout)

    def _json(self, path, body=None, raw=None, timeout=None) -> dict:
        try:
            if raw is not None:
                data, headers = raw, {"Content-Type": "application/octet-stream"}
            elif body is not None:
                data, headers = json.dumps(body).encode(), {"Content-Type": "application/json"}
            else:
                data, headers = None, {}
            with self._open(path, data, headers, timeout) as r:
                out = json.loads(r.read() or b"{}")
            return out if isinstance(out, dict) else {"ok": False, "error": "Bad answer from fred-doctor."}
        except urllib.error.HTTPError as e:
            try:
                with e:
                    out = json.loads(e.read() or b"{}")
                if isinstance(out, dict) and out.get("error"):
                    return {**out, "ok": False}
            except ValueError:
                pass
            return {"ok": False, "error": f"fred-doctor answered {e.code}."}
        except (OSError, ValueError):
            return {"ok": False, "error": DOWN}

    def status(self) -> dict:
        return self._json("/status", timeout=2.0)

    def open(self) -> dict:
        return self._json("/open", {})

    def close(self) -> dict:
        return self._json("/close", {})

    def frame(self, size="live"):
        try:
            with self._open("/frame?size=" + urllib.parse.quote(size), timeout=3.0) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            e.close()
            return None
        except (OSError, ValueError):
            return None

    def sound(self, after: int, wait: float = D.SOUND_WAIT_S):
        try:
            with self._open(f"/sound?after={int(after)}&wait={wait:g}", timeout=wait + 3.0) as r:
                return int(r.headers.get("X-Seq") or after), r.read()
        except (OSError, ValueError):
            return after, b""

    def speak(self, pcm: bytes) -> dict:
        return self._json("/speak", raw=bytes(pcm))

    def capture(self, id, kind, seconds=None, sound=True, at=None) -> dict:
        return self._json("/capture", {"id": id, "kind": kind, "seconds": seconds, "sound": sound, "at": at},
                          timeout=8.0)

    def stop_capture(self, id) -> dict:
        return self._json("/capture/stop", {"id": id}, timeout=20.0)

    def store(self, name, data: bytes) -> dict:
        return self._json("/store?name=" + urllib.parse.quote(name), raw=bytes(data))

    def file(self, name, range_header=None):
        try:
            headers = {"Range": range_header} if range_header else {}
            with self._open("/files/" + urllib.parse.quote(name), headers=headers, timeout=20.0) as r:
                keep = {k: v for k, v in r.headers.items()
                        if k.lower() in ("content-type", "content-range", "accept-ranges")}
                return r.status, keep, r.read()
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 416:
                return 416, {"Content-Range": e.headers.get("Content-Range", "")}, b""
            return None
        except (OSError, ValueError):
            return None

    def delete(self, name) -> dict:
        return self._json("/delete", {"file": name})

    def tone(self, name) -> dict:
        return self._json("/tone", {"name": name}, timeout=2.0)

    def listen(self, on: bool) -> dict:
        return self._json("/listen", {"on": bool(on)})

    def volume(self, step: int) -> dict:
        return self._json("/volume", {"step": step})

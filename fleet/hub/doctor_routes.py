"""/api/doctor/* for both hub doors (contract: fleet/doctor/contract.py). The handler `h` is hub.py's Handler:
h.me(), h.send(code, body, ctype, extra), h.json(obj, code). X-Fred is already checked for POSTs."""
from __future__ import annotations

import json
from urllib.parse import parse_qs

from fleet.doctor import contract as D

RAW_MAX = {"/api/doctor/talk": D.TALK_PIECE_MAX, "/api/doctor/note_audio": D.NOTE_MAX_BYTES}


def _refused(h, r):
    err = r.get("error") or "No."
    return h.json(r, 403 if err.startswith("Your role") else 409)


def get(h, hub, u, q):
    d, me = hub.doctor, h.me()
    if u.path == "/api/doctor/state":
        return h.json(d.view(me))
    if u.path == "/api/doctor/frame":
        r = d.frame(me, q.get("size", "live"))
        if isinstance(r, dict):
            return _refused(h, r)
        return h.send(200, r, "image/jpeg")
    if u.path == "/api/doctor/sound":
        r = d.sound(me, q.get("after", 0))
        if isinstance(r, dict):
            return _refused(h, r)
        seq, pcm = r
        return h.send(200, pcm, "audio/L16", {"X-Seq": str(seq), "X-Rate": str(D.SOUND_RATE)})
    if u.path == "/api/doctor/file":
        r = d.file(me, q.get("id", ""), h.headers.get("Range"))
        if isinstance(r, dict):
            return h.json(r, 404)
        status, headers, body = r
        extra = {k: v for k, v in headers.items() if k.lower() != "content-type"}
        extra.setdefault("Accept-Ranges", "bytes")
        if q.get("download"):
            extra["Content-Disposition"] = f'attachment; filename="{q.get("download")[:60].replace(chr(34), "")}"'
        ctype = next((v for k, v in headers.items() if k.lower() == "content-type"), "application/octet-stream")
        return h.send(status, body, ctype, extra)
    return h.send(404, b"not found", "text/plain")


def post(h, hub, u):
    d, me = hub.doctor, h.me()
    try:
        n = int(h.headers.get("Content-Length") or 0)
    except ValueError:
        n = -1
    if u.path in RAW_MAX:
        if n <= 0:
            return h.json({"ok": False, "error": "No sound was sent."}, 400)
        if n > RAW_MAX[u.path]:
            return h.json({"ok": False, "error": "Too long."}, 413)
        data = h.rfile.read(n)
        if u.path == "/api/doctor/talk":
            return h.json(d.talk(me, data))
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        return h.json(d.note(me, item=q.get("item") or None, wav=data, how="button"))
    try:
        body = json.loads(h.rfile.read(min(max(n, 0), 65536)) or b"{}")
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        return h.json({"ok": False, "error": "Bad JSON."}, 400)
    p = u.path
    if p == "/api/doctor/session":
        return h.json(d.session_on(me) if body.get("on") else d.session_off(me))
    if p == "/api/doctor/capture":
        return h.json(d.capture(me, body.get("kind"), seconds=body.get("seconds"), sound=body.get("sound", True),
                                machine=body.get("machine"), how="button", hold=bool(body.get("hold"))))
    if p == "/api/doctor/stop_capture":
        return h.json(d.stop_capture(me))
    if p == "/api/doctor/note":
        return h.json(d.note(me, text=body.get("text"), item=body.get("item") or None, how="typed"))
    if p == "/api/doctor/edit":
        return h.json(d.edit(me, item=body.get("item"), note=body.get("note"), text=body.get("text"),
                             machine=body.get("machine"), move_to=body.get("move_to")))
    if p == "/api/doctor/delete":
        return h.json(d.delete(me, item=body.get("item"), note=body.get("note")))
    if p == "/api/doctor/switch":
        return h.json(d.switch(me, body.get("name"), body.get("on")))
    if p == "/api/doctor/heard":
        return h.json(d.heard(me, body.get("text"), body.get("note_file")))
    return h.json({"ok": False, "error": "Unknown endpoint."}, 404)

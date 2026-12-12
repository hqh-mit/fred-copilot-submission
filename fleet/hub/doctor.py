"""Doctor mode on the hub: one session at a time, roles, items, notes, audit.

Design: docs/design-memos/doctor-mode/SYNTHESIS.md. Contract: fleet/doctor/contract.py. The camera, mic and speaker
belong to fred-doctor (fleet/doctor/media.py); this class reaches it through MediaClient and never opens a device.

Names the rest of the hub relies on:
    view(me)                    -> DoctorState for the pages
    line(me, text, via)         -> (me, job | None): called first by VoiceBridge.say(). A doctor command comes back as
                                   a job {"title", "doing", "run"}; run() gives the voice turn's end fields.
                                   A room-mic FrED line comes back with `me` changed to the operator who turned on
                                   Room voice control (job None: the FrED grammar handles it under that person).
    heard_wav(me, wav)          -> the sound of the line about to be said (kept only if it turns out to be a note)
"""
from __future__ import annotations

import logging
import re
import threading
import time

from fleet.doctor import contract as D
from fleet.doctor.commands import _strip_wake, parse_doctor
from fleet.hub.doctor_store import Store, new_id
from fleet.voice import contract as VC
from fleet.voice import grammar as G

log = logging.getLogger("fred-hub.doctor")
POLL_S = 1.0
STATUS_STALE_S = 6.0
WAV_KEEP_S = 8.0
KIND_WORD = {"photo": "Photo", "video": "Video", "audio": "Audio", "note": "Note"}
MEDIA_OFF = {"ok": False, "camera": "off", "speaking": False, "temp_c": None, "error": "Not checked yet.", "fake": False}


def _no(error: str, **more) -> dict:
    return {"ok": False, "error": error, **more}


def _fmt_s(s: float) -> str:
    s = int(round(s))
    return f"{s // 60} min {s % 60} s" if s >= 60 and s % 60 else f"{s // 60} min" if s >= 60 else f"{s} s"


class DoctorBridge:
    def __init__(self, hub, media=None, clock=None):
        self.hub = hub
        self.clock = clock or hub.clock
        if media is None:
            from fleet.doctor.client import MediaClient
            media = MediaClient()
        self.media = media
        self.store = Store(hub.db, hub.db_lock)
        self.lock = threading.RLock()
        self.session: dict | None = None
        self.status: dict = dict(MEDIA_OFF)
        self.status_at = 0.0
        self.wavs: dict[str, tuple[float, bytes]] = {}       # voice key -> (time, WAV) of the line being said
        self.stopped = threading.Event()
        self.started = False

    # ------------------------------------------------------------ life
    def start(self) -> None:
        if not self.started:
            self.started = True
            threading.Thread(target=self._loop, name="doctor-poll", daemon=True).start()

    def close(self) -> None:
        self.stopped.set()

    def _loop(self):
        n = 4                                   # the first pass checks the media service straight away
        while not self.stopped.wait(POLL_S):
            n += 1
            try:
                with self.lock:
                    busy = self.session is not None
                if busy or n % 5 == 0:
                    self.tick()
            except Exception:  # noqa: BLE001  the poll thread must not die
                log.exception("doctor poll failed")

    def tick(self) -> None:
        """One poll: media status, finished recordings, callers who left, switches and sessions that ran out."""
        st = self.media.status()
        now = self.clock()
        with self.lock:
            self.status, self.status_at = st, now
            s = self.session
        if not s:
            return
        if st.get("ok"):
            rec = s["recording"]
            if rec:
                for d in st.get("done") or []:
                    if d.get("id") == rec["item"]:
                        self._finish(rec["item"], d)
        end = None
        with self.lock:
            s = self.session
            if not s:
                return
            for key, c in list(s["callers"].items()):
                if now - c["last"] > D.CALLER_IDLE_S:
                    del s["callers"][key]
                    self._audit_as(c["me"], "left the call")
            if s["talker"] and now - s["talker"]["last"] > D.TALKER_IDLE_S:
                s["talker"] = None
            rv = s["room_voice"]
            if rv and now > rv["until"]:
                s["room_voice"] = None
                self._audit_as(rv["me"], "Room voice control off (30 min unused)")
            if s["listen"] and now > s["listen_until"]:
                s["listen"] = False
                end = "listen"
            if not s["callers"] and not s["recording"] and now - s["active"] > D.SESSION_IDLE_S:
                end = "session"
        if end == "listen":
            self.media.listen(False)
        elif end == "session":
            self._end_session(D.ROOM_USER, "ended after 30 min unused")

    # ------------------------------------------------------------ small helpers
    def _can(self, me, what: str) -> bool:
        return what in D.CAN.get(me.get("role"), ())

    def _refuse(self, me, what: str) -> dict:
        words = {"capture": "capture", "note": "add notes", "talk": "talk to the room", "session": "start or end "
                 "doctor mode", "edit": "edit items", "delete": "delete items", "switch": "change this switch",
                 "watch": "watch", "listen": "listen", "replay": "replay"}[what]
        return _no(f"Your role ({me.get('role')}) may not {words}.")

    def _audit_as(self, me, detail: str, ok=True, pi="host-pi") -> None:
        try:
            self.hub._audit(me, pi, "doctor", ok, detail)
        except Exception:  # noqa: BLE001  an audit failure must not break a capture
            log.exception("doctor audit failed")

    @staticmethod
    def _key(me) -> str:
        return me.get("login") or me.get("user") or "unknown"

    def _touch(self) -> None:
        with self.lock:
            if self.session:
                self.session["active"] = self.clock()

    def _telemetry(self) -> dict:
        """What the fleet agents last reported, for every FrED: the item's readings 'at that moment'."""
        out = {}
        try:
            v = self.hub.view(D.ROOM_USER)
            for pi in VC.MACHINES:
                p = v["pis"].get(pi) or {}
                t = p.get("telemetry") or {}
                adc = t.get("adc") or {}
                out[pi] = {"status": p.get("status"), "temp_c": adc.get("temp_c"), "volts": adc.get("volts"),
                           "app_running": t.get("app_running"), "cpu_c": t.get("cpu_c")}
        except Exception:  # noqa: BLE001
            log.exception("doctor telemetry failed")
        return {"source": "fleet agents (thermistor through the MCP3008), as last reported", "pis": out}

    def _disk(self) -> dict:
        st = self.status
        used, cap = int(st.get("bytes_used") or 0), int(st.get("bytes_cap") or D.CAP_BYTES)
        return {"used": used, "cap": cap, "warn": used >= D.WARN_FRAC * cap, "full": used >= cap}

    # ------------------------------------------------------------ sessions
    def session_on(self, me) -> dict:
        if not self._can(me, "session"):
            return self._refuse(me, "session")
        with self.lock:
            if self.session:
                self.session["active"] = self.clock()
                return {"ok": True, "already": True}
        r = self.media.open()
        if not r.get("ok"):
            return _no(r.get("error") or "The camera service did not start.")
        now = self.clock()
        with self.lock:
            if not self.session:
                self.session = {"id": new_id(), "started": now, "by": me.get("user"), "active": now, "callers": {},
                                "talker": None, "recording": None, "room_voice": None, "listen": False,
                                "listen_until": 0.0, "last_heard": "", "last_item": None, "talk_times": {}}
        if me.get("role") != "kiosk":
            self.media.tone("chime")            # the room hears that the camera came on
        self._audit_as(me, "Doctor session started (camera and mic on)")
        self.tick()
        return {"ok": True}

    def session_off(self, me) -> dict:
        if not self._can(me, "session"):
            return self._refuse(me, "session")
        with self.lock:
            if not self.session:
                return {"ok": True, "already": True}
        self._end_session(me, "Doctor session ended (camera and mic off)")
        return {"ok": True}

    def _end_session(self, me, why: str) -> None:
        with self.lock:
            s, self.session = self.session, None
        if not s:
            return
        if s["recording"]:
            self._finish(s["recording"]["item"], self.media.stop_capture(s["recording"]["item"]), s)
        if s["listen"]:
            self.media.listen(False)
        self.media.close()
        self._audit_as(me, why)
        st = self.media.status()
        with self.lock:
            self.status, self.status_at = st, self.clock()

    def _ensure(self, me) -> dict | None:
        """A capture command opens the session when none is open. None = fine."""
        with self.lock:
            if self.session:
                return None
        r = self.session_on(me)
        return None if r.get("ok") else r

    # ------------------------------------------------------------ live picture and sound
    def _present(self, me) -> dict | None:
        """Mark a caller present (not the kiosk). None = fine; a dict = refusal."""
        if me.get("role") == "kiosk":
            return None
        now = self.clock()
        with self.lock:
            s = self.session
            if not s:
                return _no("Doctor mode is off.")
            key = self._key(me)
            c = s["callers"].get(key)
            if c:
                c["last"] = now
                return None
            if len(s["callers"]) >= D.MAX_WATCHERS:
                return _no(f"{D.MAX_WATCHERS} people are already watching.")
            s["callers"][key] = {"name": me.get("user"), "last": now, "me": dict(me)}
            s["active"] = now
        self._audit_as(me, "joined the call")
        return None

    def frame(self, me, size="live"):
        """-> JPEG bytes, or a refusal dict."""
        if not self._can(me, "watch"):
            return self._refuse(me, "watch")
        with self.lock:
            if not self.session:
                return _no("Doctor mode is off.")
        bad = self._present(me)
        if bad:
            return bad
        return self.media.frame("full" if size == "full" else "live") or _no("No picture yet.")

    def sound(self, me, after):
        """-> (seq, pcm), or a refusal dict. Waits up to SOUND_WAIT_S for a new piece."""
        if not self._can(me, "listen"):
            return self._refuse(me, "listen")
        bad = self._present(me) if me.get("role") != "kiosk" else _no("The kiosk is in the room.")
        if bad:
            return bad
        try:
            after = int(after)
        except (TypeError, ValueError):
            after = 0
        return self.media.sound(after, D.SOUND_WAIT_S)

    def talk(self, me, pcm: bytes) -> dict:
        if not self._can(me, "talk"):
            return self._refuse(me, "talk")
        if not pcm or len(pcm) > D.TALK_PIECE_MAX or len(pcm) % 2:
            return _no("Bad sound piece.")
        now = self.clock()
        with self.lock:
            s = self.session
            if not s:
                return _no("Doctor mode is off.")
            key = self._key(me)
            t = s["talker"]
            if t and t["key"] != key and now - t["last"] <= D.TALKER_IDLE_S:
                return _no(f"{t['name']} is talking.")
            times = [x for x in s["talk_times"].get(key, []) if now - x < 1.0]
            if len(times) >= D.TALK_PER_S:
                return _no("Too fast.")
            s["talk_times"][key] = times + [now]
            first = not t or t["key"] != key
            s["talker"] = {"key": key, "name": me.get("user"), "last": now}
            s["active"] = now
        if first:
            self._audit_as(me, "talked to the room")
        r = self.media.speak(pcm)
        return {"ok": True} if r.get("ok") else _no(r.get("error") or "The speaker did not play it.")

    # ------------------------------------------------------------ captures
    def capture(self, me, kind, seconds=None, sound=True, machine=None, how="button", at=None, hold=False) -> dict:
        """photo: done at once. video/audio: starts; `hold` = until stopped (max MAX_CLIP_S), else `seconds` or
        SHORT_S. -> {"ok", "item"} or {"ok": False, "error"}."""
        if kind not in ("photo", "video", "audio"):
            return _no("Unknown kind.")
        if not self._can(me, "capture"):
            return self._refuse(me, "capture")
        bad = self._ensure(me)
        if bad:
            return bad
        self._refresh_status()
        if self._disk()["full"]:
            return _no("Storage is full (5 GB). Delete items on the Doctor tab first.")
        machine = machine if machine in VC.MACHINES else D.ROOM
        now = self.clock()
        item_id = new_id()
        with self.lock:
            s = self.session
            if not s:
                return _no("Doctor mode is off.")
            if kind != "photo" and s["recording"]:
                return _no(f"Already recording #{s['recording']['no']}. Say stop video first.")
            callers = [c["name"] for c in s["callers"].values()]
            if kind != "photo":          # claim the one recording slot before the slow call
                s["recording"] = {"item": item_id, "no": 0, "kind": kind, "started": now, "max_s": 0, "sound": sound}
        base = dict(id=item_id, session=s["id"], kind=kind, ts=now, machine=machine, who=me.get("user"), how=how,
                    source="host_mic" if kind == "audio" else "host_webcam", telemetry=self._telemetry(),
                    callers=callers)
        if kind == "photo":
            r = self.media.capture(item_id, "photo", at=at)
            if not r.get("ok"):
                self._audit_as(me, f"photo failed: {r.get('error')}", ok=False, pi=self._pi(machine))
                return _no(r.get("error") or "No photo.")
            item = self.store.add_item(**base, file=r.get("file"), bytes=int(r.get("bytes") or 0), state="ok")
            self.media.tone("shutter")
        else:
            secs = None if hold else max(1.0, min(float(seconds or D.SHORT_S), D.MAX_CLIP_S))
            has_sound = True if kind == "audio" else bool(sound)
            r = self.media.capture(item_id, kind, seconds=secs, sound=has_sound)
            if not r.get("ok"):
                with self.lock:
                    if self.session and self.session["recording"] and self.session["recording"]["item"] == item_id:
                        self.session["recording"] = None
                self._audit_as(me, f"{kind} failed: {r.get('error')}", ok=False, pi=self._pi(machine))
                return _no(r.get("error") or "Recording did not start.")
            item = self.store.add_item(**base, has_sound=int(has_sound), state="recording")
            with self.lock:
                if self.session and self.session["recording"] and self.session["recording"]["item"] == item_id:
                    self.session["recording"].update(no=item["no"], started=r.get("started") or now,
                                                     max_s=secs or D.MAX_CLIP_S)
            self.media.tone("start")
        with self.lock:
            if self.session:
                self.session["last_item"], self.session["active"] = item["id"], now
        self._audit_as(me, f"{kind} #{item['no']} ({how}), tag {machine}", pi=self._pi(machine))
        return {"ok": True, "item": self._pub(item)}

    @staticmethod
    def _pi(machine):
        return machine if machine in VC.MACHINES else "host-pi"

    def _refresh_status(self) -> None:
        if self.clock() - self.status_at > STATUS_STALE_S:
            st = self.media.status()
            with self.lock:
                self.status, self.status_at = st, self.clock()

    def stop_capture(self, me) -> dict:
        if not self._can(me, "capture"):
            return self._refuse(me, "capture")
        with self.lock:
            rec = self.session["recording"] if self.session else None
        if not rec:
            return _no("Nothing is recording.")
        res = self.media.stop_capture(rec["item"])
        item = self._finish(rec["item"], res)
        if not item:
            return _no("That recording was already finished.")
        if item["state"] != "ok":
            return _no(f"The recording failed: {res.get('error') or 'no file'}.", item=self._pub(item))
        self._audit_as(me, f"stopped {rec['kind']} #{item['no']} at {_fmt_s(item['duration_s'] or 0)}",
                       pi=self._pi(item["machine"]))
        return {"ok": True, "item": self._pub(item)}

    def _finish(self, item_id, res, session=None) -> dict | None:
        """A recording ended (stopped, timed out or failed): fill in its row once."""
        with self.lock:
            s = session or self.session
            if s and s["recording"] and s["recording"]["item"] == item_id:
                s["recording"] = None
        item = self.store.item(item_id)
        if not item or item["state"] != "recording":
            return None
        ok = bool(res.get("ok") and res.get("file"))
        self.store.set_item(item_id, state="ok" if ok else "failed", file=res.get("file") if ok else None,
                            bytes=int(res.get("bytes") or 0), duration_s=res.get("duration_s"),
                            has_sound=int(bool(res.get("has_sound"))) if ok else item["has_sound"])
        if not ok:
            log.warning("doctor capture %s failed: %s", item_id, res.get("error"))
        return self.store.item(item_id)

    def fred_photo(self, me, pi, how="voice") -> dict:
        """A FrED's own camera, through its fleet agent, kept as an item."""
        if not self._can(me, "capture"):
            return self._refuse(me, "capture")
        if pi not in VC.MACHINES:
            return _no("Unknown machine.")
        r = self.hub.act(me, pi, "snapshot")
        if not r.get("ok"):
            return _no(f"No photo from {pi}: {r.get('error') or 'no answer'}")
        data, _ = self.hub.snapshot(pi)
        if not data:
            return _no(f"{pi} took a photo but it did not arrive.")
        item_id = new_id()
        st = self.media.store(f"{item_id}.jpg", data)
        if not st.get("ok"):
            return _no(st.get("error") or "The photo could not be kept.")
        with self.lock:
            s = self.session
            sid = s["id"] if s else "none"
            callers = [c["name"] for c in s["callers"].values()] if s else []
        item = self.store.add_item(id=item_id, session=sid, kind="photo", ts=self.clock(), machine=pi,
                                   who=me.get("user"), how=how, source="fred_camera", telemetry=self._telemetry(),
                                   callers=callers, file=f"{item_id}.jpg", bytes=len(data), state="ok")
        with self.lock:
            if self.session:
                self.session["last_item"], self.session["active"] = item_id, self.clock()
        self._audit_as(me, f"photo #{item['no']} from {pi}'s own camera", pi=pi)
        return {"ok": True, "item": self._pub(item)}

    # ------------------------------------------------------------ notes
    def note(self, me, text="", item=None, item_no=None, wav=None, how="typed", text_state=None,
             file=None) -> dict:
        """A note on an item: `item` (id) or `item_no`, else the clip being recorded (pinned to its second), else the
        session's newest item under NOTE_ATTACH_S old, else an item of its own. wav = its sound (kept)."""
        if not self._can(me, "note"):
            return self._refuse(me, "note")
        text = " ".join(str(text or "").split())[:D.NOTE_TEXT_MAX]
        if wav is not None and len(wav) > D.NOTE_MAX_BYTES:
            return _no(f"Too long: keep a note under {int(D.NOTE_MAX_S)} s.")
        if not text and wav is None and not file:
            return _no("Say or type the note after the word note.")
        now = self.clock()
        target, offset = None, None
        if item:
            target = self.store.item(str(item))
            if not target:
                return _no("That item is gone.")
        elif item_no is not None:
            target = self.store.item_by_no(int(item_no))
            if not target:
                return _no(f"There is no item number {item_no}.")
        else:
            with self.lock:
                s = self.session
                rec = dict(s["recording"]) if s and s["recording"] else None
                sid = s["id"] if s else None
            if rec:
                target = self.store.item(rec["item"])
                offset = round(max(0.0, now - rec["started"]), 1)
            elif sid:
                target = self.store.newest(sid, now - D.NOTE_ATTACH_S)
        note_id = new_id()
        if wav is not None:
            file = f"{note_id}.wav"
            st = self.media.store(file, wav)
            if not st.get("ok"):
                if not text:
                    return _no(st.get("error") or "The note's sound could not be kept.")
                file = None
        if target is None:
            with self.lock:
                sid = self.session["id"] if self.session else "none"
            target = self.store.add_item(session=sid, kind="note", ts=now, machine=D.ROOM, who=me.get("user"),
                                         how=how, source="host_mic", telemetry=self._telemetry(), state="ok")
        state = text_state or ("typed" if file is None else "done" if text else "pending")
        n = self.store.add_note(id=note_id, item=target["id"], ts=now, who=me.get("user"), text=text,
                                text_state=state, file=file, offset_s=offset)
        self._touch()
        self._audit_as(me, f"note on #{target['no']} ({how})", pi=self._pi(target["machine"]))
        if state == "pending" and wav is not None:
            threading.Thread(target=self._transcribe, args=(note_id, wav), name="doctor-note", daemon=True).start()
        return {"ok": True, "note": n, "item": self._pub(self.store.item(target["id"]))}

    def _transcribe(self, note_id, wav) -> None:
        """whisper fills a recorded note's text, waiting while a clip records (so it doesn't starve the encoder)."""
        for _ in range(int(D.MAX_CLIP_S) + 30):
            with self.lock:
                recording = bool(self.session and self.session["recording"])
            if not recording or self.stopped.wait(1.0):
                break
        try:
            v = self.hub.voice
            text, err = v._speech_job(lambda sp: v.stt(wav))
        except Exception:  # noqa: BLE001
            log.exception("note transcription failed")
            text, err = None, "failed"
        text = " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", str(text or "")).split())[:D.NOTE_TEXT_MAX]
        if err or not text:
            self.store.set_note(note_id, text_state="failed")
        else:
            self.store.set_note(note_id, text=text, text_state="done")

    def edit(self, me, item=None, note=None, text=None, machine=None, move_to=None) -> dict:
        if not self._can(me, "edit"):
            return self._refuse(me, "edit")
        if note:
            n = self.store.note(str(note))
            if not n:
                return _no("That note is gone.")
            f = {}
            if text is not None:
                f.update(text=" ".join(str(text).split())[:D.NOTE_TEXT_MAX],
                         text_state="typed" if not n["file"] else "done")
            if move_to:
                dest = self.store.item(str(move_to))
                if not dest:
                    return _no("That item is gone.")
                f.update(item=dest["id"], offset_s=None)
            if not f:
                return _no("Nothing to change.")
            self.store.set_note(n["id"], **f)
            self._audit_as(me, f"edited a note ({', '.join(f)})")
            return {"ok": True}
        it = self.store.item(str(item or ""))
        if not it:
            return _no("That item is gone.")
        if machine not in (*VC.MACHINES, D.ROOM):
            return _no("Unknown machine.")
        self.store.set_item(it["id"], machine=machine)
        self._audit_as(me, f"tagged #{it['no']} as {machine}", pi=self._pi(machine))
        return {"ok": True}

    def delete(self, me, item=None, note=None) -> dict:
        if not self._can(me, "delete"):
            return self._refuse(me, "delete")
        if note:
            n = self.store.note(str(note))
            if not n:
                return _no("That note is gone.")
            self.store.set_note(n["id"], state="deleted")
            if n["file"]:
                self.media.delete(n["file"])
            self._audit_as(me, "deleted a note")
            return {"ok": True}
        it = self.store.item(str(item or ""))
        if not it:
            return _no("That item is gone.")
        if it["state"] == "recording":
            return _no("It is still recording. Stop it first.")
        self.store.set_item(it["id"], state="deleted")
        if it["file"]:
            self.media.delete(it["file"])
        self._audit_as(me, f"deleted #{it['no']} ({it['kind']}); the file stays in the trash {D.TRASH_DAYS} days",
                       pi=self._pi(it["machine"]))
        return {"ok": True}

    def file(self, me, ident, range_header=None):
        """-> (status, headers, body) or a refusal dict. ident = an item id or a note id."""
        if not self._can(me, "replay"):
            return self._refuse(me, "replay")
        if not re.match(D.ID_RE, str(ident or "")):
            return _no("Bad id.")
        it = self.store.item(ident)
        name = it["file"] if it else (self.store.note(ident) or {}).get("file")
        if not name:
            return _no("No file.")
        return self.media.file(name, range_header) or _no("The file is missing.")

    # ------------------------------------------------------------ switches
    def switch(self, me, name, on) -> dict:
        on = bool(on)
        if name == "room_sound":
            return {"ok": True}                      # the page simply stops asking for sound
        if name not in ("room_voice", "listen"):
            return _no("Unknown switch.")
        if not (self._can(me, "switch") or (name == "listen" and me.get("role") == "kiosk")):
            return self._refuse(me, "switch")
        now = self.clock()
        with self.lock:
            s = self.session
            if not s:
                return _no("Start doctor mode first.")
        if name == "listen":
            r = self.media.listen(on)
            if not r.get("ok"):
                return _no(r.get("error") or "The listener did not start.")
            with self.lock:
                if self.session:
                    self.session["listen"], self.session["listen_until"] = bool(r.get("listen")), now + D.LISTEN_S
            self._audit_as(me, f"Listen {'on' if on else 'off'} (hands-free 'doctor, ...')")
            return {"ok": True}
        with self.lock:
            if self.session:
                self.session["room_voice"] = {"me": dict(me), "by": me.get("user"), "until": now + D.ROOM_VOICE_S} \
                    if on else None
        self._audit_as(me, f"Room voice control {'on' if on else 'off'}")
        return {"ok": True}

    # ------------------------------------------------------------ words (through VoiceBridge.say)
    def heard_wav(self, me, wav) -> None:
        with self.lock:
            self.wavs[self._key(me)] = (self.clock(), bytes(wav))

    def _take_wav(self, me):
        with self.lock:
            at, wav = self.wavs.pop(self._key(me), (0.0, None))
        return wav if wav and self.clock() - at < WAV_KEEP_S else None

    def line(self, me, text, via):
        try:
            intent = parse_doctor(text)
        except Exception:  # noqa: BLE001  a words bug must not lose a FrED command (it may be a Stop)
            log.exception("doctor words failed on %r", text)
            intent = None
        with self.lock:
            s = self.session
            open_ = s is not None
            rv = dict(s["room_voice"]) if s and s["room_voice"] else None
        if intent and not open_:
            # Outside a session the FrED grammar keeps its own photo lines ("photo", "photo of yoon-pi"), as before:
            # only a line that points ("image this") or starts with "doctor" opens the camera.
            clean = G._clean(text)
            pointed = _strip_wake(clean)[1] or bool(re.search(r"\b(this|that|it|here|these|those)\b", clean))
            if intent.action == "fred_photo" or (intent.action == "photo" and not pointed):
                intent = None
        if intent is None:
            wav = self._take_wav(me)                 # not a note: the sound is dropped
            del wav
            if me.get("role") == "kiosk" and rv and self.clock() <= rv["until"]:
                rv["until"] = self.clock() + D.ROOM_VOICE_S
                with self.lock:
                    if self.session and self.session["room_voice"]:
                        self.session["room_voice"]["until"] = rv["until"]
                who = dict(rv["me"])
                who["user"] = f"{rv['by']} via host-pi mic"
                return who, None
            return me, None
        how = "room" if me.get("user") == D.ROOM_USER["user"] else {"voice": "voice", "button": "button"}.get(via, "typed")
        wav = self._take_wav(me) if via == "voice" else None
        at = self.clock() - (2.0 if via == "voice" else 0.0)     # the frame from when the line began
        a = intent.action
        title, doing = {
            "photo": ("Photo · host-pi webcam", "Taking a photo."),
            "video": ("Video · host-pi webcam", "Starting the video."),
            "video_start": ("Video · host-pi webcam", "Starting the video."),
            "video_stop": ("Stop recording", "Stopping the recording."),
            "audio": ("Audio · host-pi mic", "Starting the sound recording."),
            "audio_start": ("Audio · host-pi mic", "Starting the sound recording."),
            "audio_stop": ("Stop recording", "Stopping the recording."),
            "note": ("Note", "Saving the note."),
            "fred_photo": (f"Photo · {intent.machine}", "Taking a photo."),
            "session_on": ("Doctor mode on", "Turning the camera on."),
            "session_off": ("Doctor mode off", "Turning the camera off."),
        }[a]

        def run():
            return self._run_intent(me, intent, how, wav, at)
        return me, {"title": title, "doing": doing, "run": run}

    def _run_intent(self, me, i, how, wav, at) -> dict:
        a = i.action
        src = "host-pi webcam (fred-doctor)"
        if a == "session_on":
            r = self.session_on(me)
            return self._end(r, "Doctor mode is on. The camera and mic are live.", "fred-doctor on host-pi.")
        if a == "session_off":
            r = self.session_off(me)
            return self._end(r, "Doctor mode is off.", "Camera and mic closed.")
        if a == "photo":
            r = self.capture(me, "photo", machine=i.machine, how=how, at=at)
            return self._end(r, lambda: f"Photo {self._name(r['item'])}.", src)
        if a in ("video", "video_start", "audio", "audio_start"):
            kind = "video" if a.startswith("video") else "audio"
            hold = a.endswith("_start")
            r = self.capture(me, kind, seconds=i.seconds, sound=i.sound, machine=i.machine, how=how, hold=hold)

            def words():
                it = r["item"]
                if hold:
                    return (f"Recording {kind} {self._name(it)}. Say stop {kind} when done; it stops itself after "
                            f"{_fmt_s(D.MAX_CLIP_S)}.")
                quiet = "" if kind == "audio" or i.sound else ", without sound"
                return f"Recording {_fmt_s(self._max_s(it['id']))} of {kind}{quiet}: {self._name(it)}."
            return self._end(r, words, src if kind == "video" else "host-pi mic (fred-doctor)")
        if a in ("video_stop", "audio_stop"):
            r = self.stop_capture(me)
            return self._end(r, lambda: f"Saved {r['item']['kind']} {self._name(r['item'])}, "
                                        f"{_fmt_s(r['item']['duration_s'] or 0)}.", "fred-doctor on host-pi.")
        if a == "note":
            r = self.note(me, text=i.text, item_no=i.item_no, wav=wav, how=how)
            return self._end(r, lambda: f"Note on #{r['item']['no']}.",
                             "Kept as sound and text (heard by whisper)." if wav else "Kept as text.")
        if a == "fred_photo":
            r = self.fred_photo(me, i.machine, how=how)
            return self._end(r, lambda: f"Photo {self._name(r['item'])} from {i.machine}'s own camera.",
                             f"Camera on {i.machine}, through its fleet agent.")
        return {"state": "failed", "reply": "I can't do that yet.", "detail": ""}

    def _max_s(self, item_id) -> float:
        with self.lock:
            rec = self.session["recording"] if self.session else None
            return rec["max_s"] if rec and rec["item"] == item_id else D.SHORT_S

    @staticmethod
    def _name(it) -> str:
        return f"#{it['no']}" + ("" if it["machine"] == D.ROOM else f" · {it['machine']}")

    @staticmethod
    def _end(r, words, detail) -> dict:
        if r.get("ok"):
            return {"state": "done", "reply": words() if callable(words) else words, "detail": detail}
        err = r.get("error") or "That failed."
        return {"state": "refused" if err.startswith("Your role") else "failed", "reply": err, "detail": ""}

    def heard(self, me, text, note_file=None) -> dict:
        """The room listener (kiosk door only) heard a line. It acts only on "doctor, ..." and on the whole line
        "stop all machines" (D.ROOM_STOP_LINES)."""
        text = " ".join(str(text or "").split())[:VC.MAX_TEXT_CHARS]
        if me.get("role") != "kiosk":
            return _no("Only host-pi's own listener may send this.")
        with self.lock:
            s = self.session
            if not s or not s["listen"]:
                return _no("Listen is off.")
            s["last_heard"], s["active"] = text, self.clock()
            s["listen_until"] = self.clock() + D.LISTEN_S
        body, woke = _strip_wake(G._clean(text))
        stop = G._clean(text) in D.ROOM_STOP_LINES
        if not woke and not stop:
            return {"ok": True, "ignored": True}
        room = dict(D.ROOM_USER)
        intent = parse_doctor(text)
        if intent and intent.action == "note" and note_file and re.match(r"^[0-9a-f]{12}\.wav$", note_file):
            r = self.note(room, text=intent.text, item_no=intent.item_no, how="room", file=note_file,
                          text_state="done" if intent.text else "pending")
            return r
        line = text if intent else (body if woke else text)
        if not line:
            return {"ok": True, "ignored": True}
        return self.hub.voice.say(room, line, "voice")

    # ------------------------------------------------------------ the page's view
    @staticmethod
    def _pub(it) -> dict:
        out = {k: it.get(k) for k in ("id", "no", "session", "kind", "ts", "duration_s", "bytes", "machine", "who",
                                      "how", "source", "has_sound", "telemetry", "callers")}
        out["state"] = it.get("state")
        out["file_ok"] = bool(it.get("file")) and it.get("state") == "ok"
        out["notes"] = [{"id": n["id"], "ts": n["ts"], "who": n["who"], "text": n["text"],
                         "text_state": n["text_state"], "has_audio": bool(n["file"]), "offset_s": n["offset_s"]}
                        for n in it.get("notes") or []]
        return out

    def view(self, me) -> dict:
        now = self.clock()
        with self.lock:
            st = dict(self.status)
            fresh = now - self.status_at < STATUS_STALE_S
            s = self.session
            sess = None
            if s:
                rec = s["recording"]
                rv = s["room_voice"]
                sess = {"id": s["id"], "started": s["started"], "by": s["by"],
                        "callers": [c["name"] for c in s["callers"].values()],
                        "talker": s["talker"]["name"] if s["talker"] else None,
                        "recording": {"item": rec["item"], "no": rec["no"], "kind": rec["kind"],
                                      "started": rec["started"], "max_s": rec["max_s"], "sound": rec["sound"]}
                        if rec else None,
                        "room_voice": {"by": rv["by"], "until": rv["until"]} if rv else None,
                        "listen": s["listen"], "last_heard": s["last_heard"], "last_item": s["last_item"]}
        items = [self._pub(i) for i in self.store.items()]
        if sess:
            sess["last_item"] = next((i for i in items if i["id"] == sess["last_item"]), None)
        ok = bool(st.get("ok")) and fresh
        return {"ok": True, "now": now, "me": {"user": me.get("user"), "role": me.get("role")},
                "can": sorted(D.CAN.get(me.get("role"), ())),
                "media": {"ok": ok, "camera": st.get("camera", "off") if ok else "off",
                          "speaking": bool(st.get("speaking")) if ok else False,
                          "temp_c": st.get("temp_c") if ok else None,
                          "error": None if ok else (st.get("error") or "fred-doctor is not answering."),
                          "fake": bool(st.get("fake")), "listen_why": st.get("listen_why") if ok else None},
                "disk": self._disk(), "session": sess, "items": items,
                "limits": {"short_s": D.SHORT_S, "max_clip_s": D.MAX_CLIP_S, "note_max_s": D.NOTE_MAX_S,
                           "talk_piece_max": D.TALK_PIECE_MAX},
                "machines": [*VC.MACHINES, D.ROOM]}

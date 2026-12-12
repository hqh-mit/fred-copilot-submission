"""Doctor mode on the hub (fleet/hub/doctor.py): a real Hub on an in-memory database, the real words and the real
VoiceBridge (jobs run inline), a fake clock, and FakeMedia in place of fred-doctor. No devices, no network."""
import io
import unittest
import wave

from fleet.doctor import contract as D
from fleet.hub.doctor import DoctorBridge
from fleet.hub.hub import Hub
from fleet.hub.voice import VoiceBridge
from fleet.tests.fake_doctor import FakeMedia, TINY_JPEG

OP = {"user": "Hung", "login": "h@x", "role": "operator"}
OP2 = {"user": "Isaac", "login": "i@x", "role": "operator"}
VIEWER = {"user": "Guest", "login": "g@x", "role": "viewer"}
KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}


def wav(seconds=1.0):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(seconds * 16000))
    return buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000.0
        self.hub = Hub(":memory:", clock=lambda: self.now)
        self.m = FakeMedia(clock=lambda: self.now)
        self.heard = ""
        self.hub.voice = VoiceBridge(self.hub, stt=lambda w: self.heard, tts=lambda t: b"", executor=lambda fn: fn(),
                                     health=lambda: {"stt": True, "tts": True, "model": False}, sleep=lambda s: None)
        self.d = self.hub.doctor = DoctorBridge(self.hub, media=self.m)

    def say(self, me, text, via="text"):
        r = self.hub.voice.say(me, text, via)
        self.assertTrue(r["ok"], r)
        return r["turn"]

    def audits(self):
        return [a["detail"] for a in self.hub.audit(50) if a["action"] == "doctor"]


class Sessions(Base):
    def test_start_and_end(self):
        self.assertIsNone(self.d.view(OP)["session"])
        self.assertTrue(self.d.session_on(OP)["ok"])
        self.assertTrue(self.m.is_open)
        self.assertIn(("tone", ("chime",)), self.m.calls)          # a start from the site chimes in the room
        v = self.d.view(OP)
        self.assertEqual(v["session"]["by"], "Hung")
        self.assertEqual(v["media"]["camera"], "on")
        self.assertTrue(self.d.session_off(KIOSK)["ok"])           # anyone at the kiosk can end it
        self.assertFalse(self.m.is_open)
        self.assertIsNone(self.d.view(OP)["session"])
        self.assertEqual(len([a for a in self.audits() if "session" in a]), 2)

    def test_kiosk_start_has_no_chime_and_viewer_cannot_start(self):
        self.assertFalse(self.d.session_on(VIEWER)["ok"])
        self.assertTrue(self.d.session_on(KIOSK)["ok"])
        self.assertNotIn(("tone", ("chime",)), self.m.calls)

    def test_service_down(self):
        self.m.up = False
        r = self.d.session_on(OP)
        self.assertFalse(r["ok"])
        self.assertIsNone(self.d.view(OP)["session"])
        self.assertFalse(self.d.view(OP)["media"]["ok"])

    def test_idle_end(self):
        self.d.session_on(OP)
        self.now += D.SESSION_IDLE_S + 5
        self.d.tick()
        self.assertIsNone(self.d.view(OP)["session"])
        self.assertFalse(self.m.is_open)

    def test_callers_join_and_leave(self):
        self.d.session_on(KIOSK)
        self.assertEqual(self.d.frame(OP), TINY_JPEG)
        self.assertEqual(self.d.frame(KIOSK), TINY_JPEG)          # the kiosk's own view is not a caller
        self.assertEqual(self.d.view(OP)["session"]["callers"], ["Hung"])
        self.now += D.CALLER_IDLE_S + 1
        self.d.tick()
        self.assertEqual(self.d.view(OP)["session"]["callers"], [])
        self.assertTrue(any("joined" in a for a in self.audits()) and any("left" in a for a in self.audits()))

    def test_watcher_cap(self):
        self.d.session_on(KIOSK)
        for n in range(D.MAX_WATCHERS):
            self.assertIsInstance(self.d.frame({"user": f"P{n}", "login": f"p{n}@x", "role": "viewer"}), bytes)
        self.assertIsInstance(self.d.frame(VIEWER), dict)

    def test_frame_needs_session(self):
        self.assertIsInstance(self.d.frame(OP), dict)


class Captures(Base):
    def test_photo_opens_the_session_and_keeps_readings(self):
        r = self.d.capture(OP, "photo", machine="baran-pi")
        self.assertTrue(r["ok"], r)
        it = r["item"]
        self.assertEqual((it["no"], it["kind"], it["machine"], it["who"], it["source"], it["file_ok"]),
                         (1, "photo", "baran-pi", "Hung", "host_webcam", True))
        self.assertEqual(set(it["telemetry"]["pis"]), {"hung-pi", "isaac-pi", "baran-pi", "yoon-pi"})
        self.assertTrue(self.m.is_open)
        status, _, body = self.d.file(VIEWER, it["id"])
        self.assertEqual((status, body), (200, TINY_JPEG))

    def test_viewer_cannot_capture(self):
        r = self.d.capture(VIEWER, "photo")
        self.assertFalse(r["ok"])
        self.assertIn("role", r["error"])
        self.assertEqual(self.d.view(OP)["items"], [])

    def test_video_start_stop(self):
        r = self.d.capture(KIOSK, "video", hold=True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.d.view(OP)["session"]["recording"]["kind"], "video")
        self.assertFalse(self.d.capture(OP, "audio")["ok"])        # one recording at a time
        self.assertTrue(self.d.capture(OP, "photo")["ok"])         # a photo during a clip is fine
        self.now += 12
        r = self.d.stop_capture(OP)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["item"]["duration_s"], r["item"]["file_ok"], r["item"]["has_sound"]), (12.0, True, True))
        self.assertIsNone(self.d.view(OP)["session"]["recording"])
        self.assertFalse(self.d.stop_capture(OP)["ok"])

    def test_short_clip_ends_by_itself(self):
        r = self.d.capture(OP, "video", sound=False)
        self.assertEqual(self.m.recording["max_s"], D.SHORT_S)
        self.now += D.SHORT_S
        self.m.finish()
        self.d.tick()
        it = self.d.view(OP)["items"][0]
        self.assertEqual((it["id"], it["state"], it["has_sound"], it["duration_s"]), (r["item"]["id"], "ok", False, D.SHORT_S))
        self.assertIsNone(self.d.view(OP)["session"]["recording"])

    def test_failed_clip(self):
        self.d.capture(OP, "audio")
        self.m.finish(ok=False, error="ffmpeg died")
        self.d.tick()
        it = self.d.view(OP)["items"][0]
        self.assertEqual((it["state"], it["file_ok"]), ("failed", False))

    def test_end_session_saves_the_clip(self):
        self.d.capture(OP, "video", hold=True)
        self.now += 3
        self.d.session_off(OP)
        self.assertEqual(self.d.view(OP)["items"][0]["state"], "ok")

    def test_storage_full(self):
        self.d.capture(OP, "photo")
        self.m.bytes_cap = 100
        self.d.tick()
        r = self.d.capture(OP, "photo")
        self.assertFalse(r["ok"])
        self.assertIn("full", r["error"])

    def test_delete_and_tag(self):
        it = self.d.capture(OP, "photo")["item"]
        self.assertFalse(self.d.delete(KIOSK, item=it["id"])["ok"])
        self.assertTrue(self.d.edit(OP, item=it["id"], machine="yoon-pi")["ok"])
        self.assertEqual(self.d.view(OP)["items"][0]["machine"], "yoon-pi")
        self.assertTrue(self.d.delete(OP, item=it["id"])["ok"])
        self.assertEqual(self.d.view(OP)["items"], [])
        self.assertIn(it["id"] + ".jpg", self.m.trash)             # kept in the trash, not removed
        self.assertIsInstance(self.d.file(OP, it["id"]), dict)

    def test_numbers_never_repeat(self):
        a = self.d.capture(OP, "photo")["item"]
        self.d.delete(OP, item=a["id"])
        self.d.session_off(OP)
        b = self.d.capture(OP, "photo")["item"]
        self.assertEqual((a["no"], b["no"]), (1, 2))


class Notes(Base):
    def test_note_goes_to_the_newest_item(self):
        it = self.d.capture(OP, "photo")["item"]
        r = self.d.note(KIOSK, text="wire loose at the header")
        self.assertEqual(r["item"]["id"], it["id"])
        n = self.d.view(OP)["items"][0]["notes"][0]
        self.assertEqual((n["text"], n["text_state"], n["has_audio"], n["offset_s"]),
                         ("wire loose at the header", "typed", False, None))

    def test_note_during_a_clip_is_pinned(self):
        self.d.capture(OP, "photo")
        clip = self.d.capture(OP, "video", hold=True)["item"]
        self.now += 12
        r = self.d.note(OP, text="here it slips")
        self.assertEqual(r["item"]["id"], clip["id"])
        self.assertEqual(r["note"]["offset_s"], 12.0)

    def test_old_item_gets_a_note_of_its_own(self):
        self.d.capture(OP, "photo")
        self.now += D.NOTE_ATTACH_S + 1
        r = self.d.note(OP, text="later thought")
        self.assertEqual((r["item"]["kind"], r["item"]["no"]), ("note", 2))

    def test_note_by_number_and_missing_number(self):
        a = self.d.capture(OP, "photo")["item"]
        self.d.capture(OP, "photo")
        self.assertEqual(self.d.note(OP, text="x", item_no=1)["item"]["id"], a["id"])
        self.assertFalse(self.d.note(OP, text="x", item_no=9)["ok"])

    def test_recorded_note_is_transcribed(self):
        it = self.d.capture(OP, "photo")["item"]
        self.heard = "The spool wobbles."
        r = self.d.note(OP, item=it["id"], wav=wav(1), how="button")
        self.assertTrue(r["ok"], r)
        for _ in range(200):
            n = self.d.view(OP)["items"][0]["notes"][0]
            if n["text_state"] != "pending":
                break
            import time
            time.sleep(0.01)
        self.assertEqual((n["text"], n["text_state"], n["has_audio"]), ("The spool wobbles.", "done", True))
        self.assertEqual(self.d.file(OP, n["id"])[0], 200)

    def test_edit_move_delete_note(self):
        a = self.d.capture(OP, "photo")["item"]
        b = self.d.capture(OP, "photo")["item"]
        n = self.d.note(OP, text="frist")["note"]
        self.assertFalse(self.d.edit(KIOSK, note=n["id"], text="x")["ok"])
        self.assertTrue(self.d.edit(OP, note=n["id"], text="first", move_to=a["id"])["ok"])
        items = {i["id"]: i for i in self.d.view(OP)["items"]}
        self.assertEqual([x["text"] for x in items[a["id"]]["notes"]], ["first"])
        self.assertEqual(items[b["id"]]["notes"], [])
        self.assertTrue(self.d.delete(OP, note=n["id"])["ok"])
        self.assertEqual(self.d.view(OP)["items"][-1]["notes"], [])

    def test_empty_note_and_viewer(self):
        self.assertFalse(self.d.note(OP, text="  ")["ok"])
        self.assertFalse(self.d.note(VIEWER, text="hello")["ok"])


class Talk(Base):
    PIECE = b"\x01\x00" * 2000

    def test_talk_and_lock(self):
        self.assertFalse(self.d.talk(OP, self.PIECE)["ok"])        # no session
        self.d.session_on(KIOSK)
        self.assertTrue(self.d.talk(OP, self.PIECE)["ok"])
        self.assertEqual(self.m.played, [self.PIECE])
        self.assertEqual(self.d.view(OP)["session"]["talker"], "Hung")
        r = self.d.talk(OP2, self.PIECE)
        self.assertEqual(r, {"ok": False, "error": "Hung is talking."})
        self.now += D.TALKER_IDLE_S + 0.1
        self.assertTrue(self.d.talk(OP2, self.PIECE)["ok"])

    def test_roles_size_rate(self):
        self.d.session_on(KIOSK)
        self.assertFalse(self.d.talk(VIEWER, self.PIECE)["ok"])
        self.assertFalse(self.d.talk(KIOSK, self.PIECE)["ok"])
        self.assertFalse(self.d.talk(OP, b"\0" * (D.TALK_PIECE_MAX + 2))["ok"])
        for _ in range(D.TALK_PER_S):
            self.assertTrue(self.d.talk(OP, self.PIECE)["ok"])
        self.assertFalse(self.d.talk(OP, self.PIECE)["ok"])
        self.now += 1.01
        self.assertTrue(self.d.talk(OP, self.PIECE)["ok"])

    def test_sound(self):
        self.d.session_on(KIOSK)
        s1 = self.m.mic()
        seq, pcm = self.d.sound(VIEWER, 0)
        self.assertEqual((seq, len(pcm)), (s1, D.PIECE_BYTES))
        self.assertEqual(self.d.sound(VIEWER, seq), (seq, b""))
        self.assertIsInstance(self.d.sound(KIOSK, 0), dict)


class Words(Base):
    def test_image_this_by_typing(self):
        t = self.say(OP, "doctor, image this for baran-pi")
        self.assertEqual((t["state"], t["reply"]), ("done", "Photo #1 · baran-pi."))
        it = self.d.view(OP)["items"][0]
        self.assertEqual((it["how"], it["machine"]), ("typed", "baran-pi"))

    def test_video_this_start_stop_and_note(self):
        t = self.say(KIOSK, "video this for 20 seconds without sound", "voice")
        self.assertEqual(t["state"], "done", t)
        self.assertIn("20 s", t["reply"])
        self.assertEqual(self.m.recording["max_s"], 20.0)
        self.assertFalse(self.m.recording["sound"])
        self.say(KIOSK, "stop video", "voice")
        t = self.say(KIOSK, "start video", "voice")
        self.assertIn("stop video", t["reply"])
        self.assertEqual(self.m.recording["max_s"], D.MAX_CLIP_S)
        self.now += 7
        t = self.say(KIOSK, "note: it slips right here", "voice")
        self.assertEqual(t["reply"], "Note on #2.")
        t = self.say(KIOSK, "stop video", "voice")
        self.assertEqual((t["state"], t["reply"]), ("done", "Saved video #2, 7 s."))
        it = self.d.view(OP)["items"][0]
        self.assertEqual((it["notes"][0]["offset_s"], it["how"]), (7.0, "voice"))

    def test_spoken_note_keeps_its_sound(self):
        self.d.capture(OP, "photo")
        self.heard = "Note, the white wire was loose."
        r = self.hub.voice.audio(OP, wav(2))
        self.assertTrue(r["ok"], r)
        n = self.d.view(OP)["items"][0]["notes"][0]
        self.assertEqual((n["text"], n["text_state"], n["has_audio"]), ("the white wire was loose", "done", True))

    def test_sound_of_other_lines_is_dropped(self):
        self.heard = "image this"
        self.hub.voice.audio(OP, wav(1))
        self.assertEqual(self.d.wavs, {})
        self.assertFalse(any(c[0] == "store" for c in self.m.calls))

    def test_stop_video_never_stops_the_machines(self):
        stops = []
        self.hub.stop_all = lambda me: stops.append(me) or {}
        self.d.capture(OP, "video", hold=True)
        self.say(OP, "stop video")
        self.say(OP, "stop recording")
        self.assertEqual(stops, [])
        self.say(OP, "stop")                                         # Hung's rule: bare stop is still STOP ALL
        self.assertEqual(len(stops), 1)

    def test_plain_photo_lines_stay_with_the_fred_grammar_when_off(self):
        acted = []
        self.hub.act = lambda me, pi, action, *a, **k: acted.append((pi, action)) or {"ok": True}
        self.say(OP, "photo of yoon-pi")
        self.assertEqual(acted, [("yoon-pi", "snapshot")])
        self.assertEqual(self.d.view(OP)["items"], [])
        self.assertIsNone(self.d.view(OP)["session"])

    def test_fred_photo_becomes_an_item_in_a_session(self):
        self.d.session_on(OP)
        self.hub.act = lambda me, pi, action, *a, **k: {"ok": True}
        self.hub.snapshots["yoon-pi"] = TINY_JPEG
        t = self.say(OP, "photo of yoon-pi")
        self.assertEqual(t["state"], "done", t)
        it = self.d.view(OP)["items"][0]
        self.assertEqual((it["source"], it["machine"]), ("fred_camera", "yoon-pi"))

    def test_viewer_is_refused(self):
        t = self.say(VIEWER, "doctor, image this")
        self.assertEqual(t["state"], "refused")

    def test_doctor_on_off(self):
        self.say(KIOSK, "doctor on", "voice")
        self.assertIsNotNone(self.d.view(OP)["session"])
        self.say(KIOSK, "doctor off", "voice")
        self.assertIsNone(self.d.view(OP)["session"])


class RoomVoice(Base):
    def setUp(self):
        super().setUp()
        self.seen = []
        real = self.hub.voice._dispatch
        self.hub.voice._dispatch = lambda me, t, intent, target: self.seen.append(dict(me)) or real(me, t, intent, target)

    def test_room_line_runs_as_the_operator_only_while_on(self):
        self.d.session_on(KIOSK)
        self.say(KIOSK, "what is the temperature on baran-pi", "voice")
        self.assertEqual(self.seen[-1]["role"], "kiosk")
        self.assertFalse(self.d.switch(KIOSK, "room_voice", True)["ok"])
        self.assertTrue(self.d.switch(OP, "room_voice", True)["ok"])
        self.assertEqual(self.d.view(OP)["session"]["room_voice"]["by"], "Hung")
        self.say(KIOSK, "what is the temperature on baran-pi", "voice")
        self.assertEqual((self.seen[-1]["role"], self.seen[-1]["user"], self.seen[-1]["login"]),
                         ("operator", "Hung via host-pi mic", "h@x"))
        self.say(OP2, "what is the temperature on baran-pi")       # other people are untouched
        self.assertEqual(self.seen[-1]["user"], "Isaac")
        self.now += D.ROOM_VOICE_S + 1
        self.d.tick()
        self.say(KIOSK, "what is the temperature on baran-pi", "voice")
        self.assertEqual(self.seen[-1]["role"], "kiosk")

    def test_ends_with_the_session(self):
        self.d.session_on(OP)
        self.d.switch(OP, "room_voice", True)
        self.d.session_off(OP)
        self.d.session_on(KIOSK)
        self.assertIsNone(self.d.view(OP)["session"]["room_voice"])


class Listener(Base):
    def test_page_is_told_why_hands_free_cannot_run(self):
        def view():
            self.d.status_at = 0          # ask the camera service again, as the hub's clock would
            self.d._refresh_status()
            return self.d.view(OP)["media"]["listen_why"]

        self.m.listen_why = "Vosk is not installed."
        self.assertEqual(view(), "Vosk is not installed.")
        self.m.up = False
        self.assertIsNone(view())

    def test_heard_needs_listen_and_the_wake_word(self):
        self.assertFalse(self.d.heard(KIOSK, "doctor image this")["ok"])
        self.d.session_on(KIOSK)
        self.assertTrue(self.d.switch(KIOSK, "listen", True)["ok"])
        self.assertTrue(self.m.listening)
        self.assertFalse(self.d.heard(OP, "doctor image this")["ok"])        # only the kiosk door
        self.assertTrue(self.d.heard(KIOSK, "image this").get("ignored"))    # no wake word: conversation
        r = self.d.heard(KIOSK, "doctor, image this")
        self.assertTrue(r["ok"], r)
        it = self.d.view(OP)["items"][0]
        self.assertEqual((it["how"], it["who"]), ("room", "host-pi mic"))
        self.assertEqual(self.d.view(OP)["session"]["last_heard"], "doctor, image this")

    def test_stop_rule(self):
        stops = []
        self.hub.stop_all = lambda me: stops.append(me) or {}
        self.d.session_on(KIOSK)
        self.d.switch(KIOSK, "listen", True)
        self.d.heard(KIOSK, "and then I stop the fan")
        self.assertEqual(stops, [])
        self.d.heard(KIOSK, "stop")                    # hands-free: a lone "stop" does nothing
        self.d.heard(KIOSK, "Stop all.")
        self.d.heard(KIOSK, "stop hung-pi")
        self.d.heard(KIOSK, "please stop all machines now")
        self.assertEqual(stops, [])
        self.d.heard(KIOSK, "Stop all machines.")
        self.assertEqual(len(stops), 1)
        self.d.heard(KIOSK, "doctor, stop")            # with the wake word the usual stop words work
        self.assertEqual(len(stops), 2)

    def test_listen_times_out(self):
        self.d.session_on(KIOSK)
        self.d.switch(KIOSK, "listen", True)
        self.d.capture(KIOSK, "video", hold=True)                  # keeps the session itself alive
        self.now += D.LISTEN_S + 1
        self.d.tick()
        self.assertFalse(self.d.view(OP)["session"]["listen"])
        self.assertFalse(self.m.listening)


if __name__ == "__main__":
    unittest.main()

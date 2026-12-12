"""fred-doctor (fleet/doctor/media.py) with generated devices (--fake): real HTTP, real ffmpeg, no camera or mic.
Skipped on a machine without ffmpeg."""
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import wave

from fleet.doctor import contract as D
from fleet.doctor import media, pipes
from fleet.doctor.client import MediaClient

FFMPEG = pipes.find_ffmpeg()


def wait_for(fn, timeout=10.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class PureTests(unittest.TestCase):
    def test_split_jpegs(self):
        def jpg(body, header=b""):          # SOI, header blocks, "picture data starts" block, data, EOI
            return b"\xff\xd8" + header + b"\xff\xda\x00\x02" + body + b"\xff\xd9"
        thumb = b"\xff\xe1\x00\x0c\xff\xd8tiny\xff\xd9\x00\x00"     # a block holding a whole little picture
        a, b = jpg(b"AAA"), jpg(b"BB", thumb)
        # the real webcam leaves junk between pictures; they must still come out one by one
        buf = bytearray(b"junk" + a + b"\x93\xd9B4\xff\x00" + b + b"\x00\x00\x00" + a[:6])
        self.assertEqual(pipes.split_jpegs(buf), [a, b])
        self.assertEqual(bytes(buf), a[:6])
        buf += a[6:]
        self.assertEqual(pipes.split_jpegs(buf), [a])
        broken = bytearray(b"\xff\xd8not a picture" + b)
        self.assertEqual(pipes.split_jpegs(broken), [b])

    def test_byte_range(self):
        self.assertEqual(media.byte_range("bytes=0-9", 100), (0, 9))
        self.assertEqual(media.byte_range("bytes=90-", 100), (90, 99))
        self.assertEqual(media.byte_range("bytes=-10", 100), (90, 99))
        self.assertEqual(media.byte_range("bytes=50-500", 100), (50, 99))
        self.assertIs(media.byte_range("bytes=100-", 100), False)
        self.assertIsNone(media.byte_range(None, 100))
        self.assertIsNone(media.byte_range("lines=1-2", 100))

    def test_tones(self):
        for name in D.TONES:
            pcm = pipes.tone(name)
            self.assertTrue(len(pcm) > 1000 and len(pcm) % 2 == 0, name)
        self.assertEqual(pipes.tone("nope"), b"")

    def test_gate_keeps_speaker_sound_from_callers(self):
        gated = [False]
        mic = pipes.Mic(lambda: gated[0], fake=True)
        mic._piece(b"\x01\x00" * 1600)
        gated[0] = True
        mic._piece(b"\x02\x00" * 1600)
        gated[0] = False
        mic._piece(b"\x03\x00" * 1600)
        seq, pcm = mic.after(0, 0)
        self.assertEqual(seq, 3)
        self.assertEqual(pcm, b"\x01\x00" * 1600 + b"\x03\x00" * 1600)
        self.assertEqual(mic.after(3, 0), (3, b""))
        self.assertEqual(mic.after(99, 0)[0], 3)          # a caller from before a restart


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="fred-doctor-test-")
        cls.svc = media.Media(cls.tmp, fake=True, ffmpeg=FFMPEG, close_after=0.2)
        cls.srv = media.serve(cls.svc, 0)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.c = MediaClient(f"http://127.0.0.1:{cls.srv.server_address[1]}")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.svc.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.assertTrue(self.c.open()["ok"])
        wait_for(lambda: self.c.status()["camera"] == "on", what="camera on")

    def new_id(self):
        import secrets
        return secrets.token_hex(6)

    def probe(self, name):
        r = subprocess.run([FFMPEG, "-hide_banner", "-i", f"{self.tmp}/{name}"], capture_output=True)
        return r.stderr.decode(errors="replace")

    def test_status_and_frames(self):
        s = self.c.status()
        self.assertTrue(s["ok"] and s["open"] and s["fake"])
        self.assertIsNone(s["recording"])
        live, full = self.c.frame("live"), self.c.frame("full")
        self.assertTrue(live.startswith(b"\xff\xd8") and full.startswith(b"\xff\xd8"))
        try:
            from PIL import Image
            import io
            self.assertEqual(Image.open(io.BytesIO(live)).size, D.LIVE_SIZE)
            self.assertEqual(Image.open(io.BytesIO(full)).size, D.CAMERA_SIZE)
        except ImportError:
            pass

    def test_sound_long_poll(self):
        seq, pcm = self.c.sound(0, 1.0)
        self.assertGreater(seq, 0)
        seq2, pcm2 = self.c.sound(seq, 1.0)
        self.assertGreater(seq2, seq)
        self.assertEqual(len(pcm2) % D.PIECE_BYTES, 0)
        self.assertTrue(pcm2)

    def test_speaking_gates_the_mic(self):
        seq, _ = self.c.sound(0, 1.0)
        r = self.c.speak(b"\x00\x00" * D.SOUND_RATE)          # one second
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["playing_s"], 1.0, delta=0.2)
        self.assertTrue(self.c.status()["speaking"])
        time.sleep(0.25)
        seq2, pcm = self.c.sound(seq + 2, 0.3)                 # pieces made while the speaker plays
        self.assertGreater(seq2, seq)
        self.assertEqual(pcm, b"")
        wait_for(lambda: not self.svc.speaker.gated(), what="gate open")
        seq3, _ = self.c.sound(0, 0.2)
        self.assertTrue(wait_for(lambda: self.c.sound(seq3, 1.0)[1], what="sound again"))

    def test_photo(self):
        i = self.new_id()
        r = self.c.capture(i, "photo", at=time.time() - 1)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["file"], f"{i}.jpg")
        st, headers, body = self.c.file(r["file"])
        self.assertEqual((st, headers["Content-Type"], len(body)), (200, "image/jpeg", r["bytes"]))
        self.assertTrue(body.startswith(b"\xff\xd8"))

    def test_video_with_sound_and_ranges(self):
        i = self.new_id()
        self.assertTrue(self.c.capture(i, "video", seconds=None, sound=True)["ok"])
        self.assertEqual(self.c.status()["recording"]["id"], i)
        self.assertFalse(self.c.capture(self.new_id(), "audio")["ok"])           # one at a time
        self.assertTrue(self.c.capture(self.new_id(), "photo")["ok"])            # a photo is fine meanwhile
        time.sleep(1.5)
        r = self.c.stop_capture(i)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["file"], f"{i}.mp4")
        self.assertTrue(r["has_sound"])
        self.assertGreater(r["duration_s"], 1.2)
        info = self.probe(r["file"])
        self.assertIn("Video: h264", info)
        self.assertIn("Audio: aac", info)
        self.assertIsNone(self.c.status()["recording"])
        self.assertEqual(self.c.status()["done"][-1]["id"], i)
        self.assertEqual(self.c.stop_capture(i)["file"], r["file"])              # asking again gives the same result
        st, headers, body = self.c.file(r["file"], "bytes=0-99")
        self.assertEqual((st, len(body)), (206, 100))
        self.assertEqual(headers["Content-Range"], f"bytes 0-99/{r['bytes']}")
        self.assertIn(b"moov", self.c.file(r["file"], "bytes=0-4095")[2])        # faststart: index at the front
        self.assertEqual(self.c.file(r["file"], f"bytes={r['bytes']}-")[0], 416)
        self.assertFalse(list(self.svc.dir.glob(".*")))                           # no half-made files left

    def test_silent_video_ends_by_itself(self):
        i = self.new_id()
        self.assertTrue(self.c.capture(i, "video", seconds=1.0, sound=False)["ok"])
        done = wait_for(lambda: [d for d in self.c.status()["done"] if d["id"] == i], what="clip done")[0]
        self.assertTrue(done["ok"], done)
        self.assertFalse(done["has_sound"])
        self.assertNotIn("Audio:", self.probe(done["file"]))

    def test_audio(self):
        i = self.new_id()
        self.assertTrue(self.c.capture(i, "audio", seconds=0.6)["ok"])
        done = wait_for(lambda: [d for d in self.c.status()["done"] if d["id"] == i], what="audio done")[0]
        self.assertTrue(done["ok"] and done["has_sound"], done)
        with wave.open(f"{self.tmp}/{done['file']}") as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth()), (D.SOUND_RATE, 1, 2))
            self.assertGreater(w.getnframes(), D.SOUND_RATE * 0.3)

    def test_store_delete_and_names(self):
        i = self.new_id()
        self.assertTrue(self.c.store(f"{i}.wav", b"RIFFxxxx")["ok"])
        self.assertEqual(self.c.file(f"{i}.wav")[2], b"RIFFxxxx")
        self.assertFalse(self.c.store("../evil.wav", b"x")["ok"])
        self.assertFalse(self.c.store(f"{i}.mp4", b"x")["ok"])
        self.assertIsNone(self.c.file("../../etc/passwd"))
        self.assertIsNone(self.c.file("trash"))
        self.assertTrue(self.c.delete(f"{i}.wav")["ok"])
        self.assertIsNone(self.c.file(f"{i}.wav"))
        self.assertTrue((self.svc.trash / f"{i}.wav").exists())
        self.assertFalse(self.c.delete("../x")["ok"])
        self.assertFalse(self.c.capture("not-an-id", "photo")["ok"])

    def test_full_storage_refuses(self):
        self.svc.cap = 1
        self.svc.used_changed()
        try:
            self.assertEqual(self.c.capture(self.new_id(), "photo")["error"], "Storage is full.")
        finally:
            self.svc.cap = D.CAP_BYTES

    def test_tone_and_bad_json(self):
        before = self.c.status()["played_bytes"]
        self.assertTrue(self.c.tone("shutter")["ok"])
        self.assertGreater(self.c.status()["played_bytes"], before)
        self.assertFalse(self.c.tone("nope")["ok"])
        self.assertFalse(self.c._json("/capture", raw=b"{not json")["ok"])

    def test_z_close_stops_recording_then_devices(self):
        i = self.new_id()
        self.assertTrue(self.c.capture(i, "audio")["ok"])
        time.sleep(0.3)
        self.assertTrue(self.c.close()["ok"])
        s = self.c.status()
        self.assertFalse(s["open"])
        self.assertEqual(s["done"][-1]["id"], i)
        self.assertIsNone(self.c.frame("live"))
        wait_for(lambda: self.c.status()["camera"] == "off" and not self.c.status()["mic"], what="devices off")
        self.assertFalse(self.c.capture(self.new_id(), "photo")["ok"])
        self.assertTrue(json.dumps(self.c.status()))


if __name__ == "__main__":
    unittest.main()

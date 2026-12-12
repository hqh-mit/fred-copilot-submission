"""The on-disk store of ready-made phrases (fleet/voice/phrase_store.py) and how fred-tts uses it at start."""

import os
import tempfile
import unittest
from pathlib import Path

from fleet.tests.test_voice_speech import FakeVoice
from fleet.voice import tts_server
from fleet.voice.phrase_store import PhraseStore, plays, text_key, voice_key

PHRASES = ["Stopped all 4 FrEDs.", "hung-pi is running.", "Fan on hung-pi set to 55 percent."]


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.voice_file = self.dir / "voice.onnx"
        self.voice_file.write_bytes(b"model")
        Path(f"{self.voice_file}.json").write_text("{}")
        self.store_dir = self.dir / "store"

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, voice):
        """What fred-tts does at start: open the store for this voice, pre-render the phrases (in this thread)."""
        speaker = tts_server.Speaker(voice, store=PhraseStore(self.store_dir, voice_key(self.voice_file)))
        speaker.prerender(PHRASES)
        return speaker

    def test_second_start_loads_from_disk_and_makes_nothing(self):
        first = FakeVoice()
        a = self.start(first)
        self.assertEqual(len(first.calls), 3)
        second = FakeVoice()
        b = self.start(second)
        self.assertEqual(second.calls, [])                       # nothing made again
        for t in PHRASES:
            self.assertEqual(b.wav(t), (a.wav(t)[0], True))      # same audio, served from the cache

    def test_new_voice_file_makes_them_again_and_drops_old_audio(self):
        self.start(FakeVoice())
        old = voice_key(self.voice_file)
        os.utime(self.voice_file, ns=(1, 1))                     # a different voice file (or a replaced one)
        again = FakeVoice()
        self.start(again)
        self.assertEqual(len(again.calls), 3)
        self.assertFalse((self.store_dir / old).exists())
        self.assertTrue((self.store_dir / voice_key(self.voice_file)).is_dir())

    def test_damaged_file_is_made_again(self):
        self.start(FakeVoice())
        key = voice_key(self.voice_file)
        (self.store_dir / key / f"{text_key(PHRASES[1])}.wav").write_bytes(b"RIFF half a file")
        again = FakeVoice()
        self.start(again)
        self.assertEqual(again.calls, [PHRASES[1]])
        self.assertTrue(plays((self.store_dir / key / f"{text_key(PHRASES[1])}.wav").read_bytes()))

    def test_file_names_never_contain_reply_text(self):
        self.start(FakeVoice())
        names = " ".join(p.name for p in self.store_dir.rglob("*"))
        self.assertNotIn("hung", names)
        self.assertNotIn("FrED", names)

    def test_unwritable_folder_turns_the_store_off_and_speech_still_works(self):
        blocker = self.dir / "file-not-folder"
        blocker.write_text("x")
        store = PhraseStore(blocker, voice_key(self.voice_file))   # can't make a folder inside a file
        self.assertFalse(store.ok)
        voice = FakeVoice()
        speaker = tts_server.Speaker(voice, store=store)
        speaker.prerender(PHRASES)
        self.assertEqual(len(voice.calls), 3)
        self.assertTrue(plays(speaker.wav(PHRASES[0])[0]))

    def test_only_our_voice_folders_are_removed(self):
        self.store_dir.mkdir()
        keep = self.store_dir / "notes"
        keep.mkdir()
        self.start(FakeVoice())
        self.assertTrue(keep.is_dir())

    def test_no_store_works_as_before(self):
        voice = FakeVoice()
        speaker = tts_server.Speaker(voice)
        speaker.prerender(PHRASES)
        self.assertEqual(len(voice.calls), 3)


if __name__ == "__main__":
    unittest.main()

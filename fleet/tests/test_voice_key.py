"""The word key (hub/static/word-key.js) must only offer words that work, and comes up for command words only."""
import re
import unittest
from pathlib import Path

from fleet.hub import quick_words as Q
from fleet.voice import grammar as G
from fleet.voice import stream_rules as R

SRC = (Path(__file__).resolve().parents[1] / "hub/static/word-key.js").read_text(encoding="utf-8")


def row(name):
    return re.findall(r'"([^"]+)"', re.search(rf'\["{name}", \[(.*?)\]', SRC).group(1))


class WordKey(unittest.TestCase):
    def test_on_and_off_words_work(self):
        for name, action in (("Off", "off"), ("On", "on")):
            for words in row(name):
                with self.subTest(words=words):
                    intent = G.parse(f"{words} the fan on isaac").intent
                    self.assertEqual(intent and intent.action, action)

    def test_every_word_can_be_heard(self):
        for name in ("Off", "On", "Part", "Which", "Also"):
            for word in " ".join(row(name)).split():
                self.assertIn(word, R.WORDS)

    def test_shown_for_command_words_not_chatter(self):
        self.assertEqual(Q.key_words("[unk] party mode"), "… party mode")
        self.assertEqual(Q.key_words("[unk] hundred barren spool"), "… hundred barren spool")
        self.assertEqual(Q.key_words("we should [unk] the a"), "")
        self.assertEqual(Q.key_words("[unk] which them"), "")


if __name__ == "__main__":
    unittest.main()

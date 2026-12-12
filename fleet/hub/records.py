"""The record cards for a spoken question (Hung, 8 Dec 2026): a plain word search over the learning log the hub
already holds. No model. A card is a finding exactly as it is written; nothing is summarised or made up.

Scoring is BM25 (a standard word-match score: rarer words count more), with the title and claim counted more than
the longer text, and a few words that mean the same here. A finding that matches too little of the question is not
shown, so "nothing on record" is an answer.
"""
from __future__ import annotations

import collections
import math
import re

SHOWN = 3
MIN_SHARE = 0.34          # of the question's weight (rare words weigh more) a finding must match to be shown
NEAR_BEST = 0.45          # and its score, against the best one's

_STOP = frozenset("""a about am an and any are as at be been but by can could did do does enough for from get gets had
has have how i if in into is it its long many me much my of on or our over so than that the their them then there
these they this to us was we were what when where which who why will with would you your happen happens take takes
use using work working""".split())

# Said one way, written another. One direction: the question's word also looks for these.
_SAME = {
    "fast": ("fastest", "speed", "word", "token"), "slow": ("speed", "second"), "speed": ("word", "token"),
    "hot": ("hottest", "temperature", "heat", "throttle"), "hottest": ("hot", "temperature"), "heat": ("temperature", "hot"),
    "temperature": ("c", "heat"), "overshoot": ("over", "reached", "cutoff", "target"), "highest": ("limit", "allow"),
    "thin": ("diameter", "fiber", "thickens"), "thick": ("diameter", "fiber"), "fiber": ("diameter",),
    "diagnose": ("fault", "look", "unknown"), "restart": ("reboot",), "reboot": ("restart",),
    "sensor": ("gauge", "thermistor"), "cost": ("bom", "price"), "material": ("bom",), "bill": ("bom",),
    "voice": ("spoken", "speech"), "speaker": ("piper", "spoke", "reply"), "recognition": ("recogniser",),
    "gpu": ("v3d",), "model": ("27b", "9b", "4b"), "language": ("27b", "9b", "4b", "qwen"), "wifi": ("eduroam",),
    "log": ("login",), "camera": ("vision",), "board": ("pcb",), "button": ("press",), "scored": ("score", "run"),
    "wrong": ("fault",), "answer": ("reply",), "cool": ("cooling", "freeze"), "memory": ("ram", "free", "gb"),
}
_NUMBERS = {"twenty seven b": "27b", "twenty-seven b": "27b", "27 b": "27b", "four b": "4b", "4 b": "4b",
            "nine b": "9b", "9 b": "9b", "wi-fi": "wifi", "wi fi": "wifi", "bill of materials": "bom",
            "hot end": "nozzle heater", "fibre": "fiber"}


def _stem(w: str) -> str:
    for end, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", "e"), ("s", "")):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            return w[:-len(end)] + keep
    return w


def words(text: str) -> list:
    text = str(text or "").lower().replace("’", "'")
    for said, written in _NUMBERS.items():
        text = text.replace(said, written)
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", re.sub(r"'s\b", "", text)) if w not in _STOP]


def _terms(question: str) -> list:
    """One group per word of the question: the word itself, and what else it may be written as."""
    out = []
    for w in dict.fromkeys(words(question)):
        also = next((v for k, v in _SAME.items() if _stem(k) == w), ())
        out.append((w, tuple(_stem(a) for a in also)))
    return out


class Index:
    def __init__(self, findings: list):
        self.docs = []
        for f in findings:
            if f.get("status") in ("replaced", "withdrawn") or not f.get("claim"):
                continue
            tags = " ".join(str(t) for t in f.get("tags") or [])
            tf = collections.Counter(words(f.get("title")) * 3 + words(f.get("claim")) * 3 + words(tags)
                                     + words(f.get("note")) + words(f.get("why")))
            self.docs.append((f, tf, sum(tf.values()) or 1))
        self.average = sum(n for _, _, n in self.docs) / max(1, len(self.docs))
        self.df = collections.Counter(w for _, tf, _ in self.docs for w in tf)

    def _weight(self, w) -> float:
        return math.log(1 + (len(self.docs) - self.df[w] + 0.5) / (self.df[w] + 0.5))

    def search(self, question: str, k: int = SHOWN) -> list:
        """The findings that answer to the question, best first; [] when none matches enough of it."""
        terms = _terms(question)
        whole = sum(self._weight(w) for w, _ in terms)
        found = []
        for f, tf, n in self.docs:
            score = matched = 0.0
            for word, also in terms:
                best = share = 0.0
                for w, worth in ((word, 1.0), *((a, 0.5) for a in also)):
                    if tf[w]:
                        part = tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * n / self.average))
                        best = max(best, worth * part * self._weight(w))
                        share = max(share, worth)             # a same-meaning word covers half of the asked one
                score += best
                matched += share * self._weight(word)
            if score and matched >= MIN_SHARE * whole:
                found.append((score, f.get("date") or "", f))
        found.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [f for score, _, f in found[:k] if score >= NEAR_BEST * found[0][0]]


def card(f: dict) -> dict:
    """What the screen gets of one finding."""
    return {k: str(f.get(k) or "") for k in ("id", "title", "claim", "value", "method", "date", "note", "why")}

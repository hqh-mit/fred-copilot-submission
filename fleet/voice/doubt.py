"""When Talk isn't sure, it asks instead of acting (Hung, 8 Dec 2026). Two kinds of doubt:

- the words: a level change with words that don't belong in one, or a sentence with one piece missing (the number,
  which setting, up or down, which FrED), which Talk asks for and then adds to the sentence;
- the sound: the voice barely louder than the room, or the same clip heard differently when it is played a little
  faster.

The recogniser's own confidence score is not used: on computer-made voices (jarvis, 8 Dec) right and wrong hearings
scored the same. Pure Python, no model. Stop and Off never come here: they act at once.
"""
from __future__ import annotations

import array
import math
import re
import sys

from fleet.voice import contract as C
from fleet.voice import grammar as G

# Every word a level change may be made of, once the FrEDs' names and the numbers are taken out.
_OK = frozenset(w for p in (
    *(w for s in C.SETTINGS.values() for w in s.words), *C.SMALL_WORDS, *C.BIG_WORDS,
    *G._UP_STRONG, *G._DOWN_STRONG, *G._UP_WEAK, *G._DOWN_WEAK, *G._IMPLIED,
    "set turn make put change to at by the a on for of it pi pie percent degrees degree celsius rpm millimetres",
    "millimeters microns speed power target max maximum full more",
) for w in p.split())

NOISY_DB = 9.0                  # voice less than this above the room: ask before changing a level
_WINDOW = C.STT_SAMPLE_RATE // 20          # 50 ms
WARPS = (1.07,)                 # the clip played a little faster for a second hearing (slower added little)

SETTING_ASK = "Which one: heater, fan, spool or extruder?"
# What the grammar says when one piece is missing -> (the piece, what Talk asks)
_GAPS = {
    "No number heard.": ("number", "What number?"),
    "Which setting? Say fan, spool, extruder or heater.": ("setting", SETTING_ASK),
    "Up or down?": ("direction", "Up or down?"),
}


def clean(text: str) -> bool:
    """Is every word of this line one a level change is made of, with at most one number?"""
    _, rest = G._machines_in(G.normalise(text))
    toks = G._numbers(rest.split())
    return sum(isinstance(t, float) for t in toks) <= 1 and all(isinstance(t, float) or t in _OK for t in toks)


def gap(text: str, parse=G.parse) -> tuple | None:
    """(missing piece, question) for a tidy sentence the grammar can't act on, else None. Room talk has other words
    in it, so it is never questioned."""
    p = parse(text)
    found = _GAPS.get(p.reason) if p.intent is None else None
    return found if found and clean(text) else None


def fill(piece: str, line: str, reply: str, parse=G.parse) -> str | None:
    """The first sentence with the short answer put in, or None when the reply doesn't answer the question."""
    line, reply = G.normalise(line), G.normalise(reply)
    if not reply:
        return None
    if piece == "fred":
        if reply not in C.MACHINE_ALIASES:
            return None
        tries = [f"{line} on {reply}"]
    elif piece == "direction":
        if reply not in ("up", "down"):
            return None
        tries = [f"{line} {reply}"]
    elif piece == "number":
        words = re.sub(r"^(?:to|at) ", "", re.sub(r" (?:percent|degrees|rpm)$", "", reply)).split()
        if not words or [type(t) for t in G._numbers(words)] != [float]:
            return None
        tries = [f"{line} to {' '.join(words)}"]
    else:
        said = re.sub(r"^the ", "", reply)
        if len(G._settings_in(said)) != 1 or not any(said == w for s in C.SETTINGS.values() for w in s.words):
            return None
        tries = [re.sub(r"\bit\b", said, line, count=1)] if re.search(r"\bit\b", line) else []
        tries += [f"{said} {line}", f"{line} {said}"]
    for t in tries:
        if parse(t).intent is not None or gap(t, parse):
            return t
    return None


# ---------------------------------------------------------------- the sound
def _samples(pcm: bytes) -> array.array:
    a = array.array("h", pcm[:len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    return a


def margin_db(pcm: bytes) -> float | None:
    """How far the voice is above the room in one clip, in dB: the loud 50 ms pieces against the quiet ones (the page
    keeps a bit of sound before and after each sentence). None for a clip too short to say."""
    a = _samples(pcm)
    levels = sorted(math.sqrt(sum(v * v for v in a[i:i + _WINDOW]) / _WINDOW)
                    for i in range(0, len(a) - _WINDOW + 1, _WINDOW))
    if len(levels) < 8:
        return None
    return 20 * math.log10(max(levels[len(levels) * 9 // 10], 1.0) / max(levels[len(levels) // 10], 1.0))


def warp(pcm: bytes, k: float) -> bytes:
    """The same clip a little faster (k > 1) or slower."""
    a = _samples(pcm)
    out = array.array("h", (a[min(int(i * k), len(a) - 1)] for i in range(int(len(a) / k)))) if a else a
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()

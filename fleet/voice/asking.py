"""The two openings that aren't commands (Hung, 8 Dec 2026): "question ..." brings up record cards, "task ..." goes
to the 27B. A sentence that reads like a question ("why ...", "what did we ...") brings up cards too, when a record
matches it. Everything else Talk hears stays a command. Pure Python.

A sentence that opens this way is words for the search or the model, even when it mentions stopping ("question why
did hung pi stop"). The one exception: when what follows is nothing but a Stop ("task stop all"), it stops.
"""
from __future__ import annotations

import re

from fleet.voice import contract as C

KINDS = ("question", "task")
_OPENING = re.compile(r"^\W*(?:(?:hey|ok|okay|um|uh|a|new|fred)\W+)?(question|task)\b\W*(.*)$", re.I | re.S)
_STOP_VERBS = frozenset(("stop", "halt", "abort", "emergency", "kill", "shut"))
_STOP_REST = _STOP_VERBS | frozenset("all everything the machines now please it down off pi pie fred freds".split()) \
    | {w for alias in C.MACHINE_ALIASES for w in alias.split()}


# Question words (the fast recogniser's list has them all, stream_rules.WORDS).
OPENERS = ("why", "what", "how", "which", "does", "did")
_LEAD = frozenset(("hey", "ok", "okay", "um", "uh", "so", "and", "fred"))
_NAMES = frozenset(w for alias in C.MACHINE_ALIASES for w in alias.split()) - {"pi", "pie"}
# "what/how/which" about the machines as they are now: the status commands answer those, not the records.
_FLEET = frozenset("status state online offline machines freds everything".split())
_READINGS = frozenset("temperature temp hot running doing fan heater spool extruder diameter speed rpm trip tripped "
                      "wrong happening ready".split())
SHORT_ASK = 6      # a reading is asked for in few words ("what's the heater at"); a longer sentence is about the project


def guess(text: str) -> bool:
    """Reads like a question for the records, said without the word "question"."""
    said = re.findall(r"[a-z]+(?:'[a-z]+)?", str(text or "").lower())
    if said and said[0] in _LEAD:
        said = said[1:]
    if len(said) < 3:
        return False
    first, words = said[0].split("'")[0], set(said)
    if first not in OPENERS:
        return False
    if first == "why":
        return True
    if words & _NAMES:
        return False
    if first in ("does", "did"):
        return True
    return not (words & _FLEET or (words & _READINGS and len(said) <= SHORT_ASK and "we" not in words))


def opening(text: str) -> tuple | None:
    """("question" or "task", the rest of the sentence), or None. The rest is "" for the word said on its own."""
    m = _OPENING.match(str(text or ""))
    return (m.group(1).lower(), " ".join(m.group(2).split()).strip(" .,:;!")) if m else None


def bare_stop(text: str) -> bool:
    """Nothing but a Stop: "stop", "stop all", "stop hung pi"."""
    said = re.findall(r"[a-z]+", str(text or "").lower())
    return bool(_STOP_VERBS & set(said)) and set(said) <= _STOP_REST

"""One sentence that names several FrEDs or several parts: "start all", "start hung pi and baran pi", "start hung pi
with fan and extruder", "heater and fan off on all", "set heater to 100 and fan to 50 on yoon pi".

Pure Python, no model. parse() returns None for anything else (a single command goes to grammar.py as before), so a
word it doesn't know, a question or a "not" is never read as a combined command. It only says what was asked: who may
do it, and the spoken yes before anything is switched on, are fleet/hub/voice_many.py's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fleet.core import api
from fleet.voice import contract as C
from fleet.voice import grammar as G

PART_OF = {"temp_c": "heater", "fan_pct": "fan", "spool_pct": "spool", "extruder_rpm": "extruder"}
KEY_OF = {v: k for k, v in PART_OF.items()}
NAME_FREDS = "Name the FrEDs, or say all."

_ALL_PARTS = ("all the parts", "all parts", "every part")
_PHRASES = (   # longest first within the substitution below
    ("turn on", "ON"), ("switch on", "ON"), ("power on", "ON"), ("enable", "ON"),
    ("turn off", "OFF"), ("switch off", "OFF"), ("shut off", "OFF"), ("stop", "OFF"), ("kill", "OFF"),
    ("disable", "OFF"), ("deactivate", "OFF"), ("shut down", "OFF"), ("power down", "OFF"), ("activate", "ON"),
    ("fire up", "START"), ("start", "START"), ("begin", "START"), ("run", "START"),
    ("set", "SET"), ("put", "SET"), ("change", "SET"), ("power up", "ON"),
    ("turn up", "UP"), ("raise", "UP"), ("increase", "UP"),
    ("turn down", "DOWN"), ("lower", "DOWN"), ("decrease", "DOWN"), ("reduce", "DOWN"),
)
_JOIN = ("and", "then", "plus", "with", "also")
_UNITS = {"degrees": "DEG", "degree": "DEG", "celsius": "DEG"}
_FILLER = frozenset((
    "the", "a", "an", "of", "for", "in", "turn", "switch", "rpm", "millimetres", "millimeters",
    "pi", "pie", "pis", "pies", "fred", "freds", "machine", "machines", "both", "too", "please", "now", "it", "them",
    "their", "each", "level", "speed", "power",
))


@dataclass(frozen=True)
class Many:
    machines: tuple = ()          # FrED names, in contract.MACHINES order
    on: tuple = ()                # parts to switch on, in api.PARTS order (the heater first: it is Start)
    off: tuple = ()               # parts to switch off
    levels: tuple = ()            # ((setting key, value), ...)
    nudges: tuple = ()            # ((setting key, change), ...): "raise the heater and fan"
    refuse: str | None = None     # it is a combined line, but this is wrong with it


def _sub(text: str, phrase: str, token: str) -> str:
    return re.sub(r"(?<![a-z0-9.~:_-])" + re.escape(phrase) + r"(?![a-z0-9])", f" {token} ", text)


def _tokens(norm: str):
    """The line as a list of (kind, value), or None when a word in it isn't part of this little language."""
    t = f" {norm} "
    for p in _ALL_PARTS:
        t = _sub(t, p, "~parts")
    for word, key in G._SETTING_WORDS:
        if "motor" in word:                   # "spool motor" is the spool alone, not "motor" (both of them)
            t = _sub(t, word, "~set:" + key)
    for p in ("all the motors", "all motors", "motors", "motor"):
        t = _sub(t, p, "~motors")
    for alias in sorted(C.MACHINE_ALIASES, key=len, reverse=True):
        t = _sub(t, alias, "~pi:" + C.MACHINE_ALIASES[alias])
    for word in sorted(C.ALL_WORDS, key=len, reverse=True):
        t = _sub(t, word, "~every" if word == "everything" else "~all")
    for word, key in G._SETTING_WORDS:
        t = _sub(t, word, "~set:" + key)
    t = _sub(t, "heating", "~set:temp_c")
    for phrase, verb in sorted(_PHRASES, key=lambda p: len(p[0]), reverse=True):
        t = _sub(t, phrase, "~verb:" + verb)
    out = []
    for w in G._numbers(t.split()):
        if isinstance(w, float):
            out.append(("num", w))
        elif w.startswith("~"):
            kind, _, value = w[1:].partition(":")
            out.append((kind, value))
        elif w in _JOIN:
            out.append(("and", w))
        elif w in ("on", "off", "up", "down"):
            out.append(("bare", w.upper()))
        elif w in ("to", "at", "by"):
            out.append(("by" if w == "by" else "to", w))
        elif w in _UNITS:
            out.append(("deg", w))
        elif w == "percent":
            out.append(("pct", w))
        elif w not in _FILLER:
            return None
    # "off the heater on yoon pi": an "on" in front of a FrED is only a place when the line already says what to do
    places = [i for i, tok in enumerate(out[:-1]) if tok == ("bare", "ON") and out[i + 1][0] in ("pi", "all", "every")]
    told = any(k in ("verb", "num") for k, _ in out) or \
        any(k == "bare" and i not in places for i, (k, _) in enumerate(out))
    return [tok for i, tok in enumerate(out) if not (told and i in places)]


def _segments(tokens):
    """The tokens cut at "and", "then", "with": each piece's verb, settings and number."""
    out, cur = [], []
    for tok in tokens + [("and", "")]:
        if tok[0] != "and":
            cur.append(tok)
            continue
        keys = []
        if any(a == ("verb", "START") and b[0] == "pi" for a, b in zip(cur, cur[1:])):
            keys.append("temp_c")           # "start hung pi fan and spool": starting a FrED is its heater
        for kind, v in cur:
            keys += [v] if kind == "set" else list(KEY_OF.values()) if kind == "parts" else \
                ["spool_pct", "extruder_rpm"] if kind == "motors" else []
        verb = next((v for k, v in cur if k == "verb"), None) or next((v for k, v in cur if k == "bare"), None)
        seg = {"verb": verb, "said": verb is not None, "keys": list(dict.fromkeys(keys)),
               "nums": [v for k, v in cur if k == "num"], "deg": any(k == "deg" for k, _ in cur),
               "to": any(k == "to" for k, _ in cur), "pct": any(k == "pct" for k, _ in cur)}
        if seg["said"] or seg["keys"] or seg["nums"]:
            out.append(seg)
        cur = []
    return out


def _fill(segs):
    """A piece without a verb takes the one before it ("turn on heater and fan"), else the one after ("heater and
    fan off"). "fan and spool to 40" gives both the number: same unit only."""
    last = None
    for s in segs:
        if s["verb"]:
            last = s["verb"]
        else:
            s["verb"] = last or ("SET" if s["nums"] else None)
    nxt = None
    for s in reversed(segs):
        if s["verb"]:
            nxt = s["verb"]
        else:
            s["verb"] = nxt
    for a, b in reversed(list(zip(segs, segs[1:]))):
        after = b["verb"] in ("UP", "DOWN") and not a["said"]         # "fan and spool down by 10": the verb came last
        def units(keys):          # "percent" counts for the stepper too (grammar.in_setting_units)
            return {"%" if b["pct"] and k == "extruder_rpm" else C.SETTINGS[k].unit for k in keys}

        if a["keys"] and not a["nums"] and b["nums"] and b["keys"] and (not b["said"] or after) and \
                units(a["keys"]) == units(b["keys"]):
            a["nums"], a["to"], a["pct"] = list(b["nums"]), b["to"], b["pct"]


def _collect(segs):
    """(parts on, parts off, levels, nudges, what is wrong or None)."""
    on, off, levels, nudges = [], [], {}, {}
    for s in segs:
        verb, keys, nums = s["verb"], s["keys"], s["nums"]
        if verb == "START" and not keys and s["said"]:
            keys = ["temp_c"]                                   # "start hung pi" is the heater
        if len(nums) > 1:
            return on, off, levels, nudges, "One number for each setting."
        if nums and not keys and s["deg"]:
            keys = ["temp_c"]
        if nums and not keys:
            return on, off, levels, nudges, "Which setting is that number for?"
        if nums and s["pct"] and "temp_c" in keys:
            return on, off, levels, nudges, G.HEATER_PERCENT
        if verb in ("UP", "DOWN") and not (nums and s["to"]):    # "raise ... to 100" is a level, below
            sign = 1 if verb == "UP" else -1
            for k in keys:
                nudges[k] = sign * (G.in_setting_units(k, nums[0], s["pct"]) if nums else C.SETTINGS[k].step)
            continue
        if verb in ("START", "ON", "OFF"):
            if any(k not in PART_OF for k in keys):
                return on, off, levels, nudges, "The diameter has no on or off."
            if verb == "OFF" and nums:
                return on, off, levels, nudges, "Off or a number, not both."
            (off if verb == "OFF" else on).extend(PART_OF[k] for k in keys)
        elif verb == "SET" and keys and not nums:
            return on, off, levels, nudges, "No number heard."
        for k in keys if nums else ():
            s_, value = C.SETTINGS[k], G.in_setting_units(k, nums[0], s["pct"])
            if not s_.lo <= value <= s_.hi:
                return on, off, levels, nudges, f"Out of range: {s_.name} is {s_.lo:g} to {s_.hi:g} {s_.say_unit}."
            levels[k] = value
    if set(on) & set(off):
        return on, off, levels, nudges, "On or off?"
    if set(nudges) & set(levels):
        return on, off, levels, nudges, "One change for each setting."
    return on, off, levels, nudges, None


def parse(text: str) -> Many | None:
    norm = G.normalise(text)
    if not norm or norm.split()[0] in G._QUESTION_START:
        return None
    cut = re.split(r"\b(?:except|but not)\b", norm)
    if len(cut) > 2:
        return None
    left_out, tokens = [], _tokens(cut[0])
    if tokens is None:
        return None
    if len(cut) == 2:
        tail = _tokens(cut[1])
        left_out = [v for k, v in tail or () if k == "pi"]
        if not left_out or any(k not in ("pi", "and") for k, _ in tail):
            return None
    names = list(dict.fromkeys(v for k, v in tokens if k == "pi"))
    everyone = any(k == "all" for k, _ in tokens)
    if any(k == "every" for k, _ in tokens):                    # "everything": all FrEDs, or every part of the named
        verbs = [v for k, v in tokens if k in ("verb", "bare")]
        if names or everyone:
            tokens = [("parts", "") if k == "every" else (k, v) for k, v in tokens]
        else:
            everyone = True
            if "START" not in verbs:
                tokens = [("parts", "") if k == "every" else (k, v) for k, v in tokens]
    segs = _segments(tokens)
    if not segs:
        return None
    _fill(segs)
    if any(s["verb"] is None for s in segs):
        return None
    on, off, levels, nudges, wrong = _collect(segs)
    asked = {k for s in segs for k in s["keys"]} | set(levels) | {KEY_OF[p] for p in on + off}   # right or wrong
    starts = any(s["verb"] in ("START", "ON") for s in segs)
    combined = len(names) > 1 or len(asked) > 1 or bool(left_out) or (everyone and starts) or \
        wrong == G.HEATER_PERCENT                     # say why, instead of ignoring the line
    if not combined or not (asked or wrong):
        return None
    # "fan on hung and heater on baran" would mix the two up: one list of FrEDs per sentence.
    kinds = [k for k, _ in tokens if k in ("pi", "set", "parts", "motors")]
    places = [i for i, k in enumerate(kinds) if k == "pi"]
    if places and any(k != "pi" for k in kinds[places[0]:places[-1]]):
        wrong = "One list of FrEDs in a sentence."
    if off and not (on or levels or nudges or names):
        everyone = True                              # off is the safe direction: no FrED named means all of them
    pis = tuple(p for p in C.MACHINES if (everyone or p in names) and p not in left_out)
    if not pis:
        wrong = wrong or NAME_FREDS
    return Many(machines=pis, on=tuple(p for p in api.PARTS if p in on), off=tuple(p for p in api.PARTS if p in off),
                levels=tuple((k, levels[k]) for k in C.SETTINGS if k in levels),
                nudges=tuple((k, nudges[k]) for k in C.SETTINGS if k in nudges), refuse=wrong)

#!/usr/bin/env python3
"""Number reader for the non-LLM (decision tree) baseline.

read(text) turns one question paragraph into the 13 features defined in FEATURES.md.
It extracts stated numbers only. It never looks at the answer, the choices, the fault
name, or text-only clues (soft fiber, new stick, loose winding, rising trends).

Usage: python3 read_questions.py [--v2]  -> writes questions_features[_v2].csv (55 items each).
Only the `id` and `question` fields of each JSON line are read.
"""
import csv
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("FRED_QUESTIONS", "/mnt/models/fred-llm/olmicro/data")
import sys
V2 = "--v2" in sys.argv   # v2 answer key (council + Hung, 4 Dec 2026): one thermistor, 5 new questions
INPUTS = [os.path.join(DATA, "fred_shots%s.jsonl" % ("_v2" if V2 else "")),
          os.path.join(DATA, "fred_actions%s.jsonl" % ("_v2" if V2 else ""))]
OUT_CSV = os.path.join(HERE, "questions_features%s.csv" % ("_v2" if V2 else ""))

FEATURES = ["d_ratio", "spread", "zero_frac", "setpoint_c", "set_minus_recipe",
            "t1_minus_set", "t2_minus_set", "duty", "feed_rpm", "spool_set",
            "spool_err", "fan_pct", "hand_ratio"]

N = r"(\d+(?:\.\d+)?|\.\d+)"          # a number
DEC = r"(\d*\.\d+)"                    # a decimal (diameters, rpm readings)
WORDS = r"(?:\s+(?:[a-z,()]+|\d+))*?"  # a short gap of words / integers, no decimals
NUM_WORDS = {"ten": 10.0, "hundred": 100.0, "twenty": 20.0, "fifty": 50.0}
DEFAULT_SETPOINT = 95.0


def _f(s):
    return float(s)


def _num_word(s):
    s = s.lower()
    return NUM_WORDS[s] if s in NUM_WORDS else float(s)


def _sentences(text):
    """Split on sentence-ending periods (not decimal points)."""
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s]


# ---------------------------------------------------------------- diameter
HAND_RE = re.compile(r"\b(?:micrometer|calipers?|caliper check|hand measurement)\b[^.;]*?"
                     + DEC + r"\s*mm", re.I)

TARGET_RES = [re.compile(r"\btarget(?:\s+is|\s+of)?\s+" + DEC, re.I),
              re.compile(DEC + r"\s*mm\s+target\b", re.I)]

# Current diameter range: "swings 0.33 to 0.37 mm", "jump between 0.28 and 0.40 mm",
# "the other four read 0.34 to 0.36 mm", "those sit at 0.38 to 0.39 mm".
# Ranges with no trailing "mm" or after "held"/"before" are history and not matched.
RANGE_RE = re.compile(r"\b(?:swings?|scatters?|wanders?|noisy|between|reads?|sit(?:s)?\s+at)"
                      r"(?:\s+from)?[,\s]+" + DEC + r"\s*(?:mm\s*)?(?:to|and)\s+" + DEC + r"\s*mm",
                      re.I)
MEAN_RE = re.compile(r"\bmean of\s+" + DEC, re.I)
WANDER_PCT_RE = re.compile(r"\bwanders?\s+(?:about\s+|by\s+)?" + N + r"\s*%", re.I)
WANDER_MM_RE = re.compile(r"\bwanders?\s+(?:about\s+|by\s+)?" + DEC + r"\s*mm", re.I)
# Camera / measured diameter: a diameter keyword, a short gap, optional "from X to", then Y mm.
DIAM_RE = re.compile(r"\b(?:camera|diameter|measured|fiber|frames that do read)\b" + WORDS
                     + r"\s+(?:from\s+" + DEC + r"\s*(?:mm\s+)?to\s+)?" + DEC + r"\s*mm\b(?!\s+target)",
                     re.I)
ON_TARGET_RE = re.compile(r"\bmm\s+on\s+target\b", re.I)


def _hand_spans(text):
    return [m.span(1) for m in HAND_RE.finditer(text)]


def read_target(text):
    best = None
    for rx in TARGET_RES:
        m = rx.search(text)
        if m and (best is None or m.start() < best.start()):
            best = m
    return _f(best.group(1)) if best else None


def read_diameter(text):
    """Return (camera diameter mm, spread mm or ('pct', N) or None)."""
    m = RANGE_RE.search(text)
    if m:
        lo, hi = _f(m.group(1)), _f(m.group(2))
        mean = MEAN_RE.search(text)
        d = _f(mean.group(1)) if mean else (lo + hi) / 2.0
        return d, ("mm", abs(hi - lo))
    spread = None
    wp = WANDER_PCT_RE.search(text)
    wm = WANDER_MM_RE.search(text)
    if wp:
        spread = ("pct", _f(wp.group(1)))
    elif wm:
        spread = ("mm", 2.0 * _f(wm.group(1)))
    hands = _hand_spans(text)
    mean = MEAN_RE.search(text)
    if mean:
        return _f(mean.group(1)), spread
    for m in DIAM_RE.finditer(text):
        if any(a <= m.start(2) < b for a, b in hands):
            continue                      # that number is a hand measurement
        if wm and m.start(2) == wm.start(1):
            continue                      # that number is a wander amount
        val = _f(m.group(2))
        if val <= 0.05:
            continue                      # a zero reading, not a diameter
        return val, spread
    return None, spread


def read_zero_frac(text):
    t = text.lower()
    if re.search(r"\ball (?:camera )?frames (?:are )?valid|\b(?:camera )?frames all valid"
                 r"|\bno zero frames|\bevery (?:camera )?frame gives a reading", t):
        return 0.0
    m = re.search(r"\b(\d+) of (\d+) [a-z ]*?(?:readings|frames|rows)[a-z ]*? (?:were|read|are) 0(?:\.0+)?\b", t)
    if m:
        return _f(m.group(1)) / _f(m.group(2))
    m = re.search(r"\b(\d+(?:\.\d+)?)% of [a-z ]*?frames[a-z ]*? read (?:zero|0)\b", t)
    if m:
        return _f(m.group(1)) / 100.0
    m = re.search(r"\bone in (ten|hundred|\d+) gives a (?:number|reading)", t)
    if m:
        return 1.0 - 1.0 / _num_word(m.group(1))
    m = re.search(r"\bone (?:frame )?in (?:a )?(ten|hundred|\d+) reads? (?:0|zero)\b", t)
    if m:
        return 1.0 / _num_word(m.group(1))
    if re.search(r"\b0(?:\.0+)? on nearly every (?:row|frame)", t):
        return 0.95
    if re.search(r"\bevery (?:diameter |camera )?(?:reading|frame|row) has been (?:0|zero)\b", t):  # v2 fred-054
        return 1.0
    return None


# ---------------------------------------------------------------- heater
SET_POST_RE = re.compile(r"(?<!recipe )\bsetpoint((?:\s+(?:is|of|reads|shows|now|in|the|log|changed))*)\s+"
                         r"(?:from\s+" + N + r"\s*C\s+to\s+)?" + N + r"\s*C\b", re.I)
SET_PRE_RE = re.compile(N + r"\s*C\s+setpoint\b", re.I)
SET_MATCH_RE = re.compile(N + r"\s*C,?\s+matching the setpoint\b", re.I)
RECIPE_RE = re.compile(r"\b(?:run sheet says|recipe(?:\s+setpoint)?(?:\s+calls for|\s+is)?"
                       r"|meant to run at|operator entered)\s+" + N + r"\s*C\b", re.I)


def read_setpoint(text):
    """Return (logged setpoint, recipe setpoint)."""
    cands = []
    for m in SET_POST_RE.finditer(text):
        cands.append((m.start(), _f(m.group(3)), _f(m.group(2)) if m.group(2) else None))
    for m in SET_PRE_RE.finditer(text):
        cands.append((m.start(), _f(m.group(1)), None))
    for m in SET_MATCH_RE.finditer(text):
        cands.append((m.start(), _f(m.group(1)), None))
    cands.sort()
    setpoint, recipe = (cands[0][1], cands[0][2]) if cands else (None, None)
    r = RECIPE_RE.search(text)
    if r:
        recipe = _f(r.group(1))
    return setpoint, recipe


T1_RES = [re.compile(r"\b(?:control thermistor|thermistor 1)\b" + WORDS + r"\s+" + N + r"\s*C\b", re.I),
          re.compile(N + r"\s*C on the control sensor\b", re.I)]
T2_RES = [re.compile(r"\b(?:second thermistor|other thermistor|thermistor 2)\b" + WORDS + r"\s+" + N + r"\s*C\b", re.I),
          re.compile(N + r"\s*C on the other\b", re.I)]
PAREN_PAIR_RE = re.compile(r"\(" + N + r"\s*(?:C\s*)?and\s+" + N + r"\s*(?:C\s*)?\)", re.I)
PAIR_RE = re.compile(r"\bthermistors\b" + WORDS + r"\s+" + N + r"\s*(?:C\s*)?and\s+" + N + r"\s*C\b", re.I)
OTHERWISE_RE = re.compile(r"\botherwise it reads\s+" + N + r"\s*C\b", re.I)
FELL_RE = re.compile(r"\b(?:fell|rose|dropped|climbed)\s+from\s+" + N + r"\s*C\s+to\s+" + N + r"\s*C\b", re.I)
SINGLE_RE = re.compile(r"\bthermistor\b" + WORDS + r"\s+" + N + r"\s*C\b", re.I)
BOTH_RE = re.compile(r"\bboth\b" + WORDS + r"\s+" + N + r"\s*C\b", re.I)


def _first(res, text):
    for rx in res:
        m = rx.search(text)
        if m:
            return _f(m.group(1))
    return None


def read_thermistors(text):
    t1, t2 = _first(T1_RES, text), _first(T2_RES, text)
    if t1 is not None or t2 is not None:
        return t1, t2
    therm_sents = [s for s in _sentences(text) if re.search(r"thermistor", s, re.I)]
    for s in therm_sents:
        m = PAREN_PAIR_RE.search(s)
        if m:
            return _f(m.group(1)), _f(m.group(2))
    for s in therm_sents:
        m = PAIR_RE.search(s)
        if m:
            return _f(m.group(1)), _f(m.group(2))
    for s in therm_sents:
        m = BOTH_RE.search(s)
        if m:
            v = _f(m.group(1))
            return v, v
    # v2 wording, one thermistor: "otherwise it reads 95 C" (after a one-row spike), "fell from 95 C to 62 C"
    # (latest value), then "thermistor [reads/at/has settled near] 95.1 C".
    m = OTHERWISE_RE.search(text)
    if m:
        return _f(m.group(1)), None
    for s in [s for s in _sentences(text) if re.search(r"thermistor|temperature reading", s, re.I)]:
        m = FELL_RE.search(s)
        if m:
            return _f(m.group(2)), None
    for s in therm_sents:
        m = SINGLE_RE.search(s)
        if m:
            return _f(m.group(1)), None
    return None, None


def read_duty(text):
    m = re.search(r"\bduty\b[^.;%\d]*?(?:from\s+" + N + r"\s*%\s+to\s+)?" + N + r"\s*%", text, re.I)
    return _f(m.group(2)) if m else None


# ---------------------------------------------------------------- motors, fan
def read_feed(text):
    m = re.search(r"\bfeed\b[a-z ]*?\s" + DEC + r"\s*rpm", text, re.I)
    return _f(m.group(1)) if m else None


def read_fan(text):
    m = re.search(r"\bfan\b[^.;%\d]*?" + N + r"\s*%", text, re.I)
    return _f(m.group(1)) if m else None


SPOOL_RE = re.compile(r"(?<!from the )(?<!onto the )(?<!on the )(?<!to the )\bspool\b", re.I)
SPOOL_CUT_RE = re.compile(r"[.;](?:\s|$)|,(?!\s*(?:its|and reads|and its)\b)|\s+and the\b", re.I)
SPOOL_SET_RES = [re.compile(r"\bset(?:\s+to)?\s+" + N, re.I),
                 re.compile(N + r"\s*rpm\s+set\b", re.I),
                 re.compile(N + r"\s*rpm\s+setting\b", re.I)]
SPOOL_READ_RES = [re.compile(r"\b(?:reading|reads)\s+" + N, re.I),
                  re.compile(N + r"\s*(?:rpm\s+)?read\b", re.I),
                  re.compile(r"\bencoder\b[a-z ]*?\b(?:at|reads)\s+" + N, re.I)]


def read_spool(text):
    """Return (setting, reading). A bare 'spool N rpm' counts as the setting."""
    for m in SPOOL_RE.finditer(text):
        rest = text[m.end():]
        cut = SPOOL_CUT_RE.search(rest)
        seg = rest[:cut.start()] if cut else rest
        if not re.search(r"\d", seg):
            continue
        set_v = _first(SPOOL_SET_RES, seg)
        read_v = _first(SPOOL_READ_RES, seg)
        if set_v is None and read_v is None:
            bare = re.search(N + r"\s*rpm", seg, re.I)
            if bare:
                set_v = _f(bare.group(1))
        if set_v is not None or read_v is not None:
            return set_v, read_v
    return None, None


# ---------------------------------------------------------------- all features
def read(text):
    target = read_target(text)
    d, spread_raw = read_diameter(text)
    if target is None and d is not None and ON_TARGET_RE.search(text):
        target = d                        # "Diameter 0.35 mm on target"
    setpoint, recipe = read_setpoint(text)
    t1, t2 = read_thermistors(text)
    ref = setpoint if setpoint is not None else (recipe if recipe is not None else DEFAULT_SETPOINT)
    spool_set, spool_read = read_spool(text)
    hand = HAND_RE.search(text)

    spread = None
    if spread_raw is not None:
        kind, v = spread_raw
        if kind == "pct":
            spread = 2.0 * v / 100.0
        elif target:
            spread = v / target

    if recipe is None:
        smr = 0.0
    elif setpoint is not None:
        smr = setpoint - recipe
    else:
        smr = None

    return {
        "d_ratio": d / target if (d is not None and target) else None,
        "spread": spread,
        "zero_frac": read_zero_frac(text),
        "setpoint_c": setpoint,
        "set_minus_recipe": smr,
        "t1_minus_set": t1 - ref if t1 is not None else None,
        "t2_minus_set": t2 - ref if t2 is not None else None,
        "duty": read_duty(text),
        "feed_rpm": read_feed(text),
        "spool_set": spool_set,
        "spool_err": (spool_read - spool_set) if (spool_read is not None and spool_set is not None) else None,
        "fan_pct": read_fan(text),
        "hand_ratio": _f(hand.group(1)) / target if (hand and target) else None,
    }


def load_items():
    items = []
    for path in INPUTS:
        with open(path) as fh:
            for line in fh:
                if line.strip():
                    rec = json.loads(line)
                    items.append((rec["id"], rec["question"]))   # only id and question
    return items


def fmt(v):
    return "" if v is None else repr(round(v, 6))


def main():
    items = load_items()
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id"] + FEATURES)
        for qid, q in items:
            f = read(q)
            w.writerow([qid] + [fmt(f[k]) for k in FEATURES])
    print("wrote %d rows to %s" % (len(items), OUT_CSV))


if __name__ == "__main__":
    main()

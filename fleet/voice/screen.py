"""Talk's words for the rest of host-pi's screen: showing a page, Back, scrolling, a FrED's safety limits, clearing
trips, dismissing a warning, cancelling a start, Talk off, and the forms that name more than one FrED for a status,
a photo or Tier 2.

Pure Python, no model. parse() returns None for anything else, and for any word it doesn't expect, so the command
grammar (grammar.py) and the combined commands (many.py) keep what is theirs. Who may do it, and what has to be
confirmed first, is fleet/hub/voice_screen.py's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fleet.core import api
from fleet.voice import contract as C
from fleet.voice import grammar as G

# ---------------------------------------------------------------- the screen (nothing changes on a machine)
VIEWS = {
    "home": ("home", "go home", "machines", "show machines", "show the machines", "show all four", "show all",
             "show all freds", "main screen", "main page", "show main screen"),
    "back": ("back", "go back"),
    "close": ("close", "close it", "close that", "close the message", "close message", "close help"),
    "help": ("show help", "open help", "show the help"),
    "up": ("go up", "scroll up", "page up"),
    "down": ("go down", "scroll down", "page down"),
    "learned": ("show learned", "open learned", "show learn", "open learn", "what did we learn", "what have we learned"),
}
TABS = {"fleet": "fleet", "fred": "fred", "advisor": "tier3", "learnings": "learnings", "control": "control",
        "storage": "storage", "team": "team", "tests": "tests"}   # said word -> the screen's tab id
_OPEN = ("show", "open", "go to")
TALK_OFF = ("talk off", "go to sleep", "goodbye")
SAVE = ("save it", "save limits", "save the limits", "yes save", "yes save it")   # confirms new safety limits

# ---------------------------------------------------------------- safety limits (api.SAFETY)
LIMIT_WORDS = {
    "cutoff_c": ("maximum temperature", "maximum temp", "max temperature", "max temp", "temperature limit",
                 "temp limit", "cut off", "cutoff"),
    "sensor_reads": ("sensor fault reads", "sensor fault", "sensor reads"),
    "no_rise_s": ("no rise wait", "no rise time"),
    "no_rise_c": ("no rise amount",),
    "link_s": ("hub timeout", "hub time out"),
    "spool_jam_ma": ("spool jam limit", "jam limit", "spool jam current", "jam current"),
    "spool_jam_s": ("spool jam time", "jam time"),
}
LIMIT_NAMES = {"cutoff_c": ("max temperature", "degrees"), "sensor_reads": ("sensor fault count", "reads"),
               "no_rise_s": ("no-rise wait", "seconds"), "no_rise_c": ("no-rise amount", "degrees"),
               "link_s": ("hub timeout", "seconds"), "spool_jam_ma": ("spool jam limit", "milliamps"),
               "spool_jam_s": ("spool jam time", "seconds")}
LIMIT_STEPS = {"cutoff_c": 5, "sensor_reads": 1, "no_rise_s": 30, "no_rise_c": 1, "link_s": 1,
               "spool_jam_ma": 25, "spool_jam_s": 0.5}   # the − and + steps
_LIMIT_OK = frozenset((
    "set", "change", "put", "make", "to", "at", "by", "the", "a", "on", "for", "of", "and", "pi", "pie", "safety",
    "limit", "degrees", "degree", "celsius", "seconds", "second", "reads", "readings", "raise", "lower", "increase",
    "decrease", "what", "s", "is", "up", "down", "turn", "milliamps", "milliamp",
))
_UP, _DOWN = ("raise", "increase", "up"), ("lower", "decrease", "down")


@dataclass(frozen=True)
class Page:
    kind: str                   # view, talk_off, save, clear_trip, ack, cancel_start, photo, status, tier2, limit
    machines: tuple = ()        # FrED names as said ("all" = every one); () when none was named
    view: str = ""              # kind view: home, back, close, help, up, down, learned, machine, limits, status, <tab id>
    on: bool = False            # kind tier2
    key: str = ""               # kind limit: a key of api.SAFETY
    value: float | None = None  # kind limit: the new value ...
    delta: float | None = None  # ... or the change; both None = say what it is now
    refuse: str | None = None


def _view(norm: str, rest: str, pis: tuple) -> Page | None:
    for view, phrases in VIEWS.items():
        if norm in phrases:
            return Page("view", view=view)
    for opener in _OPEN:
        for word, tab in TABS.items():
            tails = ("tab", "page") if word == "fred" else ("", "tab", "page")
            if norm in (" ".join(x for x in (opener, mid, word, tail) if x) for tail in tails for mid in ("", "the")):
                return Page("view", view=tab)
    if len(pis) > 1:
        return None
    if re.fullmatch(r"(?:(?:show|open|go to) (?:the )?(?:safety )?limits?|(?:the )?safety limits)(?: page)?", rest):
        return Page("view", pis, view="limits")
    if re.fullmatch(r"(?:show|open) (?:the )?(?:warnings?|faults?|status page)", rest):
        return Page("view", pis, view="status")
    if pis and re.fullmatch(r"(?:show|open|go to)(?: page)?", rest):
        return Page("view", pis, view="machine")
    return None


def _limit(norm: str, rest: str, pis: tuple) -> Page | None:
    for key, phrases in LIMIT_WORDS.items():
        phrase = next((p for p in phrases if re.search(rf"\b{p}\b", rest)), None)
        if phrase:
            break
    else:
        return None
    toks = G._numbers(re.sub(rf"\b{phrase}\b", " ", rest).split())
    words = [t for t in toks if not isinstance(t, float)]
    nums = [(i, t) for i, t in enumerate(toks) if isinstance(t, float)]
    if len(nums) > 1 or any(w not in _LIMIT_OK for w in words):
        return None
    sign = 1 if set(words) & set(_UP) else -1 if set(words) & set(_DOWN) else 0
    if norm.startswith("what"):
        return Page("limit", pis, key=key)
    value = delta = None
    if nums:
        i, n = nums[0]
        if i and toks[i - 1] == "by":
            if not sign:
                return Page("limit", pis, key=key, refuse="Up or down?")
            delta = sign * n
        else:
            value = n
            lo, hi, _default = api.SAFETY[key]
            if not lo <= n <= hi:
                name, unit = LIMIT_NAMES[key]
                return Page("limit", pis, key=key, refuse=f"Out of range: the {name} is {lo:g} to {hi:g} {unit}.")
    elif sign:
        delta = sign * LIMIT_STEPS[key]
    return Page("limit", pis, key=key, value=value, delta=delta)


def parse(text: str) -> Page | None:
    norm = G.normalise(text)
    if not norm:
        return None
    if norm in TALK_OFF:
        return Page("talk_off")
    if norm in SAVE:
        return Page("save")
    found, rest = G._machines_in(norm)
    rest = re.sub(r"\s+", " ", rest).strip()
    rest = re.sub(r"^(?:(?:on|for|and|pi|pie) )+|(?: (?:on|for|of|and|pi|pie))+$", "", rest).strip()
    pis = tuple(found)
    everyone = C.ALL in pis
    several = everyone or len([p for p in pis if p != C.ALL]) > 1
    page = _view(norm, rest, pis) or _limit(norm, rest, pis)
    if page:
        return page
    if re.fullmatch(r"(?:clear|reset)(?: the)?(?: safety)? (?:trips?|faults?)", rest):
        return Page("clear_trip", pis)
    if re.fullmatch(r"(?:(?:dismiss|ignore)(?: the)? warnings?|(?:the )?warnings? (?:is|are) fine)", rest):
        return Page("ack", pis)
    if re.fullmatch(r"cancel(?: the)? start(?:ing|s)?", rest):
        return Page("cancel_start", pis)
    if not several:
        return None
    rest = " ".join(w for w in rest.split() if w not in ("and", "pi", "pie"))
    if re.fullmatch(r"(?:(?:take|get)(?: a)? )?(?:photos?|pictures?|snapshots?)(?: of| on)?", rest):
        return Page("photo", pis)
    if re.fullmatch(r"(?:(?:show|what s|what is)(?: the)? )?status(?: of| on)?", rest):
        return Page("status", pis)
    if not everyone:                    # one FrED or all of them is grammar.py's Tier 2 command already
        m = re.fullmatch(r"(?:(enable|disable|turn on|turn off) tier (?:two|2)|tier (?:two|2) (on|off))(?: on)?", rest)
        if m:
            return Page("tier2", pis, on=(m[1] or m[2]) in ("enable", "turn on", "on"))
    return None

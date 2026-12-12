"""Voice mode grammar: one typed or heard line -> an Intent (fleet/voice/contract.py). No model, no network.

Deterministic on purpose: the same words always give the same command, it can't invent a machine or a number, and
every rule here has a test in fleet/tests/test_voice_grammar.py. Whisper's output is messy ("isaa-c-pi", "Baron pi",
"Lower the here temperature by 5 degrees."), so text is normalised first and machine names have misheard forms.

Order of the checks matters, safest first:
  quiet ("stop talking") -> a short yes/no/undo/repeat/help line -> a question (never becomes a change)
  -> "heater off" (refused: the heater has no off setting) -> "stop the fan/spool/extruder" (set it to 0)
  -> stop / STOP ALL -> cancel / start -> photo / checks -> settings (set, nudge, or a bare reading) -> status words.
"""
from __future__ import annotations

import re

from fleet.voice import contract as C
from fleet.voice.contract import Intent, Parse

# ---------------------------------------------------------------- normalise
_FILLER_START = ("hey copilot", "hey fred", "ok copilot", "okay copilot", "copilot", "fred copilot", "okay", "ok",
                 "please", "um", "uh", "er", "hey", "so", "and", "can you", "could you", "would you", "will you",
                 "i want you to", "i want to", "i d like to", "i would like to", "let s", "lets", "go ahead and",
                 "now", "just")
_FILLER_END = ("please", "thanks", "thank you", "for me", "now")


def _clean(text: str) -> str:
    t = (text or "").lower().replace("°c", " degrees ").replace("°", " degrees ").replace("%", " percent ")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)            # 1,000 -> 1000
    t = re.sub(r"(?<=\d)\.(?=\d)", "\x00", t)             # keep 0.4
    t = re.sub(r"(?<![\w\x00])\.(?=\d)", "\x00", t)       # keep .4
    t = re.sub(r"[^a-z0-9\x00\s]", " ", t).replace("\x00", ".")
    t = re.sub(r"\s+", " ", t).strip()
    if t.startswith("."):
        t = "0" + t
    return re.sub(r" \.(?=\d)", " 0.", t)


def normalise(text: str) -> str:
    """Lower case, units spelled out, punctuation and hyphens to spaces (decimal points kept), filler words dropped."""
    t = _SPOKEN_C.sub(r"\1 degrees", _clean(text))
    changed = True
    while changed:
        changed = False
        for f in _FILLER_START:
            if t.startswith(f + " "):
                t, changed = t[len(f) + 1:], True
        for f in _FILLER_END:
            if t.endswith(" " + f):
                t, changed = t[:-len(f) - 1], True
    return t


# ---------------------------------------------------------------- numbers
_UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9}
_TEENS = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_NUM_RE = re.compile(r"\d+(\.\d+)?$")
# "heater at 100 C", "one hundred celsius": the letter or the word right after a number is the unit.
_SPOKEN_C = re.compile(r"(\d|\b(?:%s)) ?(?:c|celsius|centigrade)(?![a-z0-9])" % "|".join(["hundred", *_UNITS, *_TEENS, *_TENS]))


def _two_digit(toks, i):
    """'forty five', 'fifteen', 'seven' at toks[i] -> (value, tokens used) or None."""
    if i >= len(toks) or not isinstance(toks[i], str):
        return None
    w = toks[i]
    if w in _TENS:
        if i + 1 < len(toks) and toks[i + 1] in _UNITS and toks[i + 1] != "zero":
            return _TENS[w] + _UNITS[toks[i + 1]], 2
        return _TENS[w], 1
    if w in _TEENS:
        return _TEENS[w], 1
    if w in _UNITS:
        return _UNITS[w], 1
    return None


def _read_number(toks, i):
    """A number starting at toks[i] -> (value, next index) or None. Digits or words: '40', '0.4', 'forty five',
    'one twenty' (120), 'one oh five' (105), 'a hundred and ten', 'one hundred', 'point four', 'two and a half'."""
    w = toks[i]
    j = i
    if _NUM_RE.match(w):
        val, j = float(w), i + 1
    elif w == "a" and i + 1 < len(toks) and toks[i + 1] == "hundred":
        val, j = 100.0, i + 2
        k = j + 1 if j < len(toks) and toks[j] == "and" else j
        r = _two_digit(toks, k)
        if r:
            val, j = val + r[0], k + r[1]
    elif w == "point":
        val = 0.0
    else:
        r = _two_digit(toks, i)
        if not r:
            return None
        val, j = float(r[0]), i + r[1]
        if j < len(toks) and toks[j] == "hundred" and val < 10:
            val, j = val * 100, j + 1
            k = j + 1 if j < len(toks) and toks[j] == "and" else j
            r2 = _two_digit(toks, k)
            if r2:
                val, j = val + r2[0], k + r2[1]
        elif r[1] == 1 and val < 10 and j < len(toks):
            nxt = toks[j]
            if nxt in _TENS or nxt in _TEENS:                       # "one twenty", "one fifty five"
                r2 = _two_digit(toks, j)
                val, j = val * 100 + r2[0], j + r2[1]
            elif nxt == "oh" and j + 1 < len(toks) and toks[j + 1] in _UNITS:   # "one oh five"
                val, j = val * 100 + _UNITS[toks[j + 1]], j + 2
    if j < len(toks) and toks[j] == "point":                        # decimals: "point four", "zero point four five"
        digits, k = [], j + 1
        while k < len(toks) and (toks[k] in _UNITS or re.fullmatch(r"\d", toks[k])):
            digits.append(str(_UNITS.get(toks[k], toks[k])))
            k += 1
        if digits:
            val, j = float(f"{int(val)}.{''.join(digits)}"), k
        elif w == "point":
            return None
    if toks[j:j + 3] == ["and", "a", "half"]:
        val, j = val + 0.5, j + 3
    return (val, j) if j > i else None


def _numbers(words):
    """Words -> tokens, each number phrase replaced by a float."""
    out, i = [], 0
    while i < len(words):
        r = _read_number(words, i)
        if r:
            out.append(r[0])
            i = r[1]
        else:
            out.append(words[i])
            i += 1
    return out


# ---------------------------------------------------------------- phrases
def _has(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9.])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


def _first(text: str, phrases) -> str | None:
    for p in sorted(phrases, key=len, reverse=True):
        if _has(text, p):
            return p
    return None


_QUIET = ("stop talking", "stop speaking", "stop reading", "stop the voice", "be quiet", "quiet", "shut up",
          "silence", "mute", "hush", "stop the audio")
_CONTROL = {
    "yes": ("yes", "yeah", "yep", "yup", "yes please", "yes do it", "yeah do it", "confirm", "confirmed", "do it",
            "send", "send it", "go ahead", "correct", "affirmative", "ok", "okay", "ok do it", "okay do it",
            "sure", "yes send it"),
    "no": ("no", "nope", "cancel", "cancel that", "never mind", "nevermind", "don t", "do not", "no thanks",
           "no thank you", "don t do it", "forget it", "no cancel"),
    "undo": ("undo", "undo that", "undo it", "put it back", "revert", "revert that", "go back", "change it back"),
    "repeat": ("repeat", "repeat that", "say again", "say that again", "what did you say", "again", "come again",
               "pardon", "sorry what"),
    "help": ("help", "what can i say", "what can you do", "commands", "examples", "what can i ask", "help me"),
    "party_on": ("party mode", "party time", "disco mode", "turn on party mode", "start party mode",
                 "engage party mode", "enable party mode", "activate party mode", "let s party", "lets party", "party"),
    "party_off": ("stop party mode", "exit party mode", "party off", "party over", "turn off party mode",
                  "end party mode", "disable party mode", "deactivate party mode", "back to work", "normal mode", "stop party"),
}
_QUESTION_START = ("what", "whats", "how", "is", "are", "which", "who", "any", "anything", "show", "tell", "does",
                   "did", "has", "have", "why", "when", "where", "status", "do", "was", "were", "can i see")

_UP_STRONG = ("turn up", "speed up", "crank up", "bring up", "dial up", "go up", "bump up", "heat up", "heat it up",
              "warm it up", "warm up", "raise",
              "increase", "boost", "bump", "up")
_DOWN_STRONG = ("turn down", "slow down", "bring down", "dial down", "go down", "back off", "cool down", "lower",
                "decrease", "reduce", "drop", "down")
# "Ease off the feed" means a little less, never off. These are taken out before any "off" or "up" word is looked for.
_EASE_DOWN = ("ease off on", "ease up on", "ease back on", "back off on", "let up on", "ease off", "ease up",
              "ease back", "back off", "let up")
_UP_WEAK = ("more", "higher", "faster", "hotter", "warmer", "thicker", "quicker")
_DOWN_WEAK = ("less", "slower", "slow", "cooler", "colder", "thinner")
# Direction words that name their setting when none is said.
_IMPLIED = {"hotter": "temp_c", "warmer": "temp_c", "cooler": "temp_c", "colder": "temp_c", "heat up": "temp_c",
            "heat it up": "temp_c", "warm it up": "temp_c", "warm up": "temp_c",
            "cool down": "temp_c", "cool it down": "temp_c", "thinner": "target_diam_mm",
            "thicker": "target_diam_mm", "wind": "spool_pct", "winds": "spool_pct"}
_OFF_SETTINGS = ("fan_pct", "spool_pct", "extruder_rpm")
_STOP_WORDS = ("emergency stop", "e stop", "estop", "shut down", "shutdown", "everything off", "all off",
               "turn everything off", "power down", "stop", "halt", "abort", "kill",
               "shut everything down", "shut it down", "shut it all down", "shut all down")
_TIER3_TARGET = ("27b advisor", "tier 3 advisor", "tier three advisor", "27b model", "tier 3", "tier three",
                 "the advisor", "advisor", "27b")
_TIER3_VERBS = ("ask", "run", "consult", "ping", "trigger", "invoke", "query", "start", "call")
_TIER2_WORDS = ("tier 2", "tier two", "fast rules", "fast rule", "auto rules", "tier2")
_TIER2_ON = ("enable", "turn on", "switch on", "activate", "start", "on")
_TIER2_OFF = ("disable", "turn off", "switch off", "deactivate", "stop", "pause", "off")
_CLEAR_TRIP = ("clear trip", "clear the trip", "reset trip", "reset the trip", "clear fault", "clear the fault",
               "reset fault", "reset the fault", "unlatch trip", "unlatch", "acknowledge trip")
# "stop hung pi", "stop everything", "emergency stop": no other words in the line (heater, be quiet, a second name,
# a note) may turn these into something else. "stop all the fans" and "stop hung pi s fan" are setting changes.
_E_STOP = ("emergency stop", "e stop", "estop")
_NAME = "(?:%s)" % "|".join(re.escape(a) for a in sorted(C.MACHINE_ALIASES, key=len, reverse=True))
_STOP_NAMED = re.compile(
    rf"\b(?:stop|halt|abort|kill) (?:(?P<pi>{_NAME})(?!(?: pie?)? s\b)(?P<more> and {_NAME})?|everything"
    r"|all(?: of them| (?:the )?(?:freds?|machines))|all(?=$| and\b| now\b))(?![a-z0-9])")
_TIER2_STOP = re.compile(r"(?<!emergency )(?<!\be )\bstop (?:the )?(?:tier 2|tier two|tier2|fast rules?|auto rules)\b")  # a switch, no e-stop
_NEGATED = ("don t", "dont", "never", "not")


def _setting_words():
    pairs = [(w, s.key) for s in C.SETTINGS.values() for w in s.words]
    return sorted(pairs, key=lambda p: len(p[0]), reverse=True)


_SETTING_WORDS = _setting_words()


def _settings_in(text: str) -> list:
    """Setting keys named in text, longest words first, each key once."""
    found, rest = [], " " + text + " "
    for word, key in _SETTING_WORDS:
        if _has(rest, word):
            rest = re.sub(r"(?<![a-z0-9.])" + re.escape(word) + r"(?![a-z0-9])", " ", rest)
            if key not in found:
                found.append(key)
    return found


def _machines_in(text: str):
    """(machines named, text without the names). 'all'-words give contract.ALL."""
    found, rest = [], text
    for alias in sorted(C.MACHINE_ALIASES, key=len, reverse=True):
        pat = r"(?<![a-z0-9.])" + re.escape(alias) + r"(?![a-z0-9])"
        if re.search(pat, rest):
            m = C.MACHINE_ALIASES[alias]
            if m not in found:
                found.append(m)
            rest = re.sub(pat, " ", rest)
    for word in sorted(C.ALL_WORDS, key=len, reverse=True):
        pat = r"(?<![a-z0-9.])" + re.escape(word) + r"(?![a-z0-9])"
        if re.search(pat, rest):
            if C.ALL not in found:
                found.append(C.ALL)
            rest = re.sub(pat, " ", rest)
    rest = re.sub(r"\b(on|for|of|at|in)\s*$", "", re.sub(r"\s+", " ", rest).strip()).strip()
    return found, rest


def off_only(text: str) -> bool:
    """"Turn off yoon pi", "turn yoon off": a FrED, "off" and nothing else. It is that FrED's Stop."""
    rest = _machines_in(normalise(text))[1]
    return " ".join(w for w in rest.split() if w != "the") in ("turn off", "switch off", "shut off", "power off", "deactivate",
                                                           "disable")


def _without_settings(text: str) -> str:
    """Text with setting names blanked, so "take up" (the spool) never reads as a direction."""
    for word, _ in _SETTING_WORDS:
        text = re.sub(r"(?<![a-z0-9.])" + re.escape(word) + r"(?![a-z0-9])", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _clauses(text: str) -> list:
    """Split the raw line at commas, semicolons, colons, ! ? and sentence full stops; normalise each part."""
    parts = re.split(r"[,;:!?]|\.(?!\d)|\bthen\b", text or "")
    return [p for p in (normalise(x) for x in parts) if p]


def _without_ease(text: str):
    """(text with the "ease off" phrases taken out, whether one was there)."""
    out = text
    for p in _EASE_DOWN:
        out = re.sub(r"(?<![a-z0-9.])" + re.escape(p) + r"(?![a-z0-9])", " ", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out, out != re.sub(r"\s+", " ", text).strip()


def _direction(text: str):
    """+1, -1, 0 (none), or None (both ways)."""
    text, eased = _without_ease(text)
    up = any(_has(text, w) for w in _UP_STRONG)
    down = eased or any(_has(text, w) for w in _DOWN_STRONG)
    if up and down:
        return None
    if up or down:
        return 1 if up else -1
    up = any(_has(text, w) for w in _UP_WEAK)
    down = any(_has(text, w) for w in _DOWN_WEAK)
    if up and down:
        return None
    return 1 if up else -1 if down else 0


def _what_for_status(text: str, settings: list) -> str:
    keyed = {"temp_c": "temperature", "fan_pct": "fan", "spool_pct": "spool", "extruder_rpm": "extruder",
             "target_diam_mm": "diameter"}
    if settings:
        return keyed[settings[0]]
    if _has(text, "direction"):
        return "extruder"
    if _first(text, ("online", "offline", "connected", "reachable", "alive", "on the network")):
        return "online"
    if _first(text, ("tripped", "trips", "trip", "faults", "fault", "alarms", "alarm", "errors", "error")):
        return "trip"
    if _first(text, ("hot", "warm", "cold", "hotter")):
        return "temperature"
    if _first(text, ("how is everything", "how are things", "everything", "overview", "summary", "all good")):
        return "all"
    if _first(text, ("running", "doing", "state", "status", "working", "extruding", "started", "stopped", "idle",
                     "armed", "going", "up to", "busy", "stop", "start", "on")):
        return "state"
    return "all"


def _urgent_stop(norm: str):
    """(action, machine) for a Stop that nothing else in the line may swallow, or None."""
    m = _STOP_NAMED.search(norm)
    if m:
        return ("stop", C.MACHINE_ALIASES[m["pi"]]) if m["pi"] and not m["more"] else ("stop_all", None)
    if not _first(norm, _E_STOP):
        return None
    pis = [p for p in _machines_in(norm)[0] if p != C.ALL]
    return ("stop", pis[0]) if len(pis) == 1 else ("stop_all", None)


# Which way the extruder turns is a saved setting, not a speed: "flip", "reverse", "change the direction".
_WAY_WORDS = ("flip", "flipped", "reverse", "reversed", "invert", "inverted", "backward", "backwards", "direction",
              "other way", "opposite way")
_WAY = re.compile(r"\b(?:" + "|".join(_WAY_WORDS) + r"|turn(?: \w+){0,3} around)\b")
_WAY_NORMAL = ("normal", "forward", "forwards", "unflip", "un flip")
_WAY_FLIPPED = re.compile(r"\b(?:to (?:flipped|reversed?|backwards?)|direction (?:flipped|reversed))\b")


def _way_line(norm, rest, settings, machine, make):
    """"Flip isaac pi's extruder" -> direction. None if the line isn't about which way the extruder turns."""
    # "to normal" is heard as "two normal"; "barren pie" leaves its "on pie" behind, which is not "on".
    rest = re.sub(r"\btwo(?= (?:normal|flipped|reversed?)\b)", "to", rest)
    rest = re.sub(r"^on | on (?:pi|pie)\b", " ", rest).strip()
    normal = bool(_first(rest, _WAY_NORMAL))
    if settings == ["extruder_rpm"]:
        if not (normal or _WAY.search(rest)):
            return None
    elif settings or not _has(rest, "direction"):
        return None
    if _first(rest, ("off", "stop")):                   # an Off in the line is an Off: it acts at once
        return None
    if _first(rest, _NEGATED):
        return _no("Nothing done: the direction stays.", norm)
    runs = (any(isinstance(t, float) for t in _numbers(rest.split())) or _has(rest, "on")
            or _first(rest, ("start", "run", "enable")))
    value = 0.0 if normal else 1.0 if _WAY_FLIPPED.search(rest) else None
    return make("direction", machine, "extruder_rpm", None if runs else value, what="first" if runs else None)


# ---------------------------------------------------------------- parse
def _no(reason: str, norm: str) -> Parse:
    return Parse(intent=None, reason=reason, text=norm)


def parse(text: str) -> Parse:
    """One line -> Parse(intent) or Parse(None, reason). Never invents a machine (None = not said) and never clamps a
    value: the hub checks limits and roles."""
    norm = normalise(text)
    if not norm:
        return _no("I didn't hear anything.", norm)

    def make(action, machine=None, setting=None, value=None, what=None) -> Parse:
        return Parse(intent=Intent(action=action, machine=machine, setting=setting, value=value, what=what,
                                   text=norm), text=norm)

    words = norm.split()
    is_question = words[0] in _QUESTION_START or norm.startswith("what s ") or norm.startswith("can i see")
    # 0. an unmistakable Stop comes before everything else
    urgent = None if is_question else _urgent_stop(norm)
    if urgent:
        return make(*urgent)
    # 1. stop speaking
    if _first(norm, _QUIET):
        return make("quiet")
    # A Stop anywhere in a line beats the advisor, Tier 2 and clear-trip rules below ("stop tier 2" excepted).
    halt = bool(_first(_TIER2_STOP.sub(" ", norm), _STOP_WORDS))
    # 1b. 27B Advisor (fleet-wide; may mention multiple FrEDs in the note)
    if not (is_question or halt) and _first(norm, _TIER3_TARGET) and (
            words[0] in _TIER3_VERBS or _first(norm, _TIER3_VERBS) or norm in _TIER3_TARGET):
        head = norm[:min(i for i in (norm.find(w) for w in _TIER3_TARGET) if i >= 0)]   # a note may say "not"
        if _first(head, _NEGATED + ("should",)):
            return _no("Nothing done: say ask the advisor to start a run.", norm)
        return make("ask_tier3", what=_tier3_note(text))

    machines, rest = _machines_in(norm)
    pis = [m for m in machines if m != C.ALL]
    if len(pis) > 1:
        return _no("Name one FrED, or say all.", norm)
    machine = pis[0] if pis else (C.ALL if C.ALL in machines else None)
    # 2. a short control line: yes, no, undo, repeat, help
    bare = re.sub(r"\s+", " ", rest).strip()
    for action, phrases in _CONTROL.items():
        if bare in phrases and not pis:
            return make(action)
    settings = _settings_in(rest)
    # 2b. a photo is harmless, so "show me the camera on yoon-pi" takes one rather than answering a question
    if _first(rest, ("photo", "picture", "pic", "snapshot", "camera", "image")) and not settings:
        if machine == C.ALL:
            return _no("Name one FrED for a photo.", norm)
        return make("photo", machine)
    # 3. a question is answered, never acted on
    if is_question:
        return make("status", machine, settings[0] if settings else None, what=_what_for_status(rest, settings))
    # 3b. Tier 2 fast-rule supervision toggle (before stop/start so "stop tier 2" never e-stops)
    if _first(rest, _TIER2_WORDS) and not (settings or halt):
        if _first(rest, _NEGATED):
            return _no("Nothing done: say enable or disable Tier 2.", norm)
        on, off = _first(rest, _TIER2_ON), _first(rest, _TIER2_OFF)
        if off and not on:
            return make("tier2_off", machine)
        if on and not off:
            return make("tier2_on", machine)
        return _no("Say enable or disable Tier 2.", norm)
    # 3c. clear a latched safety trip (one FrED at a time)
    if _first(rest, _CLEAR_TRIP) and not (settings or halt):
        if _first(rest, _NEGATED):
            return _no("Nothing done: the trip stays latched.", norm)
        if machine == C.ALL:
            return _no("Clear trip on one FrED at a time.", norm)
        return make("clear_trip", machine)
    # 3d. the extruder's direction, before On so that "switch it on in reverse" never just switches it on
    r = None if halt else _way_line(norm, rest, settings, machine, make)
    if r is not None:
        return r
    # 4. one part Off or On, the same thing as its button. "Ease off" is a small step down (handled in 9)
    r = _part_line(norm, rest, settings, machine, make)
    if r is not None:
        return r
    # 5. "max fan"
    if len(settings) == 1 and settings[0] in ("fan_pct", "spool_pct") and _first(rest, ("full", "max", "maximum",
                                                                                       "full blast")):
        return make("set", machine, settings[0], 100.0)
    # 6. stop one machine, or everything
    if _has(rest, "stop the start") or _has(rest, "stop starting"):
        return make("cancel", machine if machine != C.ALL else None)
    if (_first(norm, _STOP_WORDS) or machine and off_only(norm)) and not settings:
        if machine and machine != C.ALL:
            return make("stop", machine)
        return make("stop_all")
    # 7. cancel a start, or start (arm) a machine
    if ((_has(rest, "cancel") or _has(rest, "call off")) and (_first(rest, ("start", "starting", "arm", "arming")) or pis)) \
            or _has(rest, "don t start") or _has(rest, "do not start"):
        return make("cancel", machine if machine != C.ALL else None)
    if _first(rest, ("start", "arm", "begin", "launch", "fire up")) and not settings:
        if machine == C.ALL:
            return _no("Start one FrED at a time.", norm)
        return make("start", machine)
    # 8. checks
    if _first(rest, ("checks", "check", "diagnostics", "self test", "bring up", "bringup")) and not settings:
        if machine == C.ALL:
            return _no("Name one FrED to check.", norm)
        return make("checks", machine)
    # 9. settings: set, nudge, or a bare reading
    r = _setting_line(text, rest, settings, machine, make, norm)
    if r is not None:
        return r
    # 10. status words with no setting ("is baran online", "any trips", "status")
    if _first(rest, ("status", "online", "offline", "running", "tripped", "trips", "trip", "how is everything")) \
            or (machine and not rest):
        return make("status", machine, what=_what_for_status(rest, settings))
    return _no("I didn't get a command.", norm)


HEATER_PERCENT = "The heater is set in degrees, not percent."


def in_setting_units(key: str, value: float, percent: bool) -> float:
    """A number said with "percent" for the stepper is a share of its top speed: 100 percent = 20 RPM."""
    return round(value * C.SETTINGS[key].hi / 100.0, 1) if percent and key == "extruder_rpm" else value


# "Fan on hung pi", with nothing else, is that FrED's fan switched on (it asks for a "yes" first). "Temperature on
# hung pi" and "hung pi fan" are still readings.
_PART_ON = re.compile(
    r"(?:heaters?|fans?|cooling fan|spools?|spool motors?|extruders?|extruder motors?|steppers?|stepper motors?) on (?:%s|%s)"
    % (_NAME[3:-1], "|".join(re.escape(w) for w in sorted(C.ALL_WORDS, key=len, reverse=True))))


# Other words for a part's Off and On, read as "turn off" and "turn on". Without this they were taken as a reading,
# or ("shut down the heater") as one step down.
_OFF_ALIKE = re.compile(r"\b(?:deactivate|disengage|disable|pause|shut down|power down|halt)\b")
_ON_ALIKE = re.compile(r"\b(?:activate|engage|power up|run)\b")


def _part_line(norm, rest, settings, machine, make):
    """"Fan off", "stop heating", "turn on the extruder" -> off / on of that part. None if the line is neither.
    Off acts at once, so anything that could mean "a bit less" or a number is refused instead."""
    rest = _ON_ALIKE.sub("turn on", _OFF_ALIKE.sub("turn off", rest))
    hard = _without_ease(rest)[0]
    key = None
    for phrase, part_key in (("stop heating", "temp_c"), ("heating off", "temp_c"), ("stop extruding", "extruder_rpm"),
                             ("stop winding", "spool_pct"), ("stop spooling", "spool_pct")):
        if _has(rest, phrase):
            key, off = part_key, True
            break
    if key is None:
        if len(settings) != 1 or settings[0] == "target_diam_mm":
            return None
        key = settings[0]
        off = bool(_first(hard, ("turn off", "switch off", "shut off", "kill", "stop", "off", "cut")))
    has_num = any(isinstance(t, float) for t in _numbers(rest.split()))
    on = not off and not has_num and bool(
        _first(rest, ("turn on", "switch on", "power on", "start", "enable")) or re.search(r"\bon$", rest)
        or re.search(r"\bon$", norm) or _PART_ON.fullmatch(norm))
    if not (off or on):
        return None
    name = C.SETTINGS[key].short.lower()
    if _first(rest, _NEGATED):
        return _no(f"Nothing done: say {name} off or {name} on.", norm)
    if off:
        if has_num or _first(rest, ("turn on", "switch on", "half", "in half", "back", "down", "by")
                             + C.SMALL_WORDS + C.BIG_WORDS):
            return _no(f"Say {name} off, or {name} down.", norm)
        return make("off", machine, key)
    return make("on", machine, key)


def _setting_line(raw, rest, settings, machine, make, norm):
    """Set, nudge or a bare reading of one setting. None if the line names no setting (said or implied)."""
    implied = None
    if not settings:
        for word, key in sorted(_IMPLIED.items(), key=lambda p: len(p[0]), reverse=True):
            if _has(rest, word):
                implied = key
                break
        if implied is None:
            if _direction(_without_settings(rest)) not in (0, None) or _first(rest, ("set", "turn on", "switch on")):
                return _no("Which setting? Say fan, spool, extruder or heater.", norm)
            return None
    elif len(settings) > 1:
        # "heater temperature" is one setting; two different ones in a command are refused.
        return _no("One setting at a time.", norm)
    key = settings[0] if settings else implied
    s = C.SETTINGS[key]

    # The clause that carries the setting decides: prefer one that names it and has a number.
    best = None
    for cl in _clauses(raw):
        _, cl_rest = _machines_in(cl)
        names_it = key in _settings_in(cl_rest) or (implied and any(_has(cl_rest, w) for w in _IMPLIED
                                                                    if _IMPLIED[w] == key))
        if not names_it:
            continue
        has_num = any(isinstance(t, float) for t in _numbers(cl_rest.split()))
        if best is None or (has_num and not best[1]):
            best = (cl_rest, has_num)
    clause = best[0] if best else rest
    toks = _numbers(clause.split())
    nums = [(i, t) for i, t in enumerate(toks) if isinstance(t, float)]
    direction = _direction(_without_settings(clause))

    if _first(clause, ("turn on", "switch on")) and not nums:
        return _no(f"Say a number, like {s.short.lower()} to {_example(s)}.", norm)
    if not nums:
        if direction is None:
            return _no("Up or down?", norm)
        if direction == 0:
            if _first(clause, ("set", "change", "make", "put", "to", "at")):
                return _no("No number heard.", norm)
            return make("status", machine, key, what=_what_for_status("", [key]))
        steps = C.BIG_STEPS if _first(clause, C.BIG_WORDS) else 1
        return make("nudge", machine, key, round(direction * steps * s.step, 6))
    i, value = nums[0]
    percent = toks[i + 1:i + 2] == ["percent"]
    if percent and key == "temp_c":
        return _no(HEATER_PERCENT, norm)
    value = in_setting_units(key, value, percent)
    if key == "target_diam_mm" and _first(clause, ("micron", "microns", "um", "micrometres", "micrometers")):
        value = value / 1000.0
    before = toks[i - 1] if i > 0 else None
    if value > s.hi:
        # "fan two forty": 240 is past the limit, and speech to text writes "two" for "to". Read it as "to forty"
        # when that is in range. "heater one twenty" (120, in range) is left alone.
        alt = re.sub(r"\btwo (?=(?:%s)\b)" % "|".join(list(_TENS) + list(_TEENS)), "to ", clause)
        alt_nums = [t for t in _numbers(alt.split()) if isinstance(t, float)]
        if alt != clause and alt_nums and s.lo <= alt_nums[0] <= s.hi:
            return make("set", machine, key, alt_nums[0])
    if direction is None:
        return _no("Up or down?", norm)
    if before == "by":
        if not direction:
            return _no("Up or down?", norm)
        return make("nudge", machine, key, direction * value)
    if before in ("to", "at", "is", "of", "equals") or _first(clause, ("set", "put", "make it")):
        return make("set", machine, key, value)
    if direction:
        return make("nudge", machine, key, direction * value)
    return make("set", machine, key, value)


def _tier3_note(raw: str) -> str:
    """Strip the leading 'ask/run 27B advisor' prefix from raw text, keeping any operator note."""
    t = re.sub(r"\s+", " ", (raw or "").strip())
    fillers = "|".join(re.escape(f) for f in sorted(_FILLER_START, key=len, reverse=True))
    pats = "|".join(re.escape(w) for w in sorted(_TIER3_TARGET, key=len, reverse=True))
    verbs = "|".join(re.escape(v) for v in _TIER3_VERBS)
    t = re.sub(rf"^(?:(?:{fillers})[,\s]+)*(?:(?:{verbs})\s+)?(?:the\s+)?(?:{pats})\b",
               "", t, count=1, flags=re.IGNORECASE).strip()
    t = re.sub(r"^(?:[.:;,!?\-]+\s*|about\s+|to\s+|on\s+|for\s+)", "", t, count=1, flags=re.IGNORECASE).strip()
    return t


def _example(s) -> str:
    return {"temp_c": "120 degrees", "fan_pct": "40 percent", "spool_pct": "30 percent",
            "extruder_rpm": "5 RPM", "target_diam_mm": "0.4 millimetres"}.get(s.key, "a number")

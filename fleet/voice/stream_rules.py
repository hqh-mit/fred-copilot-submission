"""Voice mode, speech to text while the person speaks: when the running guess is acted on (design:
docs/design-memos/voice-mode/STREAMING-STT.md). Pure Python, no Vosk, no network: the hub (fleet/hub/voice_stream.py)
and the Vosk service (fleet/voice/stt_stream_server.py) both use it.

The running guess only changes where the text comes from. Once a rule below fires, the text goes through the same
VoiceBridge.say() as a typed line or a whisper result, so every safety rule (Voice control switch, "yes"/Send for big
changes, roles, Start only arms) applies exactly as before.

Rules (Hung, 4 Dec 2026):
- "stop all", "stop everything" (any stop line that names all): act the moment it is in the running guess.
- "stop <machine>": act the moment the machine's name is heard.
- a bare "stop" (or halt, abort, ...) followed by QUIET_S of quiet: STOP ALL.
- any other line: act once the guess parses to a complete command (grammar.parse() gives an intent) and QUIET_S of
  quiet follows. Never on a guess with a word the recogniser didn't know ([unk]) or one that ends on a word that
  needs more ("lower the heater by ..."), with two numbers in it (a word taken for a number), or matching a known
  Vosk mistake (SUSPECT): those wait for the end, and then go to whisper.
- when the person stops (or the recording ends) the last guess is used if it is a complete command; otherwise the
  whole recording goes to whisper, as before.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from fleet.voice import contract as C
from fleet.voice import grammar as G

# One constant for "a short quiet" (Hung: about 0.3-0.4 s): the sound has stayed low this long (fleet/hub/
# voice_stream.py measures it, then asks Vosk for its final words before deciding).
QUIET_S = 0.35

# ---------------------------------------------------------------- the FrED "sounds like" table
# What the small Vosk model hears -> the word the grammar knows. Lower case, whole words, the longest heard form
# wins. Add a row after real recordings show a miss. Each heard form is also put in Vosk's word list.
# Evidence: research replay of 84 synthetic clips (stt-streaming/results/pi-alone.json, 4 Dec): Vosk small has no
# "extruder" and gave "extrude are" (3 clips) and "extrude" (1 clip).
SOUNDS_LIKE = {
    "extrude are": "extruder",
    "extrude": "extruder",
}

# The recogniser's word list: the core command words only, on purpose. Every extra word is one more thing a sound can
# be taken for (first replay, 4 Dec, with all 310 grammar words: "a lot" -> "alarm", "pi to" -> "pardon", "stop all"
# -> "stop hong", 11 of 84 clips acted wrongly). Anything else a person says comes out as [unk], and that line goes to
# whisper as before. Left out: fillers (um, uh, er, please, hey), rare control words (pardon, hush, nevermind),
# whisper-only misheard names (hong, isak, you), "for" (heard instead of "four"), status-only words (alarm, fault).
# A test checks that each word is one the grammar reads.
WORDS = (
    # stop, start and the short control lines
    "stop", "all", "everything", "emergency", "halt", "abort", "kill", "shut", "down", "off", "start", "arm",
    "cancel", "undo", "yes", "no", "help", "repeat", "again", "quiet", "talking", "send", "confirm",
    "party", "mode", "disco",
    # other words for on and off: left out, "activate party mode" was heard as "[unk] party mode"
    "activate", "deactivate", "enable", "disable", "switch",
    # machines
    "hung", "isaac", "baran", "barren", "yoon", "pi", "pie", "machines",
    # settings
    "heater", "temperature", "temp", "nozzle", "fan", "fans", "cooling", "spool", "winding", "extruder", "extrusion",
    "extruding", "feed", "stepper", "steppers", "motor", "diameter", "thickness", "target", "speed", "power",
    # numbers and units
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "point", "half", "oh", "percent", "degrees", "celsius", "rpm",
    "millimetres", "millimeters", "microns",
    # changes
    "set", "to", "at", "by", "turn", "up", "raise", "lower", "increase", "decrease", "reduce", "more", "less",
    "faster", "slower", "slow", "hotter", "cooler", "warmer", "colder", "thicker", "thinner", "higher", "a", "bit",
    "little", "lot", "max", "full",
    # hands-free on host-pi: the other ways to say yes, the speaker, and the openings that go on to whisper
    "yeah", "yep", "please", "louder", "quieter", "softer", "volume", "speak", "ask", "note", "doctor", "question", "task",
    # questions, photo, checks
    "what", "what's", "which", "how", "why", "does", "did", "is", "are", "status", "online", "offline", "running", "tripped", "photo",
    "picture", "camera", "checks", "the", "on", "of", "it",
    # several FrEDs or several parts in one sentence (fleet/voice/many.py)
    "and", "with", "then", "plus", "except", "every", "both", "them", "pis", "pies", "fred", "freds", "motors",
    "heaters", "spools", "extruders",
    # which way the extruder turns
    "flip", "reverse", "direction", "normal",      # not "change": a spoken "yes" came out as "does"
)

# Words the grammar reads that aren't in its phrases: contractions as Vosk writes them (normalise() makes "what's"
# into "what s") and glue words.
GLUE_WORDS = ("what's", "why", "does", "did", "the", "a", "on", "of", "to", "by", "it", "is", "set", "turn", "speed", "power", "percent",
              "degrees", "rpm", "millimetres", "millimeters", "machines", "yeah", "yep", "please", "louder",
              "quieter", "softer", "volume", "speak", "ask", "note", "doctor", "question", "task", "and", "with", "then", "plus",
              "except", "every", "both", "them", "pis", "pies", "fred", "freds", "motors", "motor", "celsius")

# A guess ending on one of these words is not finished: wait for more, never act on it during the stream.
DANGLING = ("to", "by", "at", "on", "of", "for", "in", "and", "the", "a", "an", "point", "set", "is", "from", "oh",
            "hundred", "than", "minus", "plus", "with")

UNK = "[unk]"           # Vosk's word for "something I don't know"

# A second, tiny word list that double-checks a spoken "yes" (and a "stop" the command list missed): the yes words,
# stop, and the words that sound like "yes", so a "chess" or a "just" has somewhere else to go (synthetic voices on
# jarvis, 7 Dec: with only the command list, such words came out as "yes").
CHECK_WORDS = ("yes", "yeah", "yep", "confirm", "confirmed", "please", "no", "stop", "all", "start", "chess", "guess",
               "guest", "yet", "just", "yeast", "jess", "less", "mess", "this", "test", "press", "dress", "next",
               "jazz", "get")

# Guesses that look like a command but match a known Vosk mistake: never acted on during the stream, whisper decides
# at the end. From the replay of 84 synthetic clips (4 Dec): "spool on isaac" -> "spool one isaac" (spool set to 1),
# "up a lot" -> "up lot" (one step instead of three), "to two point five" -> "to to point five" (0.5 instead of 2.5).
# Add a pattern after real recordings show another.
_MACHINE_WORDS = "|".join(sorted({alias.split()[0] for alias in C.MACHINE_ALIASES} & set(WORDS)))
SUSPECT = (
    re.compile(r"\b(one|two|four)\s+(" + _MACHINE_WORDS + r")\b"),     # "on"/"to"/"for" taken for a number
    re.compile(r"(?<!\ba )\blot\b"),                                    # "a lot" without its "a"
    re.compile(r"\bto to\b"),                                           # "to two" with the number lost
)


# A third list for the words of the rest of the screen (fleet/voice/screen.py: pages, limits, trips). Kept apart so
# the command list above hears what it always heard. The hub uses what this list heard only when it is a whole screen
# command with no unknown word.
PAGE_WORDS = (
    "show", "open", "close", "dismiss", "ignore", "back", "go", "to", "home", "main", "screen", "page", "tab",
    "scroll", "up", "down", "message", "help", "learned", "learn", "what", "did", "have", "we", "machines", "fleet",
    "fred", "advisor", "learnings", "control", "storage", "team", "tests", "all", "four", "the", "a", "of", "on",
    "off", "for", "and", "it", "is", "are", "fine", "limit", "limits", "safety", "warning", "warnings", "fault",
    "faults", "status", "clear", "reset", "trip", "trips", "cancel", "start", "tier", "two", "enable", "disable",
    "turn", "talk", "sleep", "goodbye", "save", "yes", "max", "maximum", "temperature", "temp", "cut", "sensor",
    "reads", "no", "rise", "wait", "time", "amount", "hub", "timeout", "out", "seconds", "degrees", "set", "change",
    "at", "by", "raise", "lower", "increase", "decrease", "hung", "isaac", "baran", "barren", "yoon", "pi", "pie",
    "zero", "one", "three", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
    "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty",
    "sixty", "seventy", "eighty", "ninety", "hundred",
    "take", "photo", "photos", "picture",
    "stop", "kill", "shut", "halt", "abort", "everything",   # so this list can hear that it really was a stop
)


def map_heard(text: str) -> str:
    """The guess in lower case, single spaces, with every SOUNDS_LIKE heard form replaced by its word."""
    t = " ".join(str(text or "").lower().split())
    for heard in sorted(SOUNDS_LIKE, key=len, reverse=True):
        t = re.sub(r"(?<![a-z0-9'\[])" + re.escape(heard) + r"(?![a-z0-9'\]])", SOUNDS_LIKE[heard], t)
    return t


def _grammar_phrases() -> set:
    """Every lower-case phrase written in grammar.py (its tuples, dicts and the literals inside parse()), read from
    the source so a phrase added to the grammar is in the word list without another edit here."""
    src = Path(G.__file__).read_text(encoding="utf-8")
    out = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"[a-z]+( [a-z]+)*",
                                                                                           node.value):
            out.add(node.value)
    return out


def grammar_words() -> set:
    """Every word the grammar can read: its phrases, machine names and their misheard forms, setting words, the
    examples and GLUE_WORDS (pieces of contractions such as the "s" of "what s" left out). For the test that keeps
    WORDS honest, and for the start-up log."""
    phrases = set(_grammar_phrases()) | set(C.MACHINE_ALIASES) | set(C.ALL_WORDS) | set(C.SMALL_WORDS) \
        | set(C.BIG_WORDS) | set(GLUE_WORDS)
    for s in C.SETTINGS.values():
        phrases |= set(s.words)
    for line in C.EXAMPLES:
        phrases.add(G.normalise(line))
    return {w for p in phrases for w in p.split() if (len(w) > 1 or w in ("a", "i", "e")) and not w.isdigit()
            and w not in ("don",)}


def command_words() -> list:
    """The recogniser's word list without [unk]: WORDS and the SOUNDS_LIKE heard forms."""
    return sorted(set(WORDS) | {w for heard in SOUNDS_LIKE for w in heard.split()})


def vosk_words(known) -> tuple:
    """(word list for the recogniser, words of WORDS it doesn't know). known(word) -> bool asks the model.
    The list ends with [unk], so speech outside it shows as [unk] instead of a forced command word."""
    words, missing = [], []
    for w in command_words():
        (words if known(w) else missing).append(w)
    return words + [UNK], missing


# ---------------------------------------------------------------- when to act
@dataclass(frozen=True)
class Decision:
    text: str           # what to hand to VoiceBridge.say(): the guess, sounds-like mapped, [unk] left out
    why: str            # for the log: "stop all", "stop machine", "stop + quiet", "command + quiet", "end"


def decide(guess: str, quiet_s: float, *, final: bool = False, parse=None) -> Decision | None:
    """Act on this running guess now? quiet_s: how long it has been quiet (seconds of audio). final=True when the
    person has stopped: then a complete command is used without waiting. None = keep listening (or, at the end,
    send the recording to whisper)."""
    parse = parse or G.parse
    words = map_heard(guess).split()
    unknown = UNK in words
    text = " ".join(w for w in words if w != UNK)
    if not text:
        return None
    try:
        intent = parse(text).intent
    except Exception:  # noqa: BLE001  a grammar bug must not stop the stream; the end sends it to whisper
        return None
    quiet = final or quiet_s >= QUIET_S
    if intent is not None and intent.action in ("stop", "stop_all"):
        if G.off_only(text) and not quiet:
            return None                                      # "turn off yoon ..." may go on to name one part
        if intent.action == "stop" and intent.machine in C.MACHINES:
            return Decision(text, "stop machine")                   # the name is heard: no waiting
        named_all, _ = G._machines_in(G.normalise(text))
        if intent.machine == C.ALL or C.ALL in named_all:
            return Decision(text, "stop all")                        # "stop all", "stop everything": no waiting
        # A bare stop: "stop isaac-pi" may still be coming. After a short quiet it is STOP ALL.
        return Decision(text, "end" if final else "stop + quiet") if quiet else None
    # "... to two hundred" is a finished sentence once the person has stopped; until then more may follow.
    if intent is None or unknown or (words[-1] in DANGLING and not (final and words[-1] == "hundred")):
        return None
    if sum(isinstance(t, float) for t in G._numbers(G.normalise(text).split())) > 1:
        return None         # two numbers: a word was taken for one ("on" -> "one"); whisper decides
    if any(p.search(text) for p in SUSPECT):
        return None
    return Decision(text, "end" if final else "command + quiet") if quiet else None

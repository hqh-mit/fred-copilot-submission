"""Hands-free's fast way from a sentence to words: the whole clip goes to the small Vosk recogniser
(fred-stt-stream, 127.0.0.1:8094), which only knows the command words and answers in well under a second. Whisper
(several seconds on host-pi) is used for free speech only (a question to the model, a Doctor note, a Doctor session)
and when the fast recogniser isn't running. A command it only half catches is not sent to whisper: the speaker asks
for it again.

A spoken "yes" counts only when two word lists both hear it: the command words, and a tiny second list full of words
that sound like "yes" (stream_rules.CHECK_WORDS). With the command words alone, "chess" or "guess" can come out as
"yes". The second list also catches a short "stop" that the command words took for something else.
"""
from __future__ import annotations

import io
import logging
import uuid
import wave

from fleet.hub.voice_stream import MAX_PIECE_BYTES, VoskClient
from fleet.voice import asking as A
from fleet.voice import contract as VC
from fleet.voice import doubt as D
from fleet.voice import grammar as G
from fleet.voice import many as M
from fleet.voice import screen as S
from fleet.voice import stream_rules as R

log = logging.getLogger("fred-hub.quick-words")

TIMEOUT_S = 4.0                                      # one request: a few seconds of audio at most
# What a "heard" answer can be besides words.
IGNORE, AGAIN, UNSURE_YES = "ignore", "again", "unsure_yes"
YES_WORDS = frozenset(("yes", "yeah", "yep", "confirm", "confirmed"))
WITH_YES = YES_WORDS | {"please", "start", "it", "do"}       # nothing else may be in a sentence that confirms
FREE_OPENING = frozenset(("ask", "note", "doctor", "question", "task"))  # near the start: the rest is free speech, for whisper
ABOUT = frozenset(("heater", "temperature", "temp", "nozzle", "fan", "fans", "cooling", "spool", "winding", "extruder",
                   "extrusion", "volume", "start", "heaters", "spools", "extruders", "motors")) | {w for a in VC.MACHINE_ALIASES for w in a.split()
                                                       if w not in ("pi", "pie")}
VERBS = frozenset(("start", "set", "turn", "raise", "lower", "increase", "decrease", "reduce", "on", "off", "up",
                   "down"))


SHORT_S = 2.5                                        # a short clip of a word or two is also checked for a "stop"
LOUDER = frozenset(("louder", "volume up", "turn it up", "speak up", "turn up the volume", "turn the volume up"))
QUIETER = frozenset(("quieter", "softer", "volume down", "turn it down", "turn down the volume",
                     "turn the volume down"))
CUES = ABOUT | VERBS | frozenset(("stop", "activate", "deactivate", "enable", "disable", "switch", "party", "mode"))


def key_words(heard: str) -> str:
    """An ignored line with two or more command words in it, as the screen's word key shows it. Else \"\"."""
    words = heard.split()
    return " ".join("…" if w == R.UNK else w for w in words) if len(set(words) & CUES) >= 2 else ""


CHANGE_WORDS = frozenset(("set", "turn", "raise", "lower", "increase", "decrease", "reduce", "to", "at", "up", "down",
                          "more", "less", "faster", "slower", "slow", "hotter", "cooler", "warmer", "colder",
                          "thicker", "thinner", "higher", "max", "full"))


PAGE_LIST = 2                                        # the recogniser's word list for the rest of the screen
PAGE_ACTIONS = ("tier2_on", "tier2_off", "clear_trip")   # grammar commands whose words only that list has
# What the command list makes of screen words it doesn't have: "show help" comes out as "kill help" (stop everything),
# "clear the trip" as "thicker the tripped". Such a line is heard again with the screen's words. A spoken "stop",
# "halt", "abort" or "emergency" is never second-guessed.
MISTAKEN = frozenset(("kill", "shut", "tripped", "photo", "slow"))      # "slow": from "go to sleep"
SURE_STOP = frozenset(("stop", "halt", "abort", "emergency"))


def pcm_of(wav: bytes) -> bytes:
    with wave.open(io.BytesIO(wav)) as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, VC.STT_SAMPLE_RATE):
            raise ValueError("not 16 kHz mono 16-bit")
        return w.readframes(w.getnframes())


class QuickWords:
    def __init__(self, client=None, parse=G.parse):
        self.client = client or VoskClient(timeout=TIMEOUT_S)
        self.parse = parse
        self.heard, self.db = "", None      # the last clip: the words with [unk], and the voice over the room in dB
        self._doubts = {}                   # a level change just heard that the sound leaves in doubt -> why

    def _transcribe(self, pcm: bytes, check: int = 0) -> str:
        sid = uuid.uuid4().hex
        for i in range(0, len(pcm), MAX_PIECE_BYTES):
            self.client.feed(sid, pcm[i:i + MAX_PIECE_BYTES], check=check)
        return self.client.end(sid)

    def doubt_of(self, text: str) -> str | None:
        """Why the sound of this sentence is in doubt ("noise", "twice"), once; None when it isn't."""
        return self._doubts.pop(G.normalise(text), None)

    def hear(self, wav: bytes, doctor_open: bool = False, answer=None) -> str | None:
        """The command's words, or IGNORE (room talk), AGAIN (half caught), UNSURE_YES, or None: use whisper.
        answer(words) -> bool: they answer the question Talk has open."""
        self.heard, self.db = "", None      # doubts stay until used: the next clip can arrive before this one is acted on
        said = self._hear(wav, doctor_open, answer)
        if said not in (None, IGNORE, AGAIN, UNSURE_YES):
            self._weigh(said, wav)
        return said

    def _meaning(self, words: str):
        i = self.parse(words).intent if words else None
        return (i.action, i.machine, i.setting, i.value) if i and i.action in ("set", "nudge") else None

    def _weigh(self, said: str, wav: bytes):
        """A level change only: was the voice far enough above the room, and is it heard the same a little
        faster?"""
        meant = self._meaning(said)
        if meant is None:
            return
        pcm, why = pcm_of(wav), None
        if self.db is not None and self.db < D.NOISY_DB:
            why = "noise"
        else:
            try:
                for k in D.WARPS:
                    again = R.map_heard(self._transcribe(D.warp(pcm, k))).split()
                    if R.UNK in again or self._meaning(" ".join(again)) != meant:
                        why = "twice"
                        break
            except (OSError, ValueError):
                why = "twice"
        if why:
            self._doubts[G.normalise(said)] = why
        else:
            self._doubts.pop(G.normalise(said), None)

    def _hear(self, wav: bytes, doctor_open: bool, answer) -> str | None:
        try:
            pcm = pcm_of(wav)
            self.db = D.margin_db(pcm)
            words = R.map_heard(self._transcribe(pcm)).split()
            self.heard = " ".join(words)
            known = [w for w in words if w != R.UNK]
            if known and known[0] in YES_WORDS and set(known) <= WITH_YES:
                sure = set(self._transcribe(pcm, check=True).split())
                clean = R.UNK not in words and sure & YES_WORDS and sure <= WITH_YES
                return " ".join(known) if clean else UNSURE_YES
        except (OSError, ValueError, EOFError, wave.Error) as e:
            log.warning("fast recogniser unavailable (%s): whisper instead", type(e).__name__)
            return None
        if not known:
            return None if doctor_open else self._page(pcm, words) or IGNORE
        if len(words) == 1 and words[0] in A.KINDS:
            return words[0]                          # said on its own: Talk asks for the rest, no wait for whisper
        free_speech = bool(FREE_OPENING & set(words[:3])) and words[0] not in SURE_STOP   # "stop the task" stops
        # A question without the word: "why/does/did ...", or "what/how/which ..." with words the commands don't have.
        first = words[0].split("'")[0]
        free_speech = free_speech or (len(words) >= 3 and first in A.OPENERS
                                      and (first in ("why", "does", "did") or R.UNK in words))
        if not (doctor_open or free_speech) and MISTAKEN & set(words) and not SURE_STOP & set(words):
            shown = self._second_look(pcm)
            if shown:
                return shown
        found = R.decide(" ".join(words), 0.0, final=True, parse=self.parse)
        stop = found is not None and self._is_stop(found.text)
        # In a Doctor session "stop video" reaches us as "stop [unk]": that one is for whisper to read.
        if stop and not (free_speech or (doctor_open and R.UNK in words)):
            return found.text
        if free_speech or doctor_open:
            return None
        said = " ".join(known)
        if len(known) <= 2 and len(pcm) <= SHORT_S * 2 * VC.STT_SAMPLE_RATE:
            try:
                again = self._transcribe(pcm, check=True).split()
            except (OSError, ValueError):
                again = []
            if "stop" in again and set(again) <= {"stop", "all"}:
                return " ".join(again)
        if said in LOUDER | QUIETER and R.UNK not in words:
            return said
        if answer and R.UNK not in words and answer(said):
            return said
        page = self._page(pcm, words)
        if page:
            return page
        # The whole sentence is here, so it may end on "on", and name two numbers when it names two settings.
        whole = R.UNK not in words and (words[-1] == "on" or words[-1] not in R.DANGLING) \
            and not any(p.search(said) for p in R.SUSPECT)
        if whole and (M.parse(said) or S.parse(said) or (words[-1] == "on" and getattr(self.parse(said).intent, "action", "") == "on")):
            return said
        if found is not None:
            # Chat can come out as a level change ("I think the heater is fine" -> "isaac heater is five"): a change
            # must sound like one, or be nothing but a change that names its FrED ("fan forty on hung pi").
            intent = self.parse(found.text).intent
            short = intent.machine is not None and D.clean(found.text)
            if intent.action in ("set", "nudge") and ("is" in known or not (CHANGE_WORDS & set(known) or short)):
                return IGNORE
            return found.text
        if said == "no":
            return said
        half = bool(ABOUT & set(known)) and bool(VERBS & set(known)) and words.count(R.UNK) <= len(known)
        return AGAIN if half else IGNORE

    def _screen_words(self, pcm: bytes) -> str | None:
        """The clip heard with the screen's word list: a whole sentence of those words, or None."""
        try:
            heard = R.map_heard(self._transcribe(pcm, check=PAGE_LIST))
        except (OSError, ValueError):
            return None
        return heard if heard and R.UNK not in heard.split() else None

    def _second_look(self, pcm: bytes) -> str | None:
        """For a MISTAKEN line: only "show/open/go ...", clear trip, a photo or Talk off may replace what was heard."""
        heard = self._screen_words(pcm)
        page = S.parse(heard) if heard else None
        if not page:
            return None
        # Never "... all": too close to "kill all" to risk losing a stop.
        # A FrED's page needs its "pi": a quick "kill yoon" can come out as "show yoon".
        said = heard.split()
        looking = page.kind == "view" and said[0] in ("show", "open", "go") and "all" not in said \
            and (not page.machines or "pie" in said or "pi" in said)
        return heard if looking or page.kind in ("clear_trip", "photo") or heard == "go to sleep" else None

    def _page(self, pcm: bytes, words: list) -> str | None:
        """A second hearing with the screen's words, unless the command list already heard a whole command."""
        said = " ".join(w for w in words if w != R.UNK)
        intent = self.parse(said).intent if said else None
        if intent and R.UNK not in words and intent.action != "status":
            return None
        heard = self._screen_words(pcm)
        if not heard:
            return None
        if S.parse(heard):
            return heard
        found = self.parse(heard).intent
        return heard if found is not None and found.action in PAGE_ACTIONS else None

    def _is_stop(self, text: str) -> bool:
        intent = self.parse(text).intent
        return intent is not None and intent.action in ("stop", "stop_all")

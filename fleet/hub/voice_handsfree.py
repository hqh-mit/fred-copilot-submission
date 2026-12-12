"""Talk on host-pi's own screen ("hands-free" in the code; Hung, 7 Dec 2026): one touch turns it on, one click off.
While it is on the page sends every sentence it hears (static/kiosk-handsfree.js), the speaker answers, and Start or On happens only
after a spoken "yes". With it off, voice never switches anything on.

Only the identity of host-pi's own screen may use it: not a laptop, not Doctor mode's room mic, and nothing is
switched on while a Doctor caller could be speaking into the room. Start still goes to fred-core as its two requests
("start", then "confirm"), so fred-core's own rules and safety limits apply unchanged.
"""
from __future__ import annotations

import threading
from dataclasses import replace

from fleet.core import api
from fleet.doctor.commands import parse_doctor
from fleet.hub import ask
from fleet.hub import first_look
from fleet.hub import quick_words as Q
from fleet.hub import voice_many
from fleet.hub import voice_screen
from fleet.hub import voice_words as W
from fleet.voice import contract as VC
from fleet.voice import doubt as D
from fleet.voice import many as M
from fleet.voice import screen as S

SCREEN_USER = "host-pi screen"
IDLE_OFF_S = 600.0                      # no command for this long: hands-free turns itself off
ASK_S = 30.0                            # a spoken yes must come this soon after the question is asked
CONFIRM_GAP_S = api.CONFIRM_MIN_S + 0.2  # between fred-core's "start" and "confirm"
# Only these confirm. The grammar's looser yes ("ok", "sure", "go ahead") is too easy to say to someone else.
YES = frozenset(("yes", "yeah", "yep", "yes please", "yes start", "yes do it", "confirm", "confirmed", "yes confirm"))
PART_OF = {"temp_c": "heater", "spool_pct": "spool", "extruder_rpm": "extruder", "fan_pct": "fan"}
WAITING = ("needs_confirm", "needs_machine")
SEND = frozenset(("send", "send it"))   # the card's own button: for a level change, never for a Start or On
NOT_ON = "Cancelled: nothing was switched on."
# What host-pi's recogniser made of a bare "yes" (computer voices, 8 Dec). With a question waiting they are asked
# again, never taken as a yes.
MISHEARD_YES = ("does", "nozzle")
# Said after a level change that waits for a yes because Talk isn't sure of it (fleet/voice/doubt.py).
UNSURE = {"words": "Not sure I got that.", "noise": "It's noisy here.", "twice": "Not sure I got that."}


class HandsFree:
    def __init__(self, bridge):
        self.v = bridge
        self.until = 0.0
        self.words = Q.QuickWords()
        self.ears = threading.Lock()    # the screen sends a sentence without waiting for the one before it
        self.stops = {}                 # pi: how many Stops it has had (anything asked before a Stop is dropped)
        self.pending = None             # Talk's own question: what is missing from which sentence, until when
        self.several = voice_many.Several(self)
        self.asking = ask.Asking(self)
        self.first_look = first_look.FirstLook(self)
        self.screen = voice_screen.ScreenWords(self)

    def stopped(self, pis):
        for pi in pis:
            self.stops[pi] = self.stops.get(pi, 0) + 1

    @staticmethod
    def is_screen(me) -> bool:
        return me.get("role") == "kiosk" and me.get("user") == SCREEN_USER

    def on(self) -> bool:
        return self.v.hub.clock() < self.until

    def _keep(self):
        self.until = self.v.hub.clock() + IDLE_OFF_S

    def _control(self, me, on):
        """Level changes follow Voice control, which is on for the screen exactly while hands-free is."""
        self.v._enter(me)
        with self.v.lock:
            self.v._person(me)["switches"]["control"] = on

    def _newest(self, me, states):
        with self.v.lock:
            return self.v._newest(self.v._person(me, create=False), states)

    def _drop(self, me, reply=NOT_ON):
        """Cancel the screen's own waiting Start or On question."""
        card = self._newest(me, ("needs_confirm",))
        if card and card.get("_ask") and self.v._claim(card, WAITING, state="cancelled", needs=None, choices=[],
                                                       reply=reply):
            self.v._log(me, card)

    def lapse(self, me):
        """Hands-free ran out of time: put the screen back the way it was."""
        if self.until and not self.on() and self.is_screen(me):
            self.until = 0.0
            self._drop(me)
            self._control(me, False)

    def switch(self, me, on) -> dict:
        if not self.is_screen(me):
            self.v.hub._audit(me, "all", "voice_handsfree", False, "not the host-pi screen")
            return {"ok": False, "error": "Talk that can switch things on is on the host-pi screen only."}
        on = on is True
        self.pending = None
        self.asking.reset()
        if on:
            self._keep()
        else:
            self.until = 0.0
            self._drop(me)
        self._control(me, on)
        self.v.hub._audit(me, "all", "voice_handsfree", True, "on" if on else "off")
        return {"ok": True, "on": on, "idle_s": IDLE_OFF_S}

    def press(self, me, name, value) -> dict:
        """The screen's own buttons that go through /api/voice/switch."""
        if name == "handsfree":
            return self.switch(me, value)
        if name == "volume":
            return self.volume(me, value)
        if name == "alert":
            return self.alert(me, value)
        if not self.is_screen(me):
            return {"ok": False, "error": "Not for this screen."}
        return self.asking.send(me, value) if name == "task" else self.asking.answer(me, value)

    # ------------------------------------------------------------ the speaker
    def volume(self, me, step) -> dict:
        """Speaker volume on host-pi, one step up (1) or down (-1), or just read it (0)."""
        if not self.is_screen(me):
            return {"ok": False, "error": "The speaker is changed on the host-pi screen."}
        doctor = getattr(self.v.hub, "doctor", None)
        if doctor is None:
            return {"ok": False, "error": "No speaker service on this hub."}
        return doctor.media.volume(step if step in (1, -1) else 0)

    def _louder(self, me, text, step) -> dict:
        r = self.volume(me, step)
        t = self.v._new(me, "voice", text, kind="control")
        if not r.get("ok"):
            return self.v._end(me, t, summary="Volume", state="failed", reply=r.get("error") or "No speaker.")
        return self.v._end(me, t, summary="Volume", state="done", reply=f"Volume {r['percent']} percent.")

    # ------------------------------------------------------------ what was heard, and trips
    def _heard(self, me, text, outcome):
        """Every sentence Talk hears, acted on or not, in the hub's own database (words only, never sound)."""
        db = self.words.db
        self.v.hub._audit(me, "all", "heard", None,
                          f'"{text[:160]}" -> {outcome}' + (f" · voice {db:.0f} dB over room" if db is not None else ""))

    def alert(self, me, pi) -> dict:
        """A FrED has just tripped: a card for the screen's speaker to read, Talk on or off."""
        if not self.is_screen(me) or pi not in VC.MACHINES:
            return {"ok": False, "error": "Not for this screen."}
        tel = self.v.hub.core.view()["pis"][pi]["telemetry"] or {}
        if tel.get("state") != "tripped":
            return {"ok": False, "error": "Not tripped."}
        why = str(tel.get("trip") or "safety limit").rstrip(".")
        return self.v._end(me, self.v._new(me, "voice", "", kind="status"), summary=f"Trip · {pi}", state="answered",
                           machines=[pi], reply=f"Warning: {pi} tripped, {why}. Its heater and motors are off.")

    # ------------------------------------------------------------ Talk's own questions
    def _asked(self) -> dict | None:
        q = self.pending
        return q if q and self.v.hub.clock() < q["until"] else None

    def _question(self, me, text, piece, ask, target) -> dict:
        """One piece is missing: ask for it, and put the answer into the sentence."""
        self._keep()
        self._drop(me)
        self.pending = {"piece": piece, "line": text, "target": target, "until": self.v.hub.clock() + ASK_S}
        return self.v._end(me, self.v._new(me, "voice", text, kind="control"), summary="One more thing",
                           state="answered", reply=ask)

    def _unsure(self, me, intent, text, target, why) -> dict:
        """A level change Talk isn't sure of: it waits for a spoken yes, whatever its size."""
        v = self.v
        v._enter(me)
        intent = replace(intent, source="unsure")          # voice_words.readback makes it wait
        t = v._new(me, "voice", text)
        with v.lock:
            t["_intent"], t["intent"] = intent, intent.to_dict()
        out = v._dispatch(me, t, intent, target)
        if out["turn"]["state"] == "needs_confirm":
            out["turn"] = v._set(t, _ask=True, _expires=v.hub.clock() + ASK_S,
                                 reply=f"{out['turn']['reply'].replace(', or press Send', '')} {UNSURE[why]}")
        return out

    # ------------------------------------------------------------ from sound to words
    def _doctor_open(self, me) -> bool:
        doctor = getattr(self.v.hub, "doctor", None)
        return bool(doctor is not None and doctor.view(me).get("session"))

    def quick(self, me, wav):
        """The fast recogniser for the screen's open mic: words, None (use whisper), or a finished answer."""
        if not self.is_screen(me) or not self.on():
            return None
        with self.ears:                 # what was heard, and how loud, belong to one clip at a time
            return self._quick(me, wav)

    def _quick(self, me, wav):
        free = self._doctor_open(me) or bool(self.asking.listening())      # the next sentence is free speech
        said = self.words.hear(wav, doctor_open=free, answer=self._answers(me))
        if said in MISHEARD_YES and self._newest(me, ("needs_confirm",)):
            said = Q.UNSURE_YES
        if said is None or said not in (Q.IGNORE, Q.AGAIN, Q.UNSURE_YES):
            return said
        self._heard(me, self.words.heard, {Q.IGNORE: "ignored", Q.AGAIN: "half caught",
                                           Q.UNSURE_YES: "unsure confirm"}[said])
        waiting = self._newest(me, ("needs_confirm",))
        # With a question waiting, anything unclear gets one "Say confirm ...", not silence.
        nudge = waiting and not waiting.get("_nudged")
        if not nudge and (said != Q.AGAIN or waiting):
            out = {"ok": False, "ignored": True, "error": ""}
            key = "" if waiting or said != Q.IGNORE else Q.key_words(self.words.heard)
            return {**out, "key": key} if key else out
        if waiting:
            waiting["_nudged"] = True
        self._keep()                                   # a waiting question stays: "yes" can still answer it
        t = self.v._new(me, "voice", "(unclear)", kind="control")
        caught = " ".join(w for w in self.words.heard.split() if w != "[unk]")
        again = f"Say {VC.SAY_CONFIRM}, or cancel." if waiting else \
            "It's noisy: come closer and say it again." if (self.words.db or 99) < D.NOISY_DB else \
            f"I only caught: {caught}. Say it again." if caught else "Say that again."
        return self.v._end(me, t, summary="Didn't catch that", state="refused", reply=again)

    def _answers(self, me):
        """Which bare words answer the question that is open, so the recogniser's filter lets them through."""
        asked = self._asked()
        if asked:
            return lambda s: D.fill(asked["piece"], asked["line"], s, self.v.parse) is not None
        card = self._newest(me, WAITING)
        if card and card["state"] == "needs_machine":
            return lambda s: s in VC.MACHINE_ALIASES
        return None

    # ------------------------------------------------------------ one heard sentence
    def line(self, me, text, target=None) -> dict:
        if not self.is_screen(me) or not self.on():
            self.lapse(me)
            return {"ok": False, "error": "Talk is off.", "handsfree": False}
        before = self.pending
        out = self._line(me, text, target)
        if not out.get("ignored") and self.pending is before:
            self.pending = None                            # anything else done: the question is over
        turn = out.get("turn")
        self._heard(me, text, "ignored" if out.get("ignored") else f"{turn['summary']} ({turn['state']})" if turn
                    else "screen" if out.get("screen") else "refused")
        return out

    def _line(self, me, text, target) -> dict:
        v, said = self.v, W.norm(text)
        try:
            intent = v.parse(text).intent
        except Exception:  # noqa: BLE001  say() logs a grammar bug
            intent = None
        asked_for, words = self.asking.line(me, text, said, intent.action if intent else None)    # question, task
        if asked_for:
            return asked_for
        if words != text:                                  # "task stop all": nothing but a Stop
            return self._line(me, words, target)
        if said in Q.LOUDER or said in Q.QUIETER:
            self._keep()
            return self._louder(me, text, 1 if said in Q.LOUDER else -1)
        waiting = self._newest(me, WAITING)
        if VC.MACHINE_ALIASES.get(said) and waiting and waiting["state"] == "needs_machine":
            self._keep()
            return v.say(me, text, "voice", target)
        a = intent.action if intent else None
        if a in ("stop", "stop_all"):                      # first, and never behind anything
            self._keep()
            self._drop(me)
            return v.say(me, text, "voice", target)
        asked = self._asked()                              # "What number?" and the like
        if asked:
            if a == "no":
                self.pending = None
                self._keep()
                return v._end(me, v._new(me, "voice", text, kind="control"), summary="Cancelled", state="answered",
                              reply="Cancelled.")
            whole = D.fill(asked["piece"], asked["line"], text, v.parse)
            if whole:
                self.pending = None
                return self._line(me, whole, asked["target"])
        ignored = {"ok": True, "ignored": True}            # room talk: no card, no spoken answer
        if said in SEND and not waiting:                   # "send it" with record cards up: give it to the 27B
            sent = self.asking.send_last(me)
            if sent:
                self._keep()
                return sent
        page = S.parse(text)                               # the screen, limits, trips (fleet/voice/screen.py)
        if said in YES or said in SEND or a in ("yes", "no") or (page and page.kind == "save"):
            return self._answer(me, text, said, a, page, waiting, target) or ignored
        if parse_doctor(text) and (self._doctor_open(me) or "doctor" in said.split()):
            self._keep()                                   # Doctor mode's own words ("start video", "note ...")
            return v.say(me, text, "voice", target)
        if page:
            self._keep()
            return self.screen.line(me, page, text, target)
        several = M.parse(text)                             # several FrEDs or several parts in one sentence
        if several:
            self._keep()
            self._drop(me)
            return self.several.ask(me, several, text)
        cards = None if a == "off" else self.asking.guessed(me, text, a)      # "why ..." without the word "question"
        if cards:
            return cards
        if intent is None or (a == "status" and not (intent.machine or intent.setting or "status" in said.split())):
            gap = D.gap(text, v.parse) if intent is None else None
            return self._question(me, text, *gap, target) if gap else ignored
        self._keep()
        self._drop(me)
        if a in ("start", "on"):
            if intent.machine not in VC.MACHINES:          # never from the selected tile
                return self._question(me, text, "fred", "Which FrED?", target)
            return self._ask(me, intent, text)
        if a in ("set", "nudge"):
            why = self.words.doubt_of(text) or (None if D.clean(text) else "words")
            if why:
                return self._unsure(me, intent, text, target, why)
        return v.say(me, text, "voice", target)

    def _answer(self, me, text, said, a, page, waiting, target) -> dict | None:
        """A yes, no, "send" or "save it". None: it answers nothing that is waiting."""
        v, phrase = self.v, (waiting or {}).get("_phrase")
        if a == "no":
            if waiting:
                self._keep()
                return v.say(me, text, "voice", target)
            if not self.screen.armed():
                return None
            self._keep()                                   # "cancel" while a first Start press is waiting
            return self.screen.line(me, S.Page("cancel_start"), text, target)
        if not waiting:
            return None
        if phrase == "save":
            if not (page and page.kind == "save"):
                if said not in YES:
                    return None
                self._keep()
                return v._end(me, v._new(me, "voice", text, kind="control"), summary="Not saved yet",
                              state="answered", reply="Say save it, or no.")
        elif said not in YES and not (said in SEND and not waiting.get("_ask")):
            return None
        self._keep()
        out = v._yes(me, v._new(me, "voice", text, kind="control"), waiting)
        if out["turn"]["state"] != "done":
            return out
        return {"ok": True, "turn": v._pub_l(waiting)}      # the question's card ends with what really happened

    # ------------------------------------------------------------ start and on
    def _blocked(self, me, pi, part) -> str | None:
        if not self.on():
            return "Talk is off."
        doctor = getattr(self.v.hub, "doctor", None)
        session = doctor.view(me).get("session") if doctor is not None else None
        if session and session.get("callers"):
            return "Someone is on a Doctor call: use the buttons on this screen."
        c = self.v.hub.core.view()["pis"][pi]
        tel = c["telemetry"]
        if c["stale"] or not tel:
            return f"No contact with fred-core on {pi}."
        state = tel.get("state")
        if state == "tripped":
            return f"{pi} is tripped. Clear the trip first."
        if state == "running" and (tel.get("parts") or {}).get(part):
            return f"The {part} on {pi} is already on."
        if state != "running" and part != "heater":
            return f"{pi} isn't started. Say start {pi} first."
        return None

    def _ask(self, me, intent, text) -> dict:
        v = self.v
        part = "heater" if intent.action == "start" else PART_OF[intent.setting]
        pi = intent.machine
        t = v._new(me, "voice", text)
        with v.lock:
            t["_intent"], t["intent"] = intent, intent.to_dict()
        title = f"{'Start' if part == 'heater' else W.cap(part) + ' on'} · {pi}"
        why = self._blocked(me, pi, part)
        if why:
            return v._end(me, t, summary=title, state="refused", reply=why)
        key, stops = next(k for k, p in PART_OF.items() if p == part), self.stops.get(pi, 0)
        s, level = VC.SETTINGS[key], float(v.hub.core.view()["pis"][pi]["desired"][key])
        at = f"{W.fmt(level, s.decimals)} {s.say_unit}"
        say = f"Say {VC.SAY_CONFIRM} to"                              # first in the line: the bar cuts the end
        ask = f"{say} start {pi}, heater to {at}." if part == "heater" else f"{say} turn on the {part}, {pi}, at {at}."
        card = v._set(t, machines=[pi], summary=title, state="needs_confirm", needs="confirm", reply=ask,
                      detail="Asked by voice at the host-pi screen.", _ask=True, _expires=v.hub.clock() + ASK_S,
                      _exec=lambda: self._do(me, pi, part, stops))
        return {"ok": True, "turn": card}

    def _do(self, me, pi, part, stops) -> dict:
        v = self.v
        why = self._blocked(me, pi, part)              # things may have changed since the question
        if not why and self.stops.get(pi, 0) != stops:
            why = f"{pi} was stopped."
        if why:
            return {"state": "failed", "reply": why}
        core = v.hub.core
        if core.view()["pis"][pi]["telemetry"].get("state") == "running":
            r = core.request(me, pi, f"{part}_on")
            done = f"{W.cap(part)} on, {pi}."
        else:
            r = core.request(me, pi, "start")
            if r.get("ok"):
                self.v.sleep(CONFIRM_GAP_S)
                r = core.request(me, pi, "confirm")    # refused by fred-core if a Stop came in between
            done = f"{pi} started: heater on."
        ok = bool(r.get("ok"))
        return {"state": "done" if ok else "failed", "reply": done if ok else f"Not switched on: {r.get('error')}",
                "results": {pi: {"ok": ok, "state": r.get("state"), "error": None if ok else r.get("error")}},
                "detail": f"fred-core reply, {W.hms(v.hub.clock())}."}

    def refuse(self, me, t, title, pi) -> dict:
        """Start or On said with hands-free off (Talk button, a laptop, Doctor's room mic): nothing is switched on."""
        return self.v._end(me, t, summary=title, state="refused",
                           reply=f"For {pi}, use the host-pi screen: press the button, or Talk.",
                           detail="Voice switches things on only with Talk on at host-pi. Off and Stop always work.")

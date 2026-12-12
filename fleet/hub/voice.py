"""Voice and text commands on the hub (contract: fleet/voice/contract.py; design: docs/design-memos/voice-mode/SYNTHESIS.md).

Typed and spoken lines become text; the grammar (fleet/voice/grammar.py) turns it into an Intent, and this bridge runs
it through the hub's own role-checked doors: Hub.act (stop, photo, checks), Hub.stop_all, CoreBridge.set_setpoints and
CoreBridge.request (start, cancel). No language model is in the command path: it only answers questions, while up.
Per person (login, else user name), in memory: the newest TURNS_KEEP turns, and the safety switches (all OFF at hub
start and after SWITCH_IDLE_OFF_S without a command). Wording lives in fleet/hub/voice_words.py.
- Stop and STOP ALL work for every role, behind no switch, and never wait for a yes.
- Start and On by voice: only with Talk on at host-pi's screen, after a spoken yes (voice_handsfree.py).
- A change is "done" only when fred-core's own telemetry shows it (seq at least the one sent, the new value in force).
- A card made while Voice control was OFF is sent only by a press (answer "send"), never by a spoken or typed "yes".
- self.lock guards turns and switches. It is never held while calling the hub, speech, the model or sleep.
- Network calls (speech health) happen only in the health thread (start()); view() and say() read its cache.
"""
from __future__ import annotations

import collections
import logging
import math
import threading
import time
import uuid

from fleet import common as C
from fleet.hub import dictate as D
from fleet.hub import chat_tools as CT
from fleet.hub import lookup as L
from fleet.hub import voice_words as W
from fleet.hub import voice_core
from fleet.hub.voice_handsfree import PART_OF, HandsFree
from fleet.hub.core_bridge import CORE_CONTROL_ROLES
from fleet.voice import contract as VC

log = logging.getLogger("fred-hub.voice")

STEP_S = 0.1                       # poll step while waiting for fred-core to confirm a setpoint
HEALTH_EVERY_S = 10.0
SPEECH_WAIT_S = 20.0               # longest wait for the speech engine (one whisper or Piper job at a time)
MODEL_WAIT_S = 120.0                # one model call: the 4B over four Pis needs 47-67 s for a round after a tool result (9 Dec)
MAX_REPLY_CHARS = 400              # a model answer is cut to this
CHAT_CONTEXT = 3                   # earlier question/answer pairs sent to the model with a new question
WAITING = ("needs_confirm", "needs_machine")
REPLACED, STOPPED = "Replaced by a newer command: nothing was sent.", "Cancelled by Stop: nothing was sent."
SERVICES_OFF = {"stt": False, "tts": False, "model": False}
VERBS = {"off": "switch a part off", "on": "switch a part on", "checks": "run checks", "start": "start a FrED", "cancel": "cancel a start",
         "clear_trip": "clear a trip", "direction": "change the extruder direction", "tier2_on": "toggle Tier 2", "tier2_off": "toggle Tier 2"}


# The real services are imported on first use: `import fleet.hub.hub` works without them, and tests never load them.
def _speech():
    from fleet.voice import speech
    return speech


def _default_parse(text):
    from fleet.voice import grammar
    return grammar.parse(text)


class VoiceBridge:
    def __init__(self, hub, stt=None, tts=None, model=None, health=None, parse=None, executor=None, sleep=None,
                 tts_stream=None):
        self.hub = hub
        self.stt = stt or (lambda wav: _speech().transcribe(wav))                # -> text
        self.tts = tts or (lambda text: _speech().speak(text))                   # -> WAV bytes
        self.tts_stream = tts_stream or (lambda text: _speech().speak_stream(text))   # -> iterator of WAV files
        self.model = model or (lambda messages: _speech().ask_model(messages, timeout=MODEL_WAIT_S))   # -> text
        self.health = health or (lambda: _speech().health())     # -> {"stt", "tts", "model"}: health thread only
        self.parse = parse or _default_parse                     # -> contract.Parse
        self.handsfree = HandsFree(self)
        self.executor = executor or (lambda fn: threading.Thread(target=fn, name="voice-job", daemon=True).start())
        self.sleep = sleep or time.sleep                         # while waiting for fred-core
        self.speech = None                 # fleet.voice.speech (wav_info, LOCK, SpeechError), loaded on first use
        self.lock = threading.Lock()
        self.people: dict[str, dict] = {}
        self.services = dict(SERVICES_OFF)
        self.busy = 0                      # speech jobs (whisper or Piper) running now
        self.stamp = 0.0                   # newest time handed out: turns(since) never misses a change
        self.stopped = threading.Event()
        self.started = False

    # ------------------------------------------------------------ the turn store
    @staticmethod
    def key(me) -> str:
        return me.get("login") or me.get("user") or "unknown"

    def _person(self, me, create=True):
        """Under self.lock."""
        p = self.people.get(self.key(me))
        if p is None and create:
            p = self.people[self.key(me)] = {"turns": collections.deque(maxlen=VC.TURNS_KEEP),
                                             "switches": dict.fromkeys(VC.SWITCHES, False),
                                             "active": self.hub.clock()}
        return p

    def _stamp(self):
        """Under self.lock: a hub time later than every one handed out before."""
        self.stamp = max(self.hub.clock(), self.stamp + 0.001)
        return self.stamp

    def _tick(self, p, now, active=False):
        """Under self.lock: switches go OFF after SWITCH_IDLE_OFF_S without a command; cards waiting longer than
        CONFIRM_WAIT_S expire. active=True: this call is a command (restarts the idle time).
        Returns (switches_went_off, expired_turns) for _after_tick, which audits them outside the lock."""
        if p is None:
            return False, []
        off = any(p["switches"].values()) and now - p["active"] > VC.SWITCH_IDLE_OFF_S
        if off:
            p["switches"] = dict.fromkeys(VC.SWITCHES, False)
        if active:
            p["active"] = now
        expired = []
        for t in p["turns"]:
            if t["state"] in WAITING and now > t["_expires"]:
                t.update(state="expired", needs=None, choices=[], reply="Expired: nothing was sent.",
                         detail=f"No answer within {VC.CONFIRM_WAIT_S:g} s.", updated=self._stamp())
                expired.append(t)
        return off, expired

    def _after_tick(self, me, off, expired):
        if off:
            self.hub._audit(me, "all", "voice_switch", None,
                            f"voice switches off after {VC.SWITCH_IDLE_OFF_S / 60:g} min without a command")
        for t in expired:
            self._log(me, t)

    def _enter(self, me, turn_id=None):
        """Every command starts here: idle and expiry checks, then this person's turn `turn_id` (or None)."""
        now = self.hub.clock()
        with self.lock:
            p = self._person(me)
            off, expired = self._tick(p, now, active=True)
            t = next((x for x in p["turns"] if x["id"] == turn_id), None) if turn_id else None
        self._after_tick(me, off, expired)
        return t

    def _new(self, me, via, heard, kind="command"):
        with self.lock:
            now = self._stamp()
            t = {"id": uuid.uuid4().hex[:12], "ts": now, "updated": now, "who": self.key(me), "via": via,
                 "heard": heard, "kind": kind, "intent": None, "machines": [], "summary": "", "state": "understood",
                 "reply": "", "detail": "", "needs": None, "choices": [], "undo_until": None, "results": {},
                 "examples": [], "speak": via == "voice",
                 # private, never sent: what to run, how it was sent, whether it is audited yet
                 "_intent": None, "_expires": math.inf, "_plan": [], "_exec": None, "_lost": [], "_done": [], "_ctl_off": False,
                 "_note": "", "_how": "", "_logged": False}
            self._person(me)["turns"].append(t)
        return t

    @staticmethod
    def _pub(t):
        """Under self.lock: the turn as the page gets it (copies, private fields left out)."""
        out = {k: v for k, v in t.items() if not k.startswith("_")}
        out.update(machines=list(t["machines"]), choices=list(t["choices"]), examples=list(t["examples"]),
                   results={k: dict(v) for k, v in t["results"].items()},
                   intent=dict(t["intent"]) if t["intent"] else None)
        return out

    def _pub_l(self, t):
        with self.lock:
            return self._pub(t)

    def _set(self, t, **fields):
        with self.lock:
            t.update(fields)
            t["updated"] = self._stamp()
            return self._pub(t)

    def _claim(self, t, states, **fields):
        """Change a turn only if it is still in one of `states`: two presses of Send never send twice."""
        with self.lock:
            if t["state"] not in states:
                return False
            t.update(fields)
            t["updated"] = self._stamp()
            return True

    def _end(self, me, t, **fields):
        """A terminal state: set it, audit it once, hand back the answer for the page."""
        pub = self._set(t, **{"needs": None, "choices": [], **fields})
        self._log(me, t)
        return {"ok": True, "turn": pub}

    def _log(self, me, t):
        """One audit row per command or control line when it ends: done 1, refused or failed 0, anything else
        empty. Status questions, chat, help and repeat move nothing and are not audited."""
        with self.lock:
            intent = t["_intent"]
            if (t["_logged"] or t["kind"] not in ("command", "control") or t["state"] not in VC.TERMINAL_STATES
                    or (intent and intent.action in ("help", "repeat", "party_on", "party_off"))):
                return
            t["_logged"] = True
            ms, state = t["machines"], t["state"]
            detail = f'{t["via"]}: "{t["heard"]}" -> {t["summary"] or state} ({state}{t["_how"]})'
        ok = True if state == "done" else False if state in ("failed", "refused") else None
        self.hub._audit(me, ms[0] if len(ms) == 1 else "all", "voice", ok, detail)

    @staticmethod
    def _newest(p, states):
        """Under self.lock: this person's newest turn in one of `states`."""
        return next((t for t in reversed(p["turns"]) if t["state"] in states), None) if p else None

    def _switch_on(self, me, name):
        with self.lock:
            p = self._person(me, create=False)
            return bool(p and p["switches"].get(name))

    # ------------------------------------------------------------ page views
    def view(self, me) -> dict:
        """For /api/state. Never a network call: services come from the health thread (start())."""
        out = self.turns(me, None)
        return {"switches": out["switches"], "services": out["services"], "busy": self.busy > 0}

    def turns(self, me, since=0) -> dict:
        """This person's turns changed after `since` (all kept if 0; none if None), oldest first, plus switches,
        services and `now`, the next `since`."""
        try:
            since = None if since is None else float(since)
        except (TypeError, ValueError):
            since = 0.0
        now = self.hub.clock()
        with self.lock:
            p = self._person(me, create=False)
            off, expired = self._tick(p, now)
            keep = p["turns"] if p and since is not None else []
            since = since if since is not None and math.isfinite(since) else 0.0
            out = {"turns": [self._pub(t) for t in keep if t["updated"] > since],
                   "switches": dict(p["switches"]) if p else dict.fromkeys(VC.SWITCHES, False),
                   "services": dict(self.services)}
            self.stamp = out["now"] = max(now, self.stamp)     # every later change gets a later time
        self._after_tick(me, off, expired)
        return out

    # ------------------------------------------------------------ health (hub main calls start())
    def start(self) -> None:
        """Refresh speech and model health every HEALTH_EVERY_S in a daemon thread, so nothing else waits on it."""
        if self.started:
            return
        self.started = True
        threading.Thread(target=self._health_loop, name="voice-health", daemon=True).start()

    def close(self) -> None:
        self.stopped.set()

    def _health_loop(self):
        while not self.stopped.is_set():
            self.refresh()
            self.stopped.wait(HEALTH_EVERY_S)

    def refresh(self) -> dict:
        """Ask the speech services and the model whether they are up (network: the health thread, or a test)."""
        try:
            h = self.health() or {}
            s = {k: bool(h.get(k)) for k in SERVICES_OFF}
        except Exception as e:  # noqa: BLE001  speech missing or broken: everything reads as off
            log.debug("voice health failed: %s", e)
            s = dict(SERVICES_OFF)
        with self.lock:
            self.services = s
        return s

    # ------------------------------------------------------------ switches
    def switch(self, me, name, on) -> dict:
        """Only admin and operator may turn a switch ON; anyone may turn one OFF. Held per person, in memory."""
        if name in ("handsfree", "volume", "alert", "task", "answer"):   # host-pi screen only (voice_handsfree.py)
            return self.handsfree.press(me, name, on)
        if name not in VC.SWITCHES:
            return {"ok": False, "error": "Unknown switch."}
        on, label, role = on is True, VC.SWITCH_LABELS[name], me.get("role")
        if on and role not in C.OPS:
            self.hub._audit(me, "all", "voice_switch", False, f"{label} on: not allowed for role")
            return {"ok": False, "error": f"Your role ({role}) may not turn on {label}.",
                    "switches": self.view(me)["switches"]}
        self._enter(me)
        with self.lock:
            p = self._person(me)
            p["switches"][name] = on
            sw = dict(p["switches"])
        self.hub._audit(me, "all", "voice_switch", True, f"{label} {'on' if on else 'off'}")
        return {"ok": True, "switches": sw}

    # ------------------------------------------------------------ lines in
    def say(self, me, text, via="text", target=None) -> dict:
        """One typed or heard line -> a turn (POST /api/voice/say)."""
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "Nothing to say."}
        text = " ".join(text.split())
        if len(text) > VC.MAX_TEXT_CHARS:
            return {"ok": False, "error": f"Too long: keep it under {VC.MAX_TEXT_CHARS} characters."}
        target = target if target in VC.MACHINES else None
        if via == "handsfree":
            return self.handsfree.line(me, text, target)
        self.handsfree.lapse(me)
        via = via if via in ("voice", "text", "button") else "text"
        self._enter(me)
        doctor = getattr(self.hub, "doctor", None)   # doctor mode's words first (fleet/hub/doctor.py)
        if doctor is not None:
            me, job = doctor.line(me, text, via)
            if job:
                return self._job(me, self._new(me, via, text, kind="control"), job["title"], job["doing"], job["run"])
        pi = VC.MACHINE_ALIASES.get(W.norm(text))
        if pi:
            with self.lock:
                ask = self._newest(self._person(me), ("needs_machine",))
            if ask:                    # "Which FrED?" answered with just a name
                return self._pick(me, ask, pi, via)
        try:
            parsed = self.parse(text)
            intent, reason = parsed.intent, parsed.reason
        except Exception:  # noqa: BLE001  a grammar bug must not lose the line
            log.exception("grammar failed on %r", text)
            intent, reason = None, "The grammar failed on this line."
        t = self._new(me, via, text)
        if intent is None or intent.action not in VC.ACTIONS:
            return self._unknown(me, t, reason)
        with self.lock:
            t["_intent"], t["intent"] = intent, intent.to_dict()
        return self._dispatch(me, t, intent, target)

    def _dispatch(self, me, t, intent, target):
        a, m = intent.action, intent.machine
        if a in VC.CONTROL_ACTIONS:
            return self._control(me, t, intent)
        if a == "status":
            return self._status(me, t, intent, target)
        if a == "ask_tier3":
            return self._ask_tier3(me, t, intent)
        if a == "stop_all" or (a == "stop" and (m == VC.ALL or (m is None and target is None))):
            return self._stop_all(me, t)       # a stop aimed at nothing is STOP ALL: never ask "which?" first
        if m in VC.MACHINES:
            pis = [m]
        elif m == VC.ALL and a in ("set", "nudge", "tier2_on", "tier2_off", "off"):
            pis = list(VC.MACHINES)
        elif m is None and target:
            pis = [target]
        else:                                   # none named and no target, or "all" for a one-FrED action
            return {"ok": True, "turn": self._set(t, summary=W.title(intent, None), state="needs_machine",
                                                  needs="machine", choices=list(VC.MACHINES), reply="Which FrED?",
                                                  _expires=self.hub.clock() + VC.CONFIRM_WAIT_S)}
        return self._act(me, t, intent, pis)

    def _pick(self, me, t, pi, via):
        """A "Which FrED?" card gets its machine (a press, or the name said alone) and goes on from there."""
        if not self._claim(t, ("needs_machine",), state="understood", needs=None, choices=[], machines=[pi],
                           _expires=math.inf, speak=t["speak"] or via == "voice"):
            return {"ok": False, "error": "That card isn't asking for a FrED any more.", "turn": self._pub_l(t)}
        return self._act(me, t, t["_intent"], [pi])

    def _act(self, me, t, intent, pis):
        a, role, pi = intent.action, me.get("role"), pis[0]
        with self.lock:
            t["machines"] = list(pis)
        if a in ("set", "nudge"):
            return self._plan(me, t, intent, pis)
        where = pi if len(pis) == 1 else "all FrEDs"
        title = W.title(intent, where)
        if a in ("stop", "photo"):              # every role (the hub checks too)
            return self._job(me, t, title, "Stopping." if a == "stop" else "Taking a photo.",
                             lambda: self._do_agent(me, pi, "stop" if a == "stop" else "snapshot"))
        if a == "checks":
            if role not in C.OPS:
                return self._end(me, t, summary=title, state="refused", reply=f"Your role ({role}) may not {VERBS[a]}.",
                                 detail="Roles from the hub (roles.toml). Stop works for everyone.")
            return self._job(me, t, title, "Running checks.", lambda: self._do_agent(me, pi, "checks"))
        if role not in CORE_CONTROL_ROLES:
            return self._end(me, t, summary=title, state="refused", reply=f"Your role ({role}) may not {VERBS[a]}.",
                             detail="Roles from the hub (roles.toml). Stop works for everyone.")
        if a == "off":
            part = PART_OF[intent.setting]
            return self._job(me, t, title, "Switching off.", lambda: self._do_off(me, pis, part))
        if a in ("on", "start"):                 # switched on only through hands-free's spoken yes
            return self.handsfree.refuse(me, t, title, pi)
        if a in ("tier2_on", "tier2_off"):
            return self._plan_tier2(me, t, title, pis, a == "tier2_on")
        if a == "clear_trip":
            return voice_core.clear_trip(self, me, t, title, pi)
        if a == "direction":
            return voice_core.direction(self, me, t, intent, title, pi)
        return self._cancel(me, t, title, pi)

    def _run(self, me, t, fn):
        """Run fn in the executor; its answer (the end fields) ends the turn. A crash still ends it, as failed."""
        def work():
            try:
                fields = fn()
            except Exception as e:  # noqa: BLE001  the card must end, and say why
                log.exception("voice job failed")
                fields = {"state": "failed", "reply": "That failed on the hub.", "detail": str(e)[:200]}
            self._end(me, t, **fields)
        try:
            self.executor(work)
        except Exception:  # noqa: BLE001  no thread to be had: run it here rather than drop it (it may be a Stop)
            log.exception("voice executor failed; running the job inline")
            work()

    def _job(self, me, t, title, doing, fn):
        self._set(t, summary=title, state="running", reply=doing, needs=None, choices=[])
        self._run(me, t, fn)
        return {"ok": True, "turn": self._pub_l(t)}

    # ------------------------------------------------------------ control lines and presses
    def _control(self, me, t, intent):
        a = intent.action
        with self.lock:
            t["kind"] = "control"
            p = self._person(me)
            card = self._newest(p, ("needs_confirm",) if a == "yes" else WAITING)
            last = next((x for x in reversed(p["turns"]) if x["kind"] != "control" and x["reply"]), None)
        if a == "yes":
            return self._yes(me, t, card)
        if a == "no":
            if card is None:
                return self._end(me, t, summary="No", state="answered", reply="Nothing is waiting.")
            if self._claim(card, WAITING, state="cancelled", needs=None, choices=[],
                           reply="Cancelled: nothing was sent."):
                self._log(me, card)
            return self._end(me, t, summary=f"No · {card['summary']}", machines=list(card["machines"]),
                             state="done", reply="Cancelled.")
        if a == "undo":
            return self._undo_said(me, t)
        if a == "repeat":
            return self._end(me, t, summary="Again", state="answered",
                             reply=last["reply"] if last else "Nothing to say again.",
                             detail=f"Repeats: {last['summary'] or last['heard']}" if last else "")
        if a == "quiet":
            return self._end(me, t, summary="Quiet", state="done", reply="", speak=False,
                             detail="The page stops speaking.")
        if a == "party_on":
            if hasattr(self.hub, "set_party"):
                r = self.hub.set_party(True, me=me)
                if isinstance(r, dict) and not r.get("ok"):
                    err = r.get("error") or "Not allowed for your role."
                    return self._end(me, t, summary="Party mode refused", state="refused",
                                     reply=err, detail=err)
            return self._end(me, t, summary="Party mode ON", state="done",
                             reply="Party mode engaged. Four Raspberry Pis. Twenty-seven billion parameters.",
                             detail="Cosmetic UI disco mode only; no actuators touched. Auto-clears on any alert or STOP.")
        if a == "party_off":
            if hasattr(self.hub, "set_party"):
                self.hub.set_party(False)
            return self._end(me, t, summary="Party mode OFF", state="done",
                             reply="Party mode off. Back to business.",
                             detail="Returned to standard view.")
        return self._end(me, t, summary="Help", state="answered", examples=list(VC.EXAMPLES),
                         reply="Name a setting and a FrED, ask for status, or say stop.",
                         detail="By voice: heater, fan, spool, extruder and target diameter; each part off; Tier 2 "
                                "on/off; clear trip; ask the advisor; status; stop; photo; checks. Start and On need "
                                "Talk on at the host-pi screen.")

    def _yes(self, me, t, card):
        if card is None:
            return self._end(me, t, summary="Confirm", state="answered", reply="Nothing is waiting for confirm.")
        title, machines = f"Confirm · {card['summary']}", list(card["machines"])
        if card["_ctl_off"] or not self._switch_on(me, "control"):
            return self._end(me, t, summary=title, machines=machines, state="refused",
                             reply="Voice control is off: press Send.",
                             detail="Made with Voice control off, or it is off now: only a press sends this card.")
        with self.lock:
            card["speak"] = card["speak"] or t["via"] == "voice"
        out = self._end(me, t, summary=title, machines=machines, state="done", reply="Sending.")
        if not self._send(me, card, f", {'spoken' if t['via'] == 'voice' else 'typed'} confirm"):
            out = {"ok": True, "turn": self._set(t, reply="Already sent.")}
        return out

    def answer(self, me, turn_id, answer) -> dict:
        """A press on a card: "send", "cancel", or a machine for "Which FrED?" (POST /api/voice/answer)."""
        t = self._enter(me, turn_id) if isinstance(turn_id, str) else None
        if t is None:
            return {"ok": False, "error": "That card is gone."}
        if answer in VC.MACHINES:
            return self._pick(me, t, answer, "button")
        if answer == "send":
            if not self._send(me, t, ", Send pressed"):
                return {"ok": False, "error": f"Nothing to send: this card is {t['state'].replace('_', ' ')}.",
                        "turn": self._pub_l(t)}
            return {"ok": True, "turn": self._pub_l(t)}
        if answer == "cancel":
            if not self._claim(t, WAITING, state="cancelled", needs=None, choices=[],
                               reply="Cancelled: nothing was sent."):
                return {"ok": False, "error": "This card isn't waiting.", "turn": self._pub_l(t)}
            self._log(me, t)
            return {"ok": True, "turn": self._pub_l(t)}
        return {"ok": False, "error": "Answer send, cancel or a FrED name."}

    def drop_waiting(self, me, pis, reply=STOPPED, about=None):
        """Cancel anyone's waiting cards that touch `pis` (after a Stop, or a newer command): they must never go out."""
        if reply == STOPPED:
            self.handsfree.stopped(pis)
        with self.lock:
            cards = [t for p in self.people.values() for t in p["turns"] if t["state"] in WAITING
                     and (not t["machines"] or set(t["machines"]) & set(pis)) and (about is None or about(t["_intent"]))]
        for t in cards:
            if self._claim(t, WAITING, state="cancelled", needs=None, choices=[], reply=reply):
                self._log(me, t)

    # ------------------------------------------------------------ setting changes (set, nudge)
    def _plan(self, me, t, intent, pis):
        """Old -> new for each machine from the hub's desired values; then refuse, wait for a yes/Send, or send."""
        s, v, role = VC.SETTINGS.get(intent.setting), intent.value, me.get("role")
        where = pis[0] if len(pis) == 1 else "all FrEDs"
        if s is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return self._end(me, t, summary=f"Change · {where}", state="refused", reply="Name a setting and a number.",
                             examples=list(VC.EXAMPLES))
        if role not in CORE_CONTROL_ROLES:
            return self._end(me, t, summary=f"{s.short} · {where}", state="refused",
                             reply=f"Your role ({role}) may not change settings.",
                             detail="Roles from the hub (roles.toml). Stop works for everyone.")
        self.drop_waiting(me, pis, REPLACED, lambda i: i.action in ("set", "nudge") and i.setting == intent.setting)
        desired = {pi: c["desired"] for pi, c in self.hub.core.view()["pis"].items()}
        plan, lost, edge = [], [], {}
        for pi in pis:
            d = desired.get(pi)
            if not d:
                lost.append(pi)
                continue
            old = float(d[s.key])
            new = round(v if intent.action == "set" else old + v, 6)
            if intent.action == "nudge" and not s.lo <= new <= s.hi:     # a nudge stops at the limit, and says so
                new, edge[pi] = (s.hi, "the most it goes") if new > s.hi else (s.lo, "the lowest")
            if not s.lo <= new <= s.hi:        # a set out of range is refused with the range, never clamped
                return self._end(me, t, summary=f"{s.short} · {where} · {W.fmt(new, s.decimals)} {s.unit}",
                                 state="refused", reply=f"Out of range: {s.name} is {s.lo:g} to {s.hi:g} {s.say_unit}.",
                                 detail=f"Asked for {W.fmt(new, s.decimals)} {s.unit} on {pi}. Limits from fred-core "
                                        "(fleet/core/api.py).")
            plan.append((pi, s.key, old, new))
        no_contact = {pi: {"ok": False, "state": None, "error": "No contact with fred-core."} for pi in lost}
        if not plan:
            return self._end(me, t, summary=f"{s.short} · {where}", state="failed", results=no_contact,
                             reply=f"No contact with fred-core on {lost[0] if len(lost) == 1 else 'any FrED'}.",
                             detail="The hub learns a FrED's settings from fred-core's first telemetry.")
        note = edge.get(plan[0][0], "") if len(plan) == 1 else ""
        if all(abs(x[3] - x[2]) < 1e-9 for x in plan):      # nothing would change: say so, send nothing
            pi, _, old, _ = plan[0]
            return self._end(me, t, summary=f"{s.short} · {where} · {W.fmt(old, s.decimals)} {s.unit}", state="done",
                             reply=f"{W.cap(s.name)} on {W.join(x[0] for x in plan)} is already at "
                                   f"{W.fmt(old, s.decimals)} {s.say_unit}{', ' + note if note else ''}.",
                             detail="The hub's desired values for fred-core; nothing sent.")
        why, control = W.readback(intent, plan, len(pis) > 1), self._switch_on(me, "control")
        with self.lock:
            t.update(machines=[x[0] for x in plan], summary=W.change_title(s, plan, where, intent),
                     results=no_contact, _plan=plan, _lost=lost, _note=note)
        if not control or why:
            missing = f" No contact with fred-core on {W.join(lost)}." if lost else ""
            return {"ok": True, "turn": self._set(
                t, state="needs_confirm", needs="confirm", _ctl_off=not control,
                _expires=self.hub.clock() + VC.CONFIRM_WAIT_S,
                reply=W.ask_words(W.change_words(s, plan, where, intent, note), control),
                detail=(why or "Voice control is off: nothing moves until Send.") + missing)}
        self._send(me, t, ", voice control on", states=("understood",))
        return {"ok": True, "turn": self._pub_l(t)}

    def _send(self, me, t, how, states=("needs_confirm",)):
        """Run a card's planned change, once (Send, a yes, or Voice control on). False if it was not waiting."""
        if not self._claim(t, states, state="running", needs=None, choices=[], reply="Sending.", _how=how):
            return False
        fn = t["_exec"] or (lambda: self._apply(me, t["_plan"], t["_lost"], note=t["_note"]))
        self._run(me, t, fn)
        return True

    def _apply(self, me, plan, lost=(), back=False, note=""):
        """Send each (pi, key, old, new) through CoreBridge.set_setpoints (roles, limits, audit), then wait in STEP_S
        steps, up to CONFIRM_TIMEOUT_S, until each Pi's fred-core telemetry has seq >= the seq sent and the new value
        in force. Returns the turn's end fields, with Undo when a change reached the hub's desired values."""
        s = VC.SETTINGS[plan[0][1]]
        results = {pi: {"ok": False, "state": None, "error": "No contact with fred-core."} for pi in lost}
        sent, errors = {}, {}
        part, off = PART_OF.get(plan[0][1]), []     # a new level on a switched-off part changes nothing yet: say so
        for pi, key, old, new in plan:
            r = self.hub.core.set_setpoints(me, pi, {key: new})
            if r.get("ok"):
                with self.hub.core.lock:
                    sent[pi] = self.hub.core.seq[pi]     # this message, or a later heartbeat that carries it too
            else:
                errors[pi] = r.get("error") or "Not sent."
                results[pi] = {"ok": False, "state": None, "error": errors[pi]}
        want = {pi: (key, new) for pi, key, _, new in plan}
        sent_at, seen_at, waiting = self.hub.clock(), None, dict(sent)
        steps = int(round(VC.CONFIRM_TIMEOUT_S / STEP_S))
        for step in range(steps + 1):
            if waiting:
                pis = self.hub.core.view()["pis"]
                for pi in list(waiting):
                    tel = pis[pi]["telemetry"] or {}
                    got, seq = (tel.get("setpoints") or {}).get(want[pi][0]), tel.get("seq")
                    if (isinstance(seq, (int, float)) and seq >= waiting[pi] and isinstance(got, (int, float))
                            and abs(got - want[pi][1]) < 1e-9):
                        results[pi] = {"ok": True, "state": tel.get("state"), "error": None}
                        if tel.get("state") == "running" and (tel.get("parts") or {}).get(part) is False:
                            off.append(pi)
                        seen_at = self.hub.clock()
                        del waiting[pi]
            if not waiting or step == steps:
                break
            self.sleep(STEP_S)
        for pi in waiting:
            results[pi] = {"ok": False, "state": None, "error": f"Not confirmed within {VC.CONFIRM_TIMEOUT_S:g} s."}
        state = ("done" if all(results[x[0]]["ok"] for x in plan) else "failed" if errors else "unconfirmed")
        fields = {"state": state, "results": results,
                  "reply": W.applied_words(s, plan, results, list(waiting), errors, back, note)
                  + (f" No contact with fred-core on {W.join(lost)}." if lost else "")
                  + (f" The {part} is switched off on {W.join(off)}." if off else ""),
                  "detail": (f"fred-core telemetry, {W.hms(seen_at)}." if state == "done" else
                             f"Sent {W.hms(sent_at)}; fred-core telemetry didn't show it within "
                             f"{VC.CONFIRM_TIMEOUT_S:g} s." if state == "unconfirmed" else
                             "Hub: " + " ".join(f"{pi}: {e}" for pi, e in errors.items()))}
        done = [x for x in plan if x[0] in sent]
        if done and not back:
            fields.update(_done=done, undo_until=self.hub.clock() + VC.UNDO_S)
        return fields

    # ------------------------------------------------------------ undo
    def undo(self, me, turn_id) -> dict:
        """The Undo press on a card (POST /api/voice/undo): its old values back, within UNDO_S of it ending."""
        card = self._enter(me, turn_id) if isinstance(turn_id, str) else None
        if card is None:
            return {"ok": False, "error": "That card is gone."}
        with self.lock:
            until = card["undo_until"] if card["_done"] else None
        if until is None:
            return {"ok": False, "error": "Nothing to undo on this card."}
        if self.hub.clock() > until:
            return {"ok": False, "error": f"Too late: Undo lasts {VC.UNDO_S:g} s."}
        return self._undo(me, self._new(me, "button", "Undo", kind="control"), card)

    def _undo_said(self, me, t):
        """A spoken or typed "undo": this person's newest change, within UNDO_S, only with Voice control on."""
        now = self.hub.clock()
        with self.lock:
            card = next((x for x in reversed(self._person(me)["turns"]) if x["_done"]), None)
            until = card["undo_until"] if card else None
        if until is None or now > until:
            return self._end(me, t, summary="Undo", state="refused",
                             reply=f"Nothing to undo: Undo lasts {VC.UNDO_S:g} seconds.")
        if not self._switch_on(me, "control"):
            return self._end(me, t, summary=f"Undo · {card['summary']}", machines=list(card["machines"]),
                             state="refused", reply="Voice control is off: press Undo.")
        return self._undo(me, t, card)

    def _undo(self, me, t, card):
        """Put `card`'s old values back the same way they were changed: set_setpoints, then fred-core confirms."""
        role = me.get("role")
        if role not in CORE_CONTROL_ROLES:
            return self._end(me, t, summary="Undo", state="refused", reply=f"Your role ({role}) may not change settings.")
        with self.lock:
            ok = card["undo_until"] is not None and self.hub.clock() <= card["undo_until"]
            if ok:
                card.update(undo_until=None, updated=self._stamp())     # one undo per change: its button goes
            plan = [(pi, key, new, old) for pi, key, old, new in card["_done"]]
            t["machines"] = [x[0] for x in plan]
        s = VC.SETTINGS[plan[0][1]]
        title = f"Undo · {W.change_title(s, plan, plan[0][0] if len(plan) == 1 else 'all FrEDs')}"
        if not ok:
            return self._end(me, t, summary=title, state="refused",
                             reply=f"Too late: Undo lasts {VC.UNDO_S:g} seconds.")
        desired = {pi: c["desired"] for pi, c in self.hub.core.view()["pis"].items()}
        moved = [pi for pi, key, cur, _ in plan if not desired.get(pi) or abs(desired[pi][key] - cur) > 1e-9]
        if moved:
            return self._end(me, t, summary=title, state="refused", reply=f"Not undone: {W.join(moved)} changed since.",
                             detail="It was changed again after this card; Undo never overwrites that.")
        return self._job(me, t, title, "Putting it back.", lambda: self._apply(me, plan, back=True))

    # ------------------------------------------------------------ the fleet agent: stop, STOP ALL, photo, checks
    def _stop_all(self, me, t):
        with self.lock:
            t["machines"] = list(VC.MACHINES)
        return self._job(me, t, "STOP ALL · all FrEDs", "Stopping every FrED.",
                         lambda: W.stop_all_result(self.hub.stop_all(me)))

    def _do_agent(self, me, pi, action):
        """Stop, photo or checks through Hub.act: the fleet agent's own reply decides done or failed."""
        r = self.hub.act(me, pi, action)
        return W.agent_result(pi, action, r, W.hms(self.hub.clock()))

    # ------------------------------------------------------------ fred-core: one part Off (On: voice_handsfree.py)
    def _do_off(self, me, pis, part):
        """The part's Off button on each FrED; fred-core's own reply decides done or failed. FrEDs in contact go
        first, so a silent one never delays the others."""
        cores = self.hub.core.view()["pis"]
        results = {}
        for pi in sorted(pis, key=lambda x: bool(cores[x]["stale"] or not cores[x]["telemetry"])):
            r = self.hub.core.request(me, pi, f"{part}_off")
            ok = bool(r.get("ok"))
            results[pi] = {"ok": ok, "state": r.get("state"), "error": None if ok else r.get("error") or "No answer."}
        good, bad = [x for x in pis if results[x]["ok"]], [x for x in pis if not results[x]["ok"]]
        reply = [f"{W.cap(part)} off on {W.join(good)}."] if good else []
        if bad:
            why = f": {W.lc(results[bad[0]]['error'])}" if len(bad) == 1 else "."
            reply.append(f"{W.cap(part)} not switched off on {W.join(bad)}{why} Say stop.")
        return {"state": "failed" if bad else "done", "reply": " ".join(reply), "results": results,
                "detail": f"fred-core reply, {W.hms(self.hub.clock())}."}

    # ------------------------------------------------------------ fred-core: cancel a waiting start
    def _cancel(self, me, t, title, pi):
        tel = self.hub.core.view()["pis"][pi]["telemetry"]
        if tel and tel.get("state") != "armed":           # never heard from: ask anyway, it is harmless
            return self._end(me, t, summary=title, state="answered", reply=f"{pi} isn't waiting for a start.",
                             detail="fred-core telemetry.")
        return self._job(me, t, title, "Cancelling.", lambda: self._do_cancel(me, pi))

    def _do_cancel(self, me, pi):
        r = self.hub.core.request(me, pi, "cancel")
        ok, err = bool(r.get("ok")), r.get("error") or "No answer."
        return {"state": "done" if ok else "failed", "detail": "fred-core reply.",
                "results": {pi: {"ok": ok, "state": r.get("state"), "error": None if ok else err}},
                "reply": f"Start on {pi} cancelled." if ok else f"Cancel on {pi} failed: {W.lc(err)}"}

    # ------------------------------------------------------------ Tier 2, 27B Advisor (clear trip: voice_core.py)
    def _plan_tier2(self, me, t, title, pis, enabled):
        control, verb = self._switch_on(me, "control"), "Enable" if enabled else "Disable"
        where = pis[0] if len(pis) == 1 else "all FrEDs"
        self.drop_waiting(me, pis, REPLACED, lambda i: i.action.startswith("tier2_"))
        with self.lock:
            t.update(machines=list(pis), summary=title, _exec=lambda: self._do_tier2(me, pis, enabled))
        if not control or len(pis) > 1:
            return {"ok": True, "turn": self._set(
                t, state="needs_confirm", needs="confirm", _ctl_off=not control,
                _expires=self.hub.clock() + VC.CONFIRM_WAIT_S, reply=W.ask_words(f"{verb} Tier 2 on {where}", control),
                detail="All FrEDs: confirm before sending." if control else "Voice control is off: nothing changes until Send.")}
        self._send(me, t, ", voice control on", states=("understood",))
        return {"ok": True, "turn": self._pub_l(t)}

    def _do_tier2(self, me, pis, enabled):
        word, results, errs = ("enabled" if enabled else "disabled"), {}, {}
        for pi in pis:
            r = self.hub.core.set_tier2_enabled(me, pi, enabled)
            ok, err = bool(r.get("ok")), r.get("error")
            results[pi] = {"ok": ok, "state": word if ok else None, "error": None if ok else (err or "Failed.")}
            if not ok:
                errs[pi] = err or "Failed."
        if errs:
            return {"state": "failed", "results": results, "reply": f"Tier 2 failed on {W.join(errs)}.",
                    "detail": "Hub: " + " ".join(f"{pi}: {e}" for pi, e in errs.items())}
        where = pis[0] if len(pis) == 1 else f"all {len(pis)} FrEDs"
        return {"state": "done", "results": results, "reply": f"Tier 2 {word} on {where}.",
                "detail": "Hub Tier 2 fast-rule supervisor."}

    def _ask_tier3(self, me, t, intent):
        role, note = me.get("role"), (intent.what or "").strip()
        if role not in C.OPS:
            return self._end(me, t, summary="Advisor", state="refused",
                             reply=f"Your role ({role}) may not ask the Advisor.",
                             detail="Roles from the hub (roles.toml).")
        t3 = getattr(self.hub, "tier3", None)
        if t3 is None:
            return self._end(me, t, summary="Advisor", state="failed",
                             reply="The Advisor is not configured on this hub.")
        r = t3.start(me, note)
        if not r.get("ok"):
            return self._end(me, t, summary="Advisor", state="failed",
                             reply=r.get("error") or "The Advisor could not start.")
        return self._end(me, t, summary="Advisor", state="done",
                         reply="Advisor started: see the Advisor tab.",
                         detail=f"Run {r.get('id')}" + (f" · {note}" if note else ""))

    # ------------------------------------------------------------ status: live data, no model
    def _status(self, me, t, intent, target):
        m = intent.machine
        pi = m if m in VC.MACHINES else None if m == VC.ALL else target
        what = intent.what if intent.what in VC.STATUS_WHAT else W.WHAT_OF.get(intent.setting, "all")
        v = self.hub.view(me)
        ag, co = v["pis"], v["core"]["pis"]
        reply, detail = (W.status_one(pi, what, ag.get(pi) or {}, co.get(pi) or {}, self.hub.clock()) if pi
                         else W.status_fleet(what, ag, co))
        return self._end(me, t, kind="status", summary=f"Status · {pi or 'all FrEDs'}", state="answered",
                         machines=[pi] if pi else list(VC.MACHINES), reply=reply, detail=detail)

    # ------------------------------------------------------------ not a command: the model, or examples
    def _unknown(self, me, t, reason):
        """Typed lines and spoken questions go to the model while its health check (cached) says it is up; anything
        else gets examples."""
        with self.lock:
            up = self.services["model"]
        if not (up and (t["via"] == "text" or W.is_question(t["heard"]))):
            return self._end(me, t, kind="unknown", summary="Not understood", state="answered",
                             reply="I didn't get that.", examples=list(VC.EXAMPLES),
                             detail=(reason or "Not a command.") + ("" if up else " Model offline."))
        if no := L.chat_refusal(getattr(self.hub, "models", None), t["heard"]):
            return self._end(me, t, kind="chat", summary="Question", state="answered", reply=no, detail=L.WHY)
        self._set(t, kind="chat", summary="Question", state="thinking")
        messages = self._chat(me, t)

        def ask():
            try:     # the model may look things up first (chat_tools.py: read-only, as this person)
                text, used = CT.converse(self.hub, me, self.model, messages)
                text = " ".join(text.split())
            except Exception as e:  # noqa: BLE001  SpeechError or anything else: the card says so
                return {"state": "failed", "reply": "The model didn't answer.", "detail": f"Language model: {e}"[:200]}
            if len(text) > MAX_REPLY_CHARS:
                text = text[:MAX_REPLY_CHARS - 1].rsplit(" ", 1)[0] + "…"
            looked = f"language model on the FrED Pis; looked up: {', '.join(used)}" if used else "language model on the FrED Pis"
            return ({"state": "answered", "reply": text, "detail": looked} if text else
                    {"state": "failed", "reply": "The model gave no answer.", "detail": "language model on the FrED Pis"})
        self._run(me, t, ask)
        return {"ok": True, "turn": self._pub_l(t)}

    def _chat(self, me, t):
        """For the model: a short system prompt with the fleet now, the last few answers, then the question."""
        v = self.hub.view(me)
        fleet = W.status_fleet("all", v["pis"], v["core"]["pis"])[0]
        msgs = [{"role": "system", "content": "You are FrED Copilot, the assistant for four FrED fibre extrusion "
                 f"devices (MIT 2.sFrED). Fleet now: {fleet} Answer in one or two short sentences. You cannot control "
                 "machines: to change one, the person says a command such as 'fan on isaac-pi to 40 percent'."
                 + CT.HELP + L.chat_rule(getattr(self.hub, "models", None))}]
        with self.lock:
            past = [x for x in self._person(me)["turns"] if x["kind"] == "chat" and x["state"] == "answered"]
        for x in past[-CHAT_CONTEXT:]:
            msgs += [{"role": "user", "content": x["heard"]}, {"role": "assistant", "content": x["reply"]}]
        return msgs + [{"role": "user", "content": t["heard"]}]

    # ------------------------------------------------------------ speech (whisper and Piper on host-pi)
    def _speech_job(self, fn):
        """fn(speech) under speech.LOCK -> (result, None) or (None, error words). One whisper or Piper job at a time:
        the caller holds the lock (speech.py never takes it). `busy` shows on the page meanwhile."""
        try:
            if self.speech is None:
                self.speech = _speech()
        except ImportError:
            return None, "Speech isn't installed on the hub."
        sp = self.speech
        if not sp.LOCK.acquire(timeout=SPEECH_WAIT_S):
            return None, "Speech is busy: try again."
        with self.lock:
            self.busy += 1
        try:
            return fn(sp), None
        except Exception as e:  # noqa: BLE001  SpeechError carries plain words; anything else is logged
            if not isinstance(e, sp.SpeechError):
                log.exception("speech job failed")
            return None, str(e) if isinstance(e, sp.SpeechError) else "Speech failed on the hub."
        finally:
            with self.lock:
                self.busy -= 1
            sp.LOCK.release()

    def audio(self, me, wav, target=None, dictate=False) -> dict:
        """A recorded clip -> whisper -> say(), or just the words (dictate.py). No audio is kept."""
        text, err = self.handsfree.quick(me, wav) if dictate else None, None     # None: whisper
        if isinstance(text, dict):
            return text
        if text is None:
            text, err = self._speech_job(lambda sp: D.hear(sp, wav, self.stt))
        if err:
            return {"ok": False, "error": err}
        heard = W.clean_heard(text)[:VC.MAX_TEXT_CHARS]
        if not heard:
            return {"ok": False, "error": "I didn't hear anything."}
        if getattr(self.hub, "doctor", None) is not None:
            self.hub.doctor.heard_wav(me, wav)       # a spoken note keeps its sound
        if dictate and not D.spoken_stop(self.parse, heard):
            return {"ok": True, "heard": heard}
        r = self.say(me, heard, "voice", target)
        return ({"ok": True, "heard": heard, "turn": r["turn"]} if r.get("ok")
                else {"ok": False, "heard": heard, "error": r.get("error")})

    def _reply_text(self, me, turn_id):
        """(the speakable reply of this person's turn, None) or ("", {"ok": False, "error"})."""
        with self.lock:
            p = self._person(me, create=False)
            t = next((x for x in p["turns"] if x["id"] == turn_id), None) if p and isinstance(turn_id, str) else None
            text = W.speakable(t["reply"]) if t else ""
        if not text:
            return "", {"ok": False, "error": "That card is gone." if t is None else "Nothing to say."}
        return text, None

    def speak(self, me, turn_id):
        """The reply of this person's turn read aloud by Piper: WAV bytes, or {"ok": False, "error"}."""
        text, out = self._reply_text(me, turn_id)
        if out:
            return out
        wav, err = self._speech_job(lambda sp: self.tts(text))
        if err or not isinstance(wav, (bytes, bytearray)) or not wav:
            return {"ok": False, "error": err or "Text to speech gave no sound."}
        return bytes(wav)

    def speak_stream(self, me, turn_id):
        """The reply of this person's turn read aloud phrase by phrase: an iterator of WAV files (one per phrase, as
        Piper makes them; speech.speak_stream), or {"ok": False, "error"} when not even the first phrase came.
        The iterator holds speech.LOCK (and counts as busy) until it is finished or closed: the caller must close it
        (hub.py does, in a finally), and should, as soon as the page hangs up."""
        text, out = self._reply_text(me, turn_id)
        if out:
            return out
        try:
            if self.speech is None:
                self.speech = _speech()
        except ImportError:
            return {"ok": False, "error": "Speech isn't installed on the hub."}
        sp = self.speech
        if not sp.LOCK.acquire(timeout=SPEECH_WAIT_S):
            return {"ok": False, "error": "Speech is busy: try again."}
        with self.lock:
            self.busy += 1
        held = _Held(sp.LOCK, self)
        try:
            held.pieces = iter(self.tts_stream(text))
        except Exception as e:  # noqa: BLE001  SpeechError carries plain words; anything else is logged
            held.close()
            if not isinstance(e, sp.SpeechError):
                log.exception("speech stream failed")
            return {"ok": False, "error": str(e) if isinstance(e, sp.SpeechError) else "Speech failed on the hub."}
        return held


class _Held:
    """An iterator of speech pieces that holds speech.LOCK, and the bridge's busy count, until it ends, fails or is
    closed (whichever comes first; close() is safe to call again)."""

    def __init__(self, lock, bridge):
        self.lock, self.bridge, self.pieces, self.closed = lock, bridge, iter(()), False

    def __iter__(self):
        return self

    def __next__(self):
        if self.closed:
            raise StopIteration
        try:
            return next(self.pieces)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            close = getattr(self.pieces, "close", None)
            if close:
                close()                         # hangs up on the TTS server: it stops making phrases
        finally:
            with self.bridge.lock:
                self.bridge.busy -= 1
            self.lock.release()

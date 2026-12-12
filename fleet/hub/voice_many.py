"""Talk, several FrEDs or several parts in one sentence (fleet/voice/many.py reads it; fleet/hub/voice_handsfree.py
calls this). Same rules as one command: off happens at once, everything else waits for one spoken "yes" to a question
that says what will happen and where, Start still goes to fred-core as "start" then "confirm", and a Stop on a FrED
ends anything still to be done there.
"""
from __future__ import annotations

from fleet.core import api
from fleet.hub import voice_words as W
from fleet.voice import contract as VC
from fleet.voice import many as M

ASK_S = 30.0                            # same as a single question (voice_handsfree.ASK_S)
CONFIRM_GAP_S = api.CONFIRM_MIN_S + 0.2


def _who(pis) -> str:
    return "all four FrEDs" if len(pis) == len(VC.MACHINES) else W.join(pis)


def _amount(key, value) -> str:
    s = VC.SETTINGS[key]
    return f"{W.fmt(value, s.decimals) if value else '0'} {s.say_unit}"


class Several:
    def __init__(self, handsfree):
        self.h, self.v = handsfree, handsfree.v

    def _cores(self):
        return self.v.hub.core.view()["pis"]

    def ask(self, me, many, text) -> dict:
        v = self.v
        t = v._new(me, "voice", text)
        intent = VC.Intent(action="on" if many.on else "off" if many.off else "set", text=text)
        with v.lock:
            t["_intent"], t["intent"], t["machines"] = intent, intent.to_dict(), list(many.machines)
        title = f"{' + '.join(many.on + many.off) or 'levels'} · {_who(many.machines) if many.machines else 'which FrEDs'}"
        if many.refuse:
            return v._end(me, t, summary=title, state="refused", reply=many.refuse)
        changes = many.on or many.levels or many.nudges
        if set(many.off) == set(api.PARTS) and not changes:
            return self._stop(me, t, many.machines)          # "turn off everything" is Stop
        offs = self._off(me, many) if many.off else ""
        if not changes:
            return v._end(me, t, summary=title, state="done", reply=offs)
        if many.on and self._caller(me):
            return v._end(me, t, summary=title, state="refused",
                          reply="Someone is on a Doctor call: use the buttons on this screen.")
        plan, skipped = self._plan(many)
        left = " ".join(f"Not {W.join(pis)}: {why}." for why, pis in skipped.items())
        if not plan:
            return v._end(me, t, summary=title, state="refused", reply=" ".join(x for x in (offs, left) if x))
        pis = list(plan)
        stops = {pi: self.h.stops.get(pi, 0) for pi in pis}
        ask = " ".join(x for x in (offs, self._question(many, plan), left) if x)
        card = v._set(t, machines=pis, summary=title, state="needs_confirm", needs="confirm", reply=ask,
                      detail="Asked by voice at the host-pi screen.", _ask=True, _expires=v.hub.clock() + ASK_S,
                      _exec=lambda: self._do(me, many, plan, stops))
        return {"ok": True, "turn": card}

    def _stop(self, me, t, pis):
        res = {pi: self.v.hub.act(me, pi, "stop") for pi in pis}
        bad = [pi for pi in pis if not res[pi].get("ok")]
        reply = [f"Stopped {_who([p for p in pis if p not in bad])}."] if len(bad) < len(pis) else []
        if bad:
            reply.append(f"No stop reply from {W.join(bad)}. Use the 12 volt switch.")
        return self.v._end(me, t, summary=f"STOP · {_who(pis)}", state="failed" if bad else "done",
                           reply=" ".join(reply))

    def _caller(self, me) -> bool:
        doctor = getattr(self.v.hub, "doctor", None)
        session = doctor.view(me).get("session") if doctor is not None else None
        return bool(session and session.get("callers"))

    def _plan(self, many):
        """({pi: parts to switch on}, {why: [pis left out]}) from what each fred-core says right now."""
        cores, plan, skipped = self._cores(), {}, {}
        for pi in many.machines:
            c = cores[pi]
            tel = c["telemetry"] or {}
            running = tel.get("state") == "running"
            parts = [p for p in many.on if not (running and (tel.get("parts") or {}).get(p))]
            why = None
            if c["stale"] or not tel:
                why = "no contact"
            elif many.on and tel.get("state") == "tripped":
                why = "tripped"
            elif parts and not running and "heater" not in parts:
                why = "not started, say start first"
            elif many.on and not parts and not (many.levels or many.nudges):
                why = "already on"
            if why:
                skipped.setdefault(why, []).append(pi)
            else:
                plan[pi] = parts
        return plan, skipped

    def _question(self, many, plan) -> str:
        """"Say confirm ..." first: where, then what is switched on and at which level."""
        pis, cores, wanted = list(plan), self._cores(), dict(many.levels)

        def level(key):
            if key in wanted:
                return wanted[key]
            found = {float(cores[pi]["desired"][key]) for pi in pis}
            return found.pop() if len(found) == 1 else None

        on = [p for p in many.on if any(p in parts for parts in plan.values())]
        words, still = [], []
        for part in on:
            key = M.KEY_OF[part]
            at = level(key)
            words.append(f"{part} {_amount(key, at)}" if at is not None else part)
            if at == 0 and part in ("spool", "extruder"):
                still.append(part)
        words += [f"{VC.SETTINGS[k].short.lower()} to {_amount(k, x)}" for k, x in many.levels
                  if M.PART_OF.get(k) not in on]
        words += [f"{VC.SETTINGS[k].short.lower()} {'up' if x > 0 else 'down'} {_amount(k, abs(x))}"
                  for k, x in many.nudges]
        verb = "start" if "heater" in on else "switch on" if on else "change" if many.nudges else "set"
        ask = f"Say {VC.SAY_CONFIRM} to {verb} {_who(pis)}"
        text = f"{ask}: {W.join(words)}." if words else f"{ask}."
        if still:
            text += f" The {W.join(still)} won't move at 0."
        return text

    def _levels(self, many, pi) -> dict:
        """The levels to send one FrED: those said, and each nudge from its level now, kept inside the limits."""
        out, desired = dict(many.levels), self._cores()[pi]["desired"]
        for key, change in many.nudges:
            s = VC.SETTINGS[key]
            out[key] = round(min(s.hi, max(s.lo, float(desired[key]) + change)), 6)
        return out

    def _off(self, me, many) -> str:
        """Each part's Off on each FrED, now. fred-core's own reply decides what is said."""
        cores, bad = self._cores(), []
        for pi in sorted(many.machines, key=lambda x: bool(cores[x]["stale"])):
            for part in many.off:
                if not self.v.hub.core.request(me, pi, f"{part}_off").get("ok"):
                    bad.append(pi)
        bad = list(dict.fromkeys(bad))
        good = [p for p in many.machines if p not in bad]
        out = [f"{W.cap(W.join(many.off))} off, {_who(good)}."] if good else []
        if bad:
            out.append(f"Not switched off on {W.join(bad)}. Say stop.")
        return " ".join(out)

    def _do(self, me, many, plan, stops) -> dict:
        """After the yes: levels, then Start on every FrED that needs it, then the other parts."""
        v, core, h = self.v, self.v.hub.core, self.h
        if not h.on():
            return {"state": "failed", "reply": "Talk is off."}
        if many.on and self._caller(me):
            return {"state": "failed", "reply": "Someone is on a Doctor call: nothing was switched on."}
        bad = {}

        def run(pi, call):
            if pi in bad:
                return
            if h.stops.get(pi, 0) != stops[pi]:
                bad[pi] = "stopped"
                return
            r = call()
            if not r.get("ok"):
                bad[pi] = r.get("error") or "no answer"

        for pi in plan:
            if many.levels or many.nudges:
                run(pi, lambda: core.set_setpoints(me, pi, self._levels(many, pi)))
        cores = self._cores()
        starting = [pi for pi, parts in plan.items()
                    if "heater" in parts and (cores[pi]["telemetry"] or {}).get("state") != "running"]
        for pi in starting:
            run(pi, lambda: core.request(me, pi, "start"))
        if starting:
            v.sleep(CONFIRM_GAP_S)
        for pi in starting:
            run(pi, lambda: core.request(me, pi, "confirm"))       # fred-core refuses it if a Stop came in between
        for pi, parts in plan.items():
            for part in parts:
                if not (part == "heater" and pi in starting):
                    run(pi, lambda: core.request(me, pi, f"{part}_on"))
        good = [pi for pi in plan if pi not in bad]
        done = f"{W.cap(W.join(many.on))} on" if many.on else "Set"
        reply = [f"{done}, {_who(good)}."] if good else []
        reply += [f"Failed on {pi}: {W.lc(why).rstrip('.')}." for pi, why in bad.items()]
        return {"state": "failed" if bad else "done", "reply": " ".join(reply),
                "results": {pi: {"ok": pi not in bad, "state": None, "error": bad.get(pi)} for pi in plan},
                "detail": f"fred-core replies, {W.hms(v.hub.clock())}."}

"""Talk, the rest of host-pi's screen (fleet/voice/screen.py reads it; fleet/hub/voice_handsfree.py calls this).

Showing a page changes nothing on a machine. Everything else does what the screen's own button does, with at least
the same care: clearing a trip and Tier 2 on several FrEDs wait for a spoken "yes", and new safety limits wait for
"save it" (a stray "yes" must not move a safety limit).
"""
from __future__ import annotations

from fleet.core import api
from fleet.hub import voice_words as W
from fleet.voice import contract as VC
from fleet.voice import screen as S

ASK_S = 30.0                            # same as a Start question (voice_handsfree.ASK_S)
CALLER = "Someone is on a Doctor call: use the buttons on this screen."


def _who(pis) -> str:
    return "all four FrEDs" if len(pis) == len(VC.MACHINES) else W.join(pis)


class ScreenWords:
    def __init__(self, handsfree):
        self.h, self.v = handsfree, handsfree.v

    def line(self, me, page, text, target=None) -> dict:
        h = self.h
        if page.kind == "view":
            if page.view in ("close", "back"):
                h._drop(me)                       # closing a question is the same as "no"
            pi = next((p for p in page.machines if p in VC.MACHINES), target)
            return {"ok": True, "screen": {"view": page.view, "pi": pi}}
        if page.kind == "talk_off":
            h.switch(me, False)
            return {"ok": True, "handsfree": False}
        h._drop(me)
        return getattr(self, "_" + page.kind)(me, page, text, target)

    # ------------------------------------------------------------ helpers
    def _tel(self, pi) -> dict:
        c = self.v.hub.core.view()["pis"][pi]
        return {} if c["stale"] else (c["telemetry"] or {})

    def _named(self, page, default=VC.MACHINES) -> list:
        if VC.ALL in page.machines:
            return list(VC.MACHINES)
        return [p for p in VC.MACHINES if p in page.machines] or list(default)

    def _turn(self, me, text, pis):
        t = self.v._new(me, "voice", text)
        with self.v.lock:
            t["machines"] = list(pis)
            t["_intent"] = VC.Intent(action="status", text=text)
        return t

    def _say(self, me, text, pis, title, reply, state="answered"):
        return self.v._end(me, self._turn(me, text, pis), summary=title, state=state, reply=reply)

    def _ask(self, me, text, pis, title, question, run, **extra):
        """A card that waits; run() does it after the confirm, unless a Stop came for one of them in between."""
        h, t = self.h, self._turn(me, text, pis)
        stops = {pi: h.stops.get(pi, 0) for pi in pis}

        def go():
            if not h.on():
                return {"state": "failed", "reply": "Talk is off."}
            if any(h.stops.get(pi, 0) != n for pi, n in stops.items()):
                return {"state": "failed", "reply": "Stopped since you asked: nothing was changed."}
            return run()

        card = self.v._set(t, summary=title, state="needs_confirm", needs="confirm", reply=question,
                           detail="Asked by voice at the host-pi screen.", _ask=True,
                           _expires=self.v.hub.clock() + ASK_S, _exec=go, **extra)
        return {"ok": True, "turn": card}

    def _each(self, pis, call, done, failed) -> dict:
        """call(pi) -> a hub or fred-core reply, on every one; the card says which worked."""
        res = {pi: call(pi) for pi in pis}
        bad = {pi: r.get("error") or "no answer" for pi, r in res.items() if not r.get("ok")}
        good = [pi for pi in pis if pi not in bad]
        reply = [done.format(_who(good))] if good else []
        reply += [f"{failed} on {pi}: {W.lc(why).rstrip('.')}." for pi, why in bad.items()]
        return {"state": "failed" if bad else "done", "reply": " ".join(reply),
                "results": {pi: {"ok": pi not in bad, "state": None, "error": bad.get(pi)} for pi in pis},
                "detail": f"Replies, {W.hms(self.v.hub.clock())}."}

    def _run(self, me, text, pis, title, doing, work):
        t = self._turn(me, text, pis)
        return self.v._job(me, t, title, doing, work)

    # ------------------------------------------------------------ one kind each
    def _clear_trip(self, me, page, text, target):
        pis = [p for p in self._named(page) if self._tel(p).get("state") == "tripped"]
        if not pis:
            return self._say(me, text, self._named(page), "Clear trip", "Nothing there is tripped.")
        core = self.v.hub.core
        return self._ask(me, text, pis, f"Clear trip · {_who(pis)}", f"Say {VC.SAY_CONFIRM} to clear the trip on {_who(pis)}.",
                         lambda: self._each(pis, lambda p: core.request(me, p, "clear_trip"), "Trip cleared on {}.",
                                            "Not cleared"))

    def _ack(self, me, page, text, target):
        pis = [p for p in self._named(page)
               if self._tel(p).get("spool_warning") and not self._tel(p).get("spool_seen")]
        if not pis:
            return self._say(me, text, self._named(page), "Warning", "No warning to dismiss.")
        core = self.v.hub.core
        return self._run(me, text, pis, f"Dismiss warning · {_who(pis)}", "Dismissing.",
                         lambda: self._each(pis, lambda p: core.request(me, p, "ack_alert"),
                                            "Warning dismissed on {}.", "Not dismissed"))

    def _cancel_start(self, me, page, text, target):
        pis = [p for p in self._named(page) if self._tel(p).get("state") == "armed"]
        if not pis:
            return self._say(me, text, self._named(page), "Cancel start", "No start is waiting.")
        core = self.v.hub.core
        return self._run(me, text, pis, f"Cancel start · {_who(pis)}", "Cancelling.",
                         lambda: self._each(pis, lambda p: core.request(me, p, "cancel"), "Start cancelled on {}.",
                                            "Not cancelled"))

    def armed(self) -> tuple:
        """FrEDs whose first Start press is waiting, so a bare "cancel" can mean them."""
        return tuple(p for p in VC.MACHINES if self._tel(p).get("state") == "armed")

    def _photo(self, me, page, text, target):
        pis, hub = self._named(page), self.v.hub
        return self._run(me, text, pis, f"Photo · {_who(pis)}", "Taking photos.",
                         lambda: self._each(pis, lambda p: hub.act(me, p, "snapshot"), "Photo taken on {}.",
                                            "No photo"))

    def _status(self, me, page, text, target):
        pis, hub = self._named(page), self.v.hub
        view = hub.view(me)
        said = [W.status_one(p, "all", view["pis"].get(p) or {}, view["core"]["pis"].get(p) or {}, hub.clock())[0]
                for p in pis]
        return self._say(me, text, pis, f"Status · {_who(pis)}", " ".join(said))

    def _tier2(self, me, page, text, target):
        pis, core, word = self._named(page), self.v.hub.core, "on" if page.on else "off"
        return self._ask(me, text, pis, f"Tier 2 {word} · {_who(pis)}", f"Say {VC.SAY_CONFIRM} to turn Tier 2 {word} on {_who(pis)}.",
                         lambda: self._each(pis, lambda p: core.set_tier2_enabled(me, p, page.on),
                                            f"Tier 2 {word} on {{}}.", "Tier 2 not changed"))

    def _limit(self, me, page, text, target):
        key = page.key
        name, unit = S.LIMIT_NAMES[key]
        title = f"{W.cap(name)} limit"
        pis = self._named(page, default=[target] if target in VC.MACHINES else [])
        if page.refuse:
            return self._say(me, text, pis, title, page.refuse, "refused")
        if not pis:
            return self._say(me, text, pis, title, "Name a FrED, or say all.", "refused")
        now = {p: (self._tel(p).get("safety") or {}).get(key) for p in pis}
        silent = [p for p in pis if now[p] is None]
        heard = [p for p in pis if now[p] is not None]
        if not heard:
            return self._say(me, text, pis, title, f"No limits from fred-core on {_who(silent)}.", "failed")
        was = ", ".join(f"{p} {now[p]:g}" for p in heard)
        if page.value is None and page.delta is None:
            return self._say(me, text, heard, title, f"The {name} in {unit}: {was}.")
        lo, hi, _default = api.SAFETY[key]
        new = {p: min(hi, max(lo, page.value if page.value is not None else now[p] + page.delta)) for p in heard}
        change = [p for p in heard if new[p] != now[p]]
        if not change:
            return self._say(me, text, heard, title, f"Already there: the {name} in {unit}: {was}.")
        if self.h.several._caller(me):
            return self._say(me, text, change, title, CALLER, "refused")
        values = {new[p] for p in change}
        if len(values) == 1:
            old = {now[p] for p in change}
            what = f"{values.pop():g} {unit} on {_who(change)}" + (f", now {old.pop():g}" if len(old) == 1 else "")
        else:
            what = W.join([f"{new[p]:g} {unit} on {p}" for p in change])
        ask = f"Say save it to set the {name} to {what}."
        if silent:
            ask += f" Not {W.join(silent)}: no contact."
        core = self.v.hub.core
        return self._ask(me, text, change, f"{title} · {_who(change)}", ask,
                         lambda: self._each(change, lambda p: core.request(me, p, "set_limits", {key: new[p]}),
                                            f"Limit saved on {{}}.", "Limit not saved"),
                         _phrase="save")

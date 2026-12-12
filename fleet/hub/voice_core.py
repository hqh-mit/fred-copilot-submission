"""Voice commands that change one thing kept inside a FrED's fred-core, and always ask before they do: clear a safety
trip, and which way the extruder turns. Split from voice.py; `v` is the VoiceBridge."""
from __future__ import annotations

from fleet.hub import voice_words as W
from fleet.voice import contract as VC


def _ask(v, me, t, title, question, detail, run):
    """A card that waits for "confirm" (Voice control on) or a press of Send, whatever the switch says."""
    control = v._switch_on(me, "control")
    with v.lock:
        t.update(summary=title, _exec=run)
    return {"ok": True, "turn": v._set(t, state="needs_confirm", needs="confirm", _ctl_off=not control,
                                       _expires=v.hub.clock() + VC.CONFIRM_WAIT_S, reply=W.ask_words(question, control),
                                       detail=detail)}


def _send(v, me, pi, action, done, failed):
    """fred-core's own reply decides done or failed."""
    r = v.hub.core.request(me, pi, action)
    ok, err = bool(r.get("ok")), r.get("error") or "No answer."
    return {"state": "done" if ok else "failed", "detail": "fred-core reply.",
            "results": {pi: {"ok": ok, "state": r.get("state"), "error": None if ok else err}},
            "reply": done if ok else f"{failed}: {W.lc(err)}"}


def clear_trip(v, me, t, title, pi):
    tel = v.hub.core.view()["pis"][pi]["telemetry"]
    if tel and tel.get("state") != "tripped":
        return v._end(me, t, summary=title, state="answered", reply=f"{pi} is not tripped.", detail="fred-core telemetry.")
    return _ask(v, me, t, title, f"Clear trip on {pi}", "Unlatching a safety trip always requires confirmation.",
                lambda: _send(v, me, pi, "clear_trip", f"Trip cleared on {pi}.", f"Clear trip on {pi} failed"))


def direction(v, me, t, intent, title, pi):
    """intent.value: 1 flipped, 0 normal, None the other way. what "first": the same line also asked it to run."""
    def end(state, reply, detail="fred-core telemetry."):
        return v._end(me, t, summary=title, state=state, reply=reply, detail=detail)

    if intent.what == "first":
        return end("refused", f"Nothing done. Change the direction on its own first: say flip the extruder on {pi}.",
                   "A direction change and a speed or On are never taken from one sentence.")
    c = v.hub.core.view()["pis"][pi]
    tel = c["telemetry"] or {}
    now = tel.get("extruder_flipped")
    if now is None or c["stale"]:
        return end("failed", f"No contact with fred-core on {pi}.")
    to = not now if intent.value is None else bool(intent.value)
    word = "flipped" if to else "normal"
    if to == now:
        return end("answered", f"The extruder direction on {pi} is already {word}.")
    if (tel.get("parts") or {}).get("extruder"):
        return end("refused", f"Switch the extruder off on {pi} first.")
    v.drop_waiting(me, [pi], "Replaced by a newer command: nothing was sent.", lambda i: i.action == "direction")
    return _ask(v, me, t, title, f"Change the extruder direction on {pi} to {word}",
                "Saved on that FrED. Nothing moves; it applies the next time the extruder runs.",
                lambda: _send(v, me, pi, f"extruder_dir_{word}",
                              f"The extruder direction on {pi} is now {word}.", f"Direction on {pi} not changed"))

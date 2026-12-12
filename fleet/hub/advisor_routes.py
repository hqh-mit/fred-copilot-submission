"""The advisor tab's POST routes and setup: asking the model, deciding on its proposals, and switching models.
The handler `h` is hub.py's Handler; X-Fred is already checked."""
from __future__ import annotations


def start(hub, url: str | None) -> None:
    """Make the advisor and the model switch for the real hub (fleet.hub.hub.main)."""
    import os
    from fleet.hub.ask_keeper import PORT
    from fleet.hub.model_switch import ModelSwitch
    from fleet.hub.spool_card import SpoolCard
    from fleet.hub.tier3 import DEFAULT_URL, ChatModel, Tier3
    keeper = os.environ.get("FRED_ASK_URL", f"http://127.0.0.1:{PORT}")     # empty: ask the model directly
    hub.tier3 = Tier3(hub, ChatModel(url or DEFAULT_URL, keeper=keeper))
    hub.tier3.resume()
    hub.tier3.start_health()
    hub.models = ModelSwitch(hub)
    hub.models.start_watching()
    hub.spool_card = SpoolCard(hub)
    hub.spool_card.start_watch()
    from fleet.hub.fault_why import Why
    hub.why = Why(hub)


def post(h, hub, me, u, body):
    if u.path.startswith("/api/notes/"):         # help-layer notes (ui_notes.py)
        from fleet.hub import ui_notes
        return ui_notes.post(h, hub, me, u, body)
    if u.path == "/api/tier3/run" and hub.tier3:
        return h.json(hub.tier3.start(me, str(body.get("note") or ""), think=body.get("think") is True))
    if u.path == "/api/tier3/decide" and hub.tier3:
        return h.json(hub.tier3.decide(me, str(body.get("run", "")), str(body.get("item", "")),
                                       bool(body.get("approve"))))
    if u.path == "/api/tier3/card" and getattr(hub, "spool_card", None):
        card, what, pi = hub.spool_card, body.get("do"), str(body.get("pi", ""))
        if what == "capture":
            return h.json(card.capture(me, pi, str(body.get("step", ""))))
        if what == "ask":
            return h.json(card.ask(me, pi))
        if str(what).startswith("trial_"):
            return h.json(card.trials.act(me, what[len("trial_"):], pi))
        return h.json(card.view(me))
    if u.path == "/api/tier3/why" and getattr(hub, "why", None):
        why, what = hub.why, body.get("do")
        if what == "note":
            return h.json(why.add_note(me, str(body.get("where", "")), body.get("text"), body.get("ago", 0)))
        if what == "remove":
            return h.json(why.remove_note(me, body.get("n")))
        if what == "ask":
            return h.json(why.ask(me, str(body.get("pi", "")), body.get("fault")))
        if what == "mark":
            return h.json(why.mark(me, str(body.get("run", "")), str(body.get("pick", "")), body.get("real") or ""))
        return h.json(why.view(me))
    if u.path == "/api/model/switch" and hub.models:
        return h.json(hub.models.start(me, str(body.get("mode", ""))))
    return h.json({"ok": False, "error": "Unknown endpoint."}, 404)

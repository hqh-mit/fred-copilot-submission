"""What the model can do, as a plain list for the Advisor tab (Hung, 9 Dec 2026: "a list of tools for what the model
can do"). Built from the real definitions, so the list can't drift from what the hub allows:
  look up  = chat_tools.TOOLS (+ the spool card's tools when that module is installed): read only, no approval
  propose  = tier3.PROPOSABLE actions, tier3.SETTINGS and Tier 2 rules: each one waits for a person's approval
  cannot   = what no tool does
"""
from __future__ import annotations

from fleet import common as C
from fleet.hub import chat_tools as CT

# One plain sentence each. Which role may use a tool comes from fleet/common.py, not from here.
LOOK = {
    "fleet": "Every machine now, with the most recent runs and events.",
    "history": "One machine's temperature history for the last hour or so.",
    "list_logs": "One machine's run log files, newest first.",
    "read_log": "The last rows of one run log.",
}
BEHIND = {"list_logs": "list_logs", "read_log": "get_log"}      # tool -> the agent action that decides who may use it
SPOOL = {
    "try_rule": "Try a spool-current threshold on the recordings and say how many it would catch.",
    "show_rows": "Show the last readings of one spool-current recording.",
}
CANNOT = ("Start or stop a FrED, heat anything, or move a motor by itself: a person confirms, and Stop is always one press.",
          "Run a shell command, log in to a Pi, or change a file.",
          "Change anything without an approval press on this tab.")


def _who(tool: str) -> str:
    action = C.ACTIONS.get(BEHIND.get(tool, ""))
    return "operators and admins" if action is not None and action.roles == C.OPS else "everyone"


_made: dict = {}


def listing(proposable, settings) -> dict:
    """Built once: the lists don't change while the hub runs."""
    if not _made:
        _made.update(_build(proposable, settings))
    return _made


def _build(proposable, settings) -> dict:
    look = [{"name": n, "what": LOOK.get(n, ""), "who": _who(n)} for n in CT.TOOLS]
    try:
        from fleet.hub import spool_tools        # only where the spool card is installed
        spool = [{"name": n, "what": w, "who": "operators and admins"} for n, w in SPOOL.items() if hasattr(spool_tools, n)]
    except ImportError:
        spool = []
    return {
        "look": look,
        "spool": spool,
        "propose": [{"name": n, "what": C.ACTIONS[n].label} for n in proposable if n in C.ACTIONS],
        "settings": [{"name": n, "what": s.label, "range": f"{s.lo:g}–{s.hi:g} {s.unit}"} for n, s in settings.items()],
        "rules": "Tier 2 rules: replay-checked on healthy runs first, then your approval.",
        "cannot": list(CANNOT),
    }

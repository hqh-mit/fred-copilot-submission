"""What the model on the Pis may be asked.

Hung, 7 Dec 2026: "4b is for information retrieval, 27b for real answers of unknown". Hung, 9 Dec 2026: "give the
ability for 4b to do everything that 27b can do, no restrictions to only advisor role". So LOOKUP_ONLY is False:
whichever model answers (27B, 4B x1 or 4B x4) gets the same Advisor, voice bar, tasks and proposals. Set it back to
True to restore the 7 Dec rule: then only the 27B may diagnose or propose, and a smaller model looks things up only.

What stays the same with any model: when the hub can't tell which model is loaded, nothing is asked; a proposal
still needs an operator to approve it; the start rule and Stop are not touched. The 4B is a weaker model, so its
diagnoses are less reliable than the 27B's (the Advisor page names the model that wrote each answer).

With LOOKUP_ONLY on, the hub's guarantee is that a small model's proposals are never shown as proposals and can't be
approved. Which questions are judgement calls is read from their wording, which is a filter, not a guarantee.
"""
from __future__ import annotations

import re

from fleet import llm_modes as M

LOOKUP_ONLY = False             # True: only FULL may diagnose and propose (the rule of 7 Dec). False: any model may.
FULL = "27b"                    # the mode that may diagnose and propose when LOOKUP_ONLY is on
FULL_LABEL = M.MODES[FULL].label
NEEDS = "Needs 27B"
WHY = "The 4B only looks things up (decision of 7 Dec)."

JUDGEMENT = re.compile(
    r"\b(diagnos\w*|why|cause[sd]?|causing|fault\w*|wrong|problems?|issues?|broken|fail\w*|fix\w*|propos\w*|"
    r"recommend\w*|suggest\w*|should|troubleshoot\w*|debug\w*|drift\w*|tune|tuning|adjust\w*|improve\w*|"
    r"explain\w*|what (?:do|can) (?:i|we) do)\b", re.I)

SYSTEM = """You look things up for the operators of FrED Copilot: four FrED desktop fiber extruders and a hub.
Answer the question using only the fleet data given: readings, states, past events, run summaries, active rules.
Do not diagnose faults, guess causes or suggest any action, setting or rule. If the question needs that, or the
data does not hold the answer and it would take judgement, set "needs_27b" to true.
Reply with one JSON object and nothing else:
{"answer": "<what the data says, plain words, short>", "needs_27b": true | false}"""

PROPOSAL_KEYS = ("actions", "settings", "rules")


def full(mode: str | None) -> bool:
    """True if the model in this mode may be asked anything: diagnose, propose, take tasks."""
    return mode is not None and (not LOOKUP_ONLY or mode == FULL)


def mode_now(models) -> str | None:
    """The mode of the model that answers right now, or None if it can't be told. A hub without the model switch
    only ever ran the 27B."""
    if models is None:
        return FULL
    models.refresh()
    return models.answering()


def refusal(note: str) -> str | None:
    """Why a small model may not take this question from the Advisor. None if it may."""
    if not LOOKUP_ONLY:
        return None
    if not note.strip():
        return f"{NEEDS} for a fleet check. Type something to look up, or press 27B first."
    if JUDGEMENT.search(note):
        return f"{NEEDS}: that asks for a judgement. Press 27B, then ask again."
    return None


def check_reply(obj: dict | None, text: str) -> tuple[dict, list]:
    """A small model's reply -> (summary, refused). Never any proposals."""
    if obj is None:                       # small models sometimes answer in plain prose
        obj = {"answer": text}
    needs = obj.get("needs_27b") is True
    answer = "" if needs else str(obj.get("answer") or "").strip()[:2000]
    refused = [{"what": f"{len(obj[k]) if isinstance(obj[k], list) else 1} proposed {k}",
                "reason": "only the 27B may propose"} for k in PROPOSAL_KEYS if obj.get(k)]
    return {"answer": answer, "needs_27b": needs or not answer}, refused


def withdraw(run: dict) -> bool:
    """A stored run in which a small model diagnosed (made before this rule): its proposals can no longer be
    approved. The record itself is kept. True if the run changed."""
    if not LOOKUP_ONLY or run.get("lookup") or run.get("withdrawn") or run.get("model") in (None, FULL_LABEL):
        return False
    run["withdrawn"] = True
    for it in run.get("items") or []:
        if it.get("status") == "pending":
            it.update(status="rejected", result=f"Withdrawn: the {run['model']} may only look things up.")
    return True


def public_summary(run: dict) -> dict | None:
    """What the page gets of a small model's run: its lookup answer, never a stored diagnosis."""
    return None if run.get("withdrawn") else run.get("summary")


def chat_refusal(models, text: str) -> str | None:
    """The voice bar's answer instead of asking the model, when a judgement question meets a small model."""
    if not LOOKUP_ONLY or models is None or models.answering() == FULL or not JUDGEMENT.search(text):
        return None
    return f"{NEEDS} for that. Switch on the Advisor tab."


def chat_rule(models) -> str:
    """An extra line for the voice bar's system prompt while a small model is loaded."""
    if not LOOKUP_ONLY or models is None or models.answering() == FULL:
        return ""
    return " Only report what the data says: no diagnosis, causes or advice."

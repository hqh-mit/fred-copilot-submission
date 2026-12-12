"""Why did it happen? The 27B reads a short list of what was done in the lab lately and suggests up to 3 possible
causes of a fault (8 Dec). It only suggests: it switches nothing, and a person says afterwards what it really was.

1. Anyone on the team adds one-line floor notes ("cut paper for boxes next to hung-pi"), with where and roughly when.
   Besides those, host-pi reads what the hub itself recorded for that FrED (settings and mode changes).
2. When someone asks, host-pi picks a few of the newest items near that FrED and writes a small numbered card.
   The model never reads logs. A card of this size is why an answer takes minutes, which is fine: the FrED has
   already stopped.
3. The model answers with causes that each point at one numbered item. host-pi throws away any cause that points
   at an item that is not on the card, so it cannot make up evidence.
4. A person marks "it was #2", or "none of these". That is saved as evidence of how often the suggestions help.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path

from fleet import common as C
from fleet.hub import lookup as L

log = logging.getLogger("fred-hub.why")

# Fixed words, so the model server reads them once and keeps them (its saved opening). Any edit here costs one
# slow first question again.
SYSTEM = """You help a student team find why a FrED fiber extruder faulted. You cannot see the machine. You get \
the fault and two short numbered lists: notes people wrote about what was done in the lab lately (N1, N2, ...) and \
settings the system recorded (S1, S2, ...). Newest first.
Suggest at most 3 possible causes, most likely first. Each must be based on ONE listed item. These are guesses \
for people to check, not a diagnosis.
Reply with one JSON object and nothing else:
{"causes":[{"why":"<at most 15 words>","item":"N2","check":"<one thing to look at, at most 12 words>"}]}
If nothing listed could explain the fault, reply {"causes":[]}. Never invent an item."""

MAX_TOKENS = 200             # three causes are about 120 tokens
WINDOW_S = 3 * 86400.0       # notes and records older than this are left out
MAX_NOTES = 8                # the cluster reads about 2 tokens a second: a long card means a long wait
MAX_SYSTEM = 4
NOTE_CHARS = 140
FAULT_CHARS = 160
WHERES = ("room", *C.FRED_MACHINES)           # where a note is about
AGO_HOURS = (0, 1, 3, 12, 24, 48)             # "when" choices on the page: hours before now
KEEP_RUNS = 20


def clean(text, limit: int) -> str:
    """One line, no control characters, at most `limit` characters."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


# ------------------------------------------------------------------ notes + records -> card
def pick(notes: list[dict], records: list[dict], pi: str, now: float) -> tuple[list[dict], list[dict]]:
    """The newest notes for this FrED or the whole room, and the newest system records for it, inside the window.
    notes: {ts, where, text, by, ...}; records: {ts, text, ...}. Newest first."""
    near = [n for n in notes if n.get("where") in (pi, "room") and now - WINDOW_S <= n["ts"] <= now + 60]
    recs = [r for r in records if now - WINDOW_S <= r["ts"] <= now + 60]
    near.sort(key=lambda n: -n["ts"])
    recs.sort(key=lambda r: -r["ts"])
    return near[:MAX_NOTES], recs[:MAX_SYSTEM]


def when_words(ts: float, now: float) -> str:
    hours = max(0.0, now - ts) / 3600
    if hours < 1:
        return "under 1 h ago"
    return f"{hours:.0f} h ago" if hours < 48 else f"{hours / 24:.0f} days ago"


def card_text(pi: str, fault: str, notes: list[dict], records: list[dict], now: float) -> tuple[str, dict]:
    """(the text the model reads, {"N1": note, "S1": record, ...})."""
    ids, lines = {}, [f"Fault on {pi}: {clean(fault, FAULT_CHARS)}", "Notes (newest first):"]
    for i, n in enumerate(notes, 1):
        ids[f"N{i}"] = n
        lines.append(f"N{i} [{n['where']}, {when_words(n['ts'], now)}] {clean(n['text'], NOTE_CHARS)}")
    if not notes:
        lines.append("(none)")
    lines.append("Recorded by the system (newest first):")
    for i, r in enumerate(records, 1):
        ids[f"S{i}"] = r
        lines.append(f"S{i} [{when_words(r['ts'], now)}] {clean(r['text'], NOTE_CHARS)}")
    if not records:
        lines.append("(none)")
    return "\n".join(lines), ids


def messages(text: str) -> list[dict]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]


# ------------------------------------------------------------------ answer -> checked suggestions
def check(obj, ids: dict) -> tuple[list[dict], list[dict]]:
    """The model's JSON -> (causes, rejected). At most 3 causes; each points at an item on the card or says none."""
    if not isinstance(obj, dict) or not isinstance(obj.get("causes"), list):
        return [], [{"what": "answer", "reason": "no list of causes"}]
    causes, rejected = [], []
    for raw in obj["causes"]:
        if not isinstance(raw, dict):
            rejected.append({"what": str(raw)[:60], "reason": "not a cause"})
            continue
        item, why = str(raw.get("item") or "").strip().upper(), clean(raw.get("why"), 120)
        if not why:
            rejected.append({"what": str(raw)[:60], "reason": "no reason given"})
        elif item != "NONE" and item not in ids:
            rejected.append({"what": why, "reason": f"item {item or '?'} is not on the card"})
        elif len(causes) < 3:
            src = ids.get(item)
            causes.append({"why": why, "item": item.lower() if item == "NONE" else item,
                           "source": src and clean(src["text"], NOTE_CHARS), "check": clean(raw.get("check"), 100)})
    return causes, rejected


# ------------------------------------------------------------------ the page's service
class Why:
    system = SYSTEM

    def __init__(self, hub, folder: str | Path | None = None, simulated: bool = False):
        self.hub, self.simulated = hub, simulated
        if folder is None and hub.core.runs_dir is not None:
            folder = hub.core.runs_dir.parent / "why"
        self.folder = Path(folder) if folder else None
        self.lock = threading.Lock()
        self.runs: list[dict] = []
        with hub.db_lock:
            hub.db.execute("""CREATE TABLE IF NOT EXISTS floor_notes(
                n INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, written REAL, user TEXT, role TEXT, place TEXT,
                text TEXT, removed INTEGER DEFAULT 0)""")
            hub.db.commit()

    def _may(self, me: dict) -> bool:
        return me["role"] in (*C.OPS, "kiosk")

    def _evidence(self, kind: str, data: dict) -> None:
        if self.folder is None:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.folder / "evidence.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": round(self.hub.clock(), 1), "kind": kind, "simulated": self.simulated,
                                 **data}) + "\n")

    # --- floor notes
    def add_note(self, me: dict, place: str, text: str, ago_h) -> dict:
        if not self._may(me):
            return {"ok": False, "error": f"Your role ({me['role']}) may not add notes."}
        text = clean(text, NOTE_CHARS)
        if place not in WHERES or not text or ago_h not in AGO_HOURS:
            return {"ok": False, "error": "Choose where and when, and write a short note."}
        now = self.hub.clock()
        with self.hub.db_lock:
            self.hub.db.execute("INSERT INTO floor_notes(ts, written, user, role, place, text) VALUES (?,?,?,?,?,?)",
                                (now - ago_h * 3600.0, now, me["user"], me["role"], place, text))
            self.hub.db.commit()
        self.hub._audit(me, place if place in C.FRED_MACHINES else C.HUB, "floor_note", True, text)
        return {"ok": True}

    def remove_note(self, me: dict, n) -> dict:
        if me["role"] not in C.OPS:
            return {"ok": False, "error": f"Your role ({me['role']}) may not remove notes."}
        with self.hub.db_lock:
            cur = self.hub.db.execute("UPDATE floor_notes SET removed=1 WHERE n=? AND removed=0", (n,))
            self.hub.db.commit()
        self.hub._audit(me, C.HUB, "floor_note_remove", bool(cur.rowcount), str(n))
        return {"ok": True} if cur.rowcount else {"ok": False, "error": "No such note."}

    def notes(self, now: float | None = None) -> list[dict]:
        now = self.hub.clock() if now is None else now
        with self.hub.db_lock:
            rows = self.hub.db.execute(
                "SELECT n, ts, user, place, text FROM floor_notes WHERE removed=0 AND ts>=? ORDER BY ts DESC LIMIT 200",
                (now - WINDOW_S,)).fetchall()
        return [{"n": n, "ts": ts, "by": user, "where": place, "text": text} for n, ts, user, place, text in rows]

    def records(self, pi: str, now: float) -> list[dict]:
        """What the hub recorded about this FrED's settings and mode (its audit table), as short lines."""
        with self.hub.db_lock:
            rows = self.hub.db.execute(
                "SELECT ts, action, detail FROM audit WHERE pi=? AND ok=1 AND action LIKE 'core\\_%' ESCAPE '\\' "
                "AND action NOT IN ('core_rule_remove','core_stop') AND ts>=? ORDER BY ts DESC LIMIT 20",
                (pi, now - WINDOW_S)).fetchall()
        return [{"ts": ts, "text": f"{action.removeprefix('core_')}: {detail}"} for ts, action, detail in rows]

    # --- a question
    def _fault_now(self, pi: str) -> str:
        core = self.hub.core
        with core.lock:
            s = core.pis[pi]
            trip = (s["telemetry"] or {}).get("trip")
            if not trip:
                trip = next((e["detail"] for e in s["events"] if e.get("kind") == "trip"), "")
        return str(trip or "")

    def card(self, pi: str, fault: str) -> tuple[str, dict]:
        now = self.hub.clock()
        notes, records = pick(self.notes(now), self.records(pi, now), pi, now)
        return card_text(pi, fault or "(say what happened)", notes, records, now)

    def ask(self, me: dict, pi: str, fault: str) -> dict:
        if not self._may(me):
            return {"ok": False, "error": f"Your role ({me['role']}) may not ask."}
        fault = clean(fault, FAULT_CHARS)
        if pi not in C.FRED_MACHINES or not fault:
            return {"ok": False, "error": "Choose a FrED and say what happened."}
        t3 = self.hub.tier3
        if not t3:
            return {"ok": False, "error": "No model on this hub."}
        if self.hub.models and self.hub.models.job:
            return {"ok": False, "error": "The model is being switched. Wait for it."}
        if not L.full(L.mode_now(self.hub.models)):
            return {"ok": False, "error": "This needs the 27B."}
        if t3.busy():
            return {"ok": False, "error": "Tier 3 is already running."}
        text, ids = self.card(pi, fault)
        with self.lock:
            if self.runs and self.runs[-1]["status"] == "running":
                return {"ok": False, "error": "A question is already running."}
            run = {"id": uuid.uuid4().hex[:12], "pi": pi, "fault": fault, "user": me["user"], "status": "running",
                   "started": self.hub.clock(), "model_start": None, "model_end": None, "card": text, "ids": ids,
                   "causes": [], "rejected": [], "error": None, "raw": None, "marked": None}
            self.runs.append(run)
            del self.runs[:-KEEP_RUNS]
        self._evidence("card", {"run": run["id"], "pi": pi, "by": me["user"], "system": SYSTEM, "card": text})
        self.hub._audit(me, pi, "why_ask", None, fault)
        threading.Thread(target=self._run, args=(run,), daemon=True, name="why-run").start()
        return {"ok": True, "id": run["id"]}

    def _run(self, run: dict) -> None:
        model = self.hub.tier3.model
        msgs = messages(run["card"])
        run["model_start"] = self.hub.clock()
        try:
            if getattr(model, "keeper", None):
                raw = model.stream(msgs, on_token=lambda piece: None, think=False, run_id=f"why-{run['id']}",
                                   limit=MAX_TOKENS)
            elif callable(getattr(model, "stream", None)):
                raw = model.stream(msgs, on_token=lambda piece: None, think=False, limit=MAX_TOKENS)
            else:
                raw = model(msgs, think=False)
            from fleet.hub.tier3 import extract_json, strip_thinking
            raw = strip_thinking(raw or "")
            causes, rejected = check(extract_json(raw), run["ids"])
            done = {"raw": raw, "causes": causes, "rejected": rejected, "status": "done"}
        except Exception as e:  # noqa: BLE001  the page shows why
            log.exception("why question")
            done = {"status": "error", "error": f"The model did not answer: {e}"}
        run["model_end"] = self.hub.clock()
        status = done.pop("status")
        run.update(done)
        self._evidence("answer", {"run": run["id"], "pi": run["pi"], "status": status, "raw": run["raw"],
                                  "causes": run["causes"], "rejected": run["rejected"], "error": run["error"]})
        run["status"] = status          # shown as finished only once the record is written

    def mark(self, me: dict, run_id: str, pick_: str, real: str = "") -> dict:
        """A person says which suggestion was right ("1", "2", "3"), or "none"."""
        if not self._may(me):
            return {"ok": False, "error": f"Your role ({me['role']}) may not mark."}
        with self.lock:
            run = next((r for r in self.runs if r["id"] == run_id), None)
            if run is None or run["status"] != "done":
                return {"ok": False, "error": "No such answer."}
            if pick_ not in ("none", *(str(i) for i in range(1, len(run["causes"]) + 1))):
                return {"ok": False, "error": "Say which one it was."}
            run["marked"] = {"pick": pick_, "real": clean(real, NOTE_CHARS), "by": me["user"]}
        self._evidence("marked", {"run": run_id, "pi": run["pi"], **run["marked"]})
        self.hub._audit(me, run["pi"], "why_mark", True, f"{pick_}: {run['marked']['real']}")
        return {"ok": True}

    # --- page data
    def view(self, me: dict) -> dict:
        now = self.hub.clock()
        pis = {}
        for pi in C.FRED_MACHINES:
            fault = self._fault_now(pi)
            pis[pi] = {"fault": fault, "card": self.card(pi, fault)[0]}
        with self.lock:
            r = self.runs[-1] if self.runs else None
            run = r and {k: r.get(k) for k in ("id", "pi", "fault", "status", "started", "model_start", "model_end",
                                               "causes", "rejected", "error", "marked")}
        return {"ok": True, "now": now, "simulated": self.simulated, "system": SYSTEM, "pis": pis, "run": run,
                "notes": self.notes(now), "wheres": list(WHERES), "ago": list(AGO_HOURS),
                "can": self._may(me), "can_remove": me["role"] in C.OPS}

"""Spool card: the 27B reads a few lines of numbers instead of logs and a fleet dump (8 Dec).

1. A person runs the spool alone and presses Record: normal, then with something changed, then normal again.
   Each press keeps the last 20 s of that FrED's 2 Hz readings.
2. host-pi turns the first two into a short card (spool_tools.py). The model gets only SYSTEM plus that card, is
   not told whether anything changed, and may ask for two more short facts.
3. If it says something is wrong, its current threshold becomes a rule, replayed on the recordings (check). The
   third recording is never shown to the model, so it is a fair false-alarm test.
4. A person approves it (tier3.decide). From then on watch_once() checks it once a second, with no model call.

The rule only calls a person: it switches nothing. The watcher does not need Tier 2 to be on, because Tier 2's
"stall" check would stop a spool-only run (the spool encoder reads 0). The blind trials are in spool_trials.py.
"""
from __future__ import annotations

import csv
import json
import logging
import math
import statistics
import threading
import time
import uuid
from pathlib import Path

from fleet import common as C
from fleet.hub.run_logs import RUN_CSV_COLUMNS
from fleet.hub.spool_tools import WINDOW_S, card_text, next_turn, stats, threshold, used  # noqa: F401 (tier3 too)
from fleet.hub.spool_trials import Trials
from sim.learned_rules import OPS, RuleSet, load_csv_log, validate_rule, verify_rule

log = logging.getLogger("fred-hub.card")

# Fixed words, so the model server reads them once and keeps them (its saved opening). Any edit here costs one
# slow first question again.
SYSTEM = """You check the spool motor of a FrED fiber extruder. It winds the fiber through a gearbox; only this \
motor is on.
You get recordings at the same motor power: "normal" ones, and "now". Now may be just as healthy as normal, or \
something may be wrong. You cannot see the machine, so judge from the numbers only.
Reply with one JSON object and nothing else. Either your answer:
{"anomaly":"yes" or "no","cause":"<likely physical cause, at most 12 words, or none>","op":">" or "<" or "none",\
"value":<mA>}
op and value make the rule "5 s median current op value", which calls a person; it must stay quiet on normal. With \
"anomaly":"no" use "op":"none","value":0.
Or, at most twice, ask a tool:
{"tool":"try_rule","op":">","value":<mA>}  how often that rule fires on each recording
{"tool":"show_rows","which":"normal" or "now"}  10 raw readings; only if the numbers given are not enough"""

MAX_TOKENS = 100             # reply limit: the JSON above is about 50
STEPS = ("normal", "changed", "normal_again")
CAPTURE_S = 20.0             # what one Record press keeps
SETTLE_S = 3.0               # the spool must have run this long before that, so spin-up is not in it
MIN_ROWS = 30                # of about 40 in 20 s
FRESH_S = 3.0
DUTY_BAND = 2.0              # a rule holds only near the motor power it was learned at, in %
REARM_S = 5.0                # an alert can come again after this long back to normal
PREFIX = "card-"


# ------------------------------------------------------------------ recordings -> card
def segment(rows: list[dict], now: float) -> tuple[list[dict] | None, str | None]:
    """The last CAPTURE_S of a running FrED's rows, or why they can't be used."""
    need = CAPTURE_S + SETTLE_S
    back = [r for r in rows if r.get("wall_ts", 0) >= now - need]
    if not back or now - back[-1]["wall_ts"] > FRESH_S:
        return None, "No fresh readings: is this FrED running?"
    duties = [r.get("spool_duty") or 0.0 for r in back]
    if min(duties) <= 0 or max(duties) - min(duties) > 1 or now - back[0]["wall_ts"] < need - 1.5:
        return None, f"Let the spool run at one power for {need:.0f} s first."
    seg = [r for r in back if r["wall_ts"] >= now - CAPTURE_S]
    if any((r.get("heater_duty") or 0) > 0 for r in seg):
        return None, "Switch the heater off first, then wait and record again."
    if sum(r.get("spool_ma") is not None for r in seg) < MIN_ROWS:
        return None, "Not enough current readings: the sensor or the link dropped out."
    return seg, None


def messages(text: str) -> list[dict]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]


# ------------------------------------------------------------------ answer -> checked rule
def check(card: dict, run_id: str, obj: dict, asked: list | None = None) -> tuple[dict, list, list]:
    """The model's JSON -> (summary, items, rejected), in tier3's shape. A rule is replayed here. A trial's answer
    is only scored, never turned into a rule."""
    said = obj.get("anomaly")
    anomaly = True if said in (True, "yes") else False if said in (False, "no") else None
    cause = str(obj.get("cause") or "").strip().rstrip(".")[:160]
    summary = {"scope": "one", "anomaly": anomaly, "cause": cause, "tools": used(asked or [])}
    if anomaly is None:
        summary["diagnosis"] = "No yes or no answer."
        return summary, [], [{"what": "answer", "reason": f"anomaly {said!r} is not yes or no"}]
    summary["diagnosis"] = f"Something is wrong: {cause or 'no cause given'}." if anomaly else "Looks normal."
    op, value = obj.get("op"), obj.get("value")
    if card.get("trial") or not anomaly:
        return summary, [], []
    if op not in (">", "<") or isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or abs(value) > 3200:
        return summary, [], [{"what": f"rule {op!r} {value!r}", "reason": "not '>' or '<' with a current in mA"}]
    pi, duty = card["pi"], card["duty"]
    rule, why = validate_rule({
        "id": f"{PREFIX}{pi}-{run_id[:6]}", "source_run": Path(card["changed"]).stem, "window_s": WINDOW_S,
        "when_all": [{"metric": "spool_duty_med", "op": ">=", "value": max(0.1, duty - DUTY_BAND)},
                     {"metric": "spool_duty_med", "op": "<=", "value": duty + DUTY_BAND},
                     {"metric": "spool_ma_med", "op": op, "value": float(value)}],
        "action": "hold_call", "reason": cause or "Spool current changed.",
    })
    if rule is None:
        return summary, [], [{"what": "rule", "reason": why}]
    try:
        healthy = [load_csv_log(p) for p in card["healthy"]]
        changed_rows = load_csv_log(card["changed"])
    except OSError as e:
        return summary, [], [{"what": "rule", "reason": f"recording missing: {e}"}]
    ver = verify_rule(rule, healthy, incident_log=changed_rows, expected_action="hold_call")
    (a_lo, a_hi), (b_lo, b_hi) = card["normal_ma"], card["changed_ma"]
    if not (a_hi <= value < b_lo if op == ">" else b_hi < value <= a_lo):
        ver.update(passed=False, badge=f"FAIL · {value:g} mA is not between the two recordings")
    item = {"kind": "rule", "pi": pi, "rule": rule, "label": f"Rule {rule['id']} -> call a person",
            "why": rule["reason"], "verification": ver, "id": uuid.uuid4().hex[:8], "status": "pending",
            "by": None, "result": None}
    if not ver["passed"]:
        item.update(status="rejected", result=ver["badge"])
    return summary, [item], []


# ------------------------------------------------------------------ the page and the watcher
class SpoolCard:
    system = SYSTEM

    def __init__(self, hub, folder: str | Path | None = None, simulated: bool = False):
        self.hub, self.simulated = hub, simulated
        if folder is None and hub.core.runs_dir is not None:
            folder = hub.core.runs_dir.parent / "spool_card"
        self.folder = Path(folder) if folder else None
        self.lock = threading.Lock()
        self.steps: dict = {}            # pi -> step -> {file, ts, stats}
        self.catches: dict = {}          # pi -> the last alert
        self._active: dict = {}          # rule id -> when it was last true
        if self.folder and (self.folder / "state.json").is_file():
            try:
                self.steps = json.loads((self.folder / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.warning("could not read the spool card state")
        self.trials = Trials(self)

    def _may(self, me: dict) -> bool:
        return me["role"] in (*C.OPS, "kiosk")

    def _evidence(self, kind: str, data: dict) -> None:
        if self.folder is None:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.folder / "evidence.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": round(self.hub.clock(), 1), "kind": kind, "simulated": self.simulated,
                                 **data}) + "\n")

    def _rows(self, pi: str, last: int | None = None) -> list[dict]:
        core = self.hub.core
        with core.lock:
            rows = list(core.pis[pi]["run_rows"])
        return rows[-last:] if last else rows

    def take(self, pi: str, name: str, duty: float | None = None) -> tuple[dict | None, str | None]:
        """Keep the last 20 s of this FrED as a file. duty: the spool power it must match."""
        seg, why = segment(self._rows(pi), self.hub.clock())
        if seg is None:
            return None, why
        got = stats(seg)
        if duty is not None and abs(got["duty"] - duty) > DUTY_BAND:
            return None, f"Use the same spool power as before ({duty:.0f} %)."
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime(self.hub.clock()))
        path = self.folder / f"{pi}_{stamp}_{name}.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=RUN_CSV_COLUMNS, extrasaction="ignore", restval="")
            w.writeheader()
            w.writerows(seg)
        return {"file": str(path), "ts": self.hub.clock(), "stats": got,
                "ma": [r["spool_ma"] for r in seg if r.get("spool_ma") is not None]}, None

    def capture(self, me: dict, pi: str, step: str) -> dict:
        if not self._may(me):
            return {"ok": False, "error": f"Your role ({me['role']}) may not record."}
        if pi not in C.FRED_MACHINES or step not in STEPS or self.folder is None:
            return {"ok": False, "error": "Unknown machine or step."}
        with self.lock:
            have = dict(self.steps.get(pi) or {})
        missing = [s for s in STEPS[:STEPS.index(step)] if s not in have]
        if missing:
            return {"ok": False, "error": f"Record {missing[0].replace('_', ' ')} first."}
        rec, why = self.take(pi, step, None if step == "normal" else have["normal"]["stats"]["duty"])
        if rec is None:
            return {"ok": False, "error": why}
        got, path = rec["stats"], Path(rec["file"])
        with self.lock:
            if step == "normal":
                have = {}
            have[step] = rec
            self.steps[pi] = have
            (self.folder / "state.json").write_text(json.dumps(self.steps), encoding="utf-8")
        self._evidence("recording", {"pi": pi, "step": step, "file": path.name, "by": me["user"], "stats": got})
        self.hub._audit(me, pi, "card_record", True, f"{step}: {got['ma_med']:g} mA at {got['duty']:g} %")
        return {"ok": True, "stats": got}

    def card(self, pi: str) -> dict | None:
        """The card for this FrED, once all three recordings exist."""
        with self.lock:
            have = dict(self.steps.get(pi) or {})
        if any(s not in have or "ma" not in have[s] for s in STEPS):
            return None
        a, b = have["normal"]["stats"], have["changed"]["stats"]
        healthy = [have["normal_again"]["file"], have["normal"]["file"]]     # the first one the model never sees
        return {"pi": pi, "duty": a["duty"], "simulated": self.simulated, "changed": have["changed"]["file"],
                "healthy": healthy, "normal_ma": [a["ma_lo"], a["ma_hi"]], "changed_ma": [b["ma_lo"], b["ma_hi"]],
                "differs": threshold([("normal", a)], b), "text": card_text(pi, [("normal", a)], b, self.simulated),
                "series": [["normal", have["normal"]["ma"]], ["now", have["changed"]["ma"]]]}

    def ask(self, me: dict, pi: str, wait: bool = False) -> dict:
        if not self._may(me):
            return {"ok": False, "error": f"Your role ({me['role']}) may not ask."}
        card = self.card(pi) if pi in C.FRED_MACHINES else None
        if card is None:
            return {"ok": False, "error": "Make all three recordings first."}
        if not self.hub.tier3:
            return {"ok": False, "error": "No model on this hub."}
        self._evidence("card", {"pi": pi, "by": me["user"], "system": SYSTEM, "card": card["text"]})
        return self.hub.tier3.start(me, f"Spool card for {pi}", card=card, wait=wait)

    # --- the approved rules, once a second, no model
    def watch_once(self) -> list[dict]:
        core, now, new = self.hub.core, self.hub.clock(), []
        for rule in core.list_learned_rules():
            pi = next((p for p in C.FRED_MACHINES if rule["id"].startswith(f"{PREFIX}{p}-")), None)
            if pi is None:
                continue
            need = max(2, int(round(rule["window_s"] * 2)))
            rows = self._rows(pi, need)
            hit = bool(rows) and now - rows[-1]["wall_ts"] <= FRESH_S \
                and rows[-1]["wall_ts"] - rows[0]["wall_ts"] <= rule["window_s"] * 2 \
                and RuleSet([rule])(rows) is not None
            last = self._active.get(rule["id"])
            if not hit:
                if last is not None and now - last >= REARM_S:
                    del self._active[rule["id"]]
                continue
            self._active[rule["id"]] = now
            if last is not None:
                continue
            new.append(self._alert(pi, rule, rows, now))
        return new

    def _alert(self, pi: str, rule: dict, rows: list[dict], now: float) -> dict:
        cond = rule["when_all"][-1]
        ma = statistics.median(r["spool_ma"] for r in rows if r.get("spool_ma") is not None)
        # How long the single readings had already been past the threshold when the alert came.
        since = now
        for r in reversed(self._rows(pi, 120)):
            if r.get("spool_ma") is None or not OPS[cond["op"]](r["spool_ma"], cond["value"]):
                break
            since = r["wall_ts"]
        got = {"ts": now, "pi": pi, "rule": rule["id"], "ma": round(ma, 1), "op": cond["op"], "value": cond["value"],
               "after_s": round(now - since, 1), "reason": rule["reason"]}
        detail = f"Spool current {ma:.0f} mA {cond['op']} {cond['value']:g}: {rule['reason']}"
        core = self.hub.core
        with core.lock:
            s = core.pis[pi]
            s["tier2_last_action"] = {"ts": now, "action": "hold_call", "source_tier": "learned", "detail": detail}
            s["events"].appendleft({"ts": now, "kind": "tier2_call", "detail": detail})
        self.catches[pi] = got
        self.hub._audit({"user": "learned rule", "role": "admin"}, pi, "card_alert", True, detail)
        self._evidence("alert", got)
        return got

    def start_watch(self) -> None:
        def loop():
            while True:
                try:
                    self.watch_once()
                except Exception:  # noqa: BLE001  the watcher must keep going
                    log.exception("spool card watch")
                time.sleep(1.0)
        threading.Thread(target=loop, daemon=True, name="card-watch").start()

    # --- page data
    def view(self, me: dict) -> dict:
        core, now = self.hub.core, self.hub.clock()
        rules = core.list_learned_rules()
        pis = {}
        for pi in C.FRED_MACHINES:
            with core.lock:
                s = core.pis[pi]
                t, rx = dict(s["telemetry"] or {}), s["rx"]
            card = self.card(pi)
            with self.lock:
                steps = {k: {"ts": v["ts"], **v["stats"]} for k, v in (self.steps.get(pi) or {}).items()}
            pis[pi] = {
                "live": {"state": t.get("state"), "spool_pct": t.get("spool_pct"), "spool_ma": t.get("spool_ma"),
                         "bus_v": t.get("spool_bus_v"), "heater_pct": t.get("heater_pct"),
                         "stale": rx is None or now - rx > FRESH_S},
                "steps": steps, "card": card and card["text"], "differs": card and card["differs"],
                "rules": [r for r in rules if r["id"].startswith(f"{PREFIX}{pi}-")],
                "catch": self.catches.get(pi),
            }
        run = None
        t3 = self.hub.tier3
        if t3:
            with t3.lock:
                r = next((x for x in reversed(t3.runs) if x.get("card")), None)
                if r:
                    run = {k: r.get(k) for k in ("id", "status", "stage", "error", "started", "model_start",
                                                 "model_end", "summary", "stream_output", "tokens_out")}
                    run.update(pi=r["card"]["pi"], items=[dict(i) for i in r["items"]],
                               rejected=list(r["rejected"]))
        return {"ok": True, "now": now, "simulated": self.simulated, "system": SYSTEM, "pis": pis, "run": run,
                "trials": self.trials.view(),
                "can": self._may(me), "can_decide": me["role"] in C.OPS}

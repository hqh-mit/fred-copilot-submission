"""Tier 3 harness: runs inside fred-hub on host-pi.

An operator presses "Ask tier 3" between runs. The harness gathers what the hub knows about the fleet
(including compact physics summaries of recent 2 Hz runs), asks the model on the cluster
(distributed-llama's dllama-api on isaac-pi, OpenAI-style chat API), checks every proposal in the
answer against fixed rules, auto-verifies proposed Tier 2 learned rules against stored healthy runs
plus the latest incident run, and shows the survivors on the dashboard.
Any model may diagnose or propose (since 9 Dec); lookup.LOOKUP_ONLY brings back the 27B-only rule of 7 Dec.
Nothing happens until an operator approves a proposal:
- an approved action goes through Hub.act, the same path and role checks as a button press
  (Start still needs the GPIO23 press at the machine);
- an approved setting updates `hub.core` desired setpoints for Run N+1 when `fred-core` is in
  contact for that Pi (falling back to a clear operator note if the Pi uses the stock FrED app);
- an approved Tier 2 learned rule (blocked if healthy_false_alarms > 0) is persisted into
  `learned_rules.json` via `hub.core.add_learned_rule()` and records `learning_note` if present.

Every run is stored in the hub database (table tier3_runs) with the prompt, the raw answer and the
inference start and end times, so runs can be used as evidence later.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass

from fleet import common as C
from fleet import llm_modes as M
from fleet.hub import fleet_brief as FB, model_tools as MT
from fleet.hub import lookup as L
from fleet.hub import spool_card as SC
from sim.learned_rules import ALLOWED_ACTIONS, METRICS, OPS, validate_rule, verify_rule

log = logging.getLogger("fred-hub.tier3")

DEFAULT_URL = "http://10.0.0.2:9990/v1"   # dllama-api on isaac-pi, over the wired switch
MAX_TOKENS, THINK_MAX_TOKENS = 800, 2048   # reply limit; with thinking on, the reasoning counts against it
HEALTH_EVERY_S = 30.0
HISTORY_MIN = 60
MAX_ITEMS = 12
MAX_NOTE = 1000
KEEP_RUNS = 10


@dataclass(frozen=True)
class Setting:
    label: str
    unit: str
    lo: float
    hi: float


# Ranges are the FrED app's own control limits (fred-device/user_interface.py), plus spool PWM duty.
SETTINGS = {
    "target_diameter_mm": Setting("Target diameter", "mm", 0.30, 0.60),
    "temperature_setpoint_c": Setting("Temperature setpoint", "°C", 65, 150),
    "extrusion_rpm": Setting("Extrusion motor speed", "RPM", 0, 20),
    "spool_setpoint_rpm": Setting("Spool motor setpoint", "RPM", 0, 60),
    "spool_pct": Setting("Spool PWM duty", "%", 0, 100),
    "fan_duty_pct": Setting("Fan duty cycle", "%", 0, 100),
}

# Mapping from Tier 3 setting names to fleet/core/api.py LIMITS keys (spool_setpoint_rpm stays note/calibration fallback).
CORE_SETTING_MAP = {
    "temperature_setpoint_c": "temp_c",
    "fan_duty_pct": "fan_pct",
    "extrusion_rpm": "extruder_rpm",
    "target_diameter_mm": "target_diam_mm",
    "spool_pct": "spool_pct",
}

# Actions the model may propose: the agent's list minus file downloads and arming housekeeping.
PROPOSABLE = ("stop", "snapshot", "checks", "list_logs", "reboot", "start_app")


# ------------------------------------------------------------------ model client
def _leading_system(messages: list) -> int:
    n = 0
    while n < len(messages) and messages[n].get("role") == "system":
        n += 1
    return n


def _stages(messages: list):
    """The stages the model saves: 1 (the system prompt) or, for several system messages, 1, 2, ... each one longer."""
    n = _leading_system(messages)
    return list(range(1, n + 1)) if n > 1 else 1


class ChatModel:
    """OpenAI-style chat client for dllama-api. Standard library only."""

    # timeout_s is the longest silence allowed: the cluster sends nothing while it reads the prompt (about 2 tokens/s).
    # keeper: address of fred-ask (ask_keeper.py), which holds a question open while this hub restarts.
    def __init__(self, base_url: str = DEFAULT_URL, timeout_s: float = 3600.0, temperature: float = 0.2,
                 keeper: str | None = None):
        self.base = base_url.rstrip("/")
        self.timeout_s, self.temperature = timeout_s, temperature
        self.keeper = keeper.rstrip("/") if keeper else None
        self.busy_elsewhere = False          # the model took the connection but is working on something else
        self.finished_at: float | None = None   # when the keeper saw the last answer end

    def _request(self, messages: list, think: bool, stream: bool, limit: int | None = None) -> urllib.request.Request:
        body = {"messages": messages, "max_tokens": limit or (THINK_MAX_TOKENS if think else MAX_TOKENS),
                "temperature": self.temperature, "stream": stream,
                "fred_think": bool(think),    # our dllama-api: reason first (true) or answer straight away
                "fred_prefix_messages": _stages(messages)}    # our dllama-api: keep what it has read after each one
        headers = {"Content-Type": "application/json", **({"Accept": "text/event-stream"} if stream else {})}
        return urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body).encode(), headers=headers)

    def health(self) -> bool:
        self.busy_elsewhere = False
        try:
            with urllib.request.urlopen(self.base + "/models", timeout=3) as r:
                return r.status == 200
        except TimeoutError:                 # connected, then silence (a Pi that is off raises URLError instead)
            self.busy_elsewhere = True
            return False
        except (OSError, urllib.error.URLError):
            return False

    def __call__(self, messages: list, think: bool = False) -> str:
        with urllib.request.urlopen(self._request(messages, think, False), timeout=self.timeout_s) as r:
            data = json.loads(r.read())
        return data["choices"][0]["message"]["content"] or ""

    def stream(self, messages: list, on_token=None, think: bool = False, run_id: str | None = None,
               limit: int | None = None) -> str:
        """Ask the model and follow the answer. With a keeper and a run_id the question goes through the keeper,
        and straight to the model only if no keeper is listening (never twice)."""
        req = self._request(messages, think, True, limit)
        self.finished_at = None
        if self.keeper and run_id:
            try:
                r = urllib.request.urlopen(urllib.request.Request(
                    f"{self.keeper}/ask/{run_id}", data=req.data, headers=dict(req.header_items())),
                    timeout=self.timeout_s)
            except urllib.error.URLError as e:
                if not isinstance(e.reason, ConnectionRefusedError):
                    raise
                log.warning("no question keeper at %s: a hub restart would lose this answer", self.keeper)
            else:
                with r:
                    return self._read(r, on_token, kept=True)
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
            return self._read(r, on_token)

    def resume(self, run_id: str, on_token=None) -> str:
        """Read a question the keeper is still holding, or has finished, from its start."""
        self.finished_at = None
        with urllib.request.urlopen(f"{self.keeper}/ask/{run_id}", timeout=self.timeout_s) as r:
            return self._read(r, on_token, kept=True)

    def _read(self, r, on_token=None, kept: bool = False) -> str:
        """Follow OpenAI SSE chunks from dllama-api, falling back cleanly if the server returns JSON."""
        parts, ended = [], False
        ctype = (r.headers.get("Content-Type") or "").lower()
        if "text/event-stream" not in ctype:
            raw_bytes = r.read()
            try:
                data = json.loads(raw_bytes)
                txt = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            except json.JSONDecodeError:
                txt = raw_bytes.decode("utf-8", errors="replace")
            if txt and on_token:
                on_token(txt)
            return txt
        in_reasoning = False
        for raw_line in r:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if "fred_keeper" in chunk:   # the keeper's last line
                if error := chunk["fred_keeper"].get("error"):
                    raise RuntimeError(error)
                self.finished_at, ended = chunk["fred_keeper"].get("finished"), True
                continue
            choice = (chunk.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}
            r_piece = delta.get("reasoning_content")
            c_piece = delta.get("content")
            if r_piece:
                emit = ("<think>" if not in_reasoning else "") + r_piece
                in_reasoning = True
                parts.append(emit)
                if on_token:
                    on_token(emit)
            if c_piece:
                emit = ("</think>\n" if in_reasoning else "") + c_piece
                in_reasoning = False
                parts.append(emit)
                if on_token:
                    on_token(emit)
        if in_reasoning:
            parts.append("</think>")
            if on_token:
                on_token("</think>")
        if kept and not ended:
            raise RuntimeError("The question keeper stopped before the answer was complete.")
        return "".join(parts)


# ------------------------------------------------------------------ answer parsing
def strip_thinking(text: str) -> str:
    """Qwen models may reason inside <think>...</think> first; keep only what follows."""
    if "</think>" in text:
        return text.rsplit("</think>", 1)[1]
    if text.lstrip().startswith("<think>"):
        return ""   # ran out of tokens while still thinking
    return text


def split_stream(text: str) -> tuple[str, str]:
    """Split partial or completed model output into (thought_stream, answer_stream) for live UI display."""
    if not text:
        return "", ""
    low = text.lstrip()
    if "<think>" in text:
        after_open = text.split("<think>", 1)[1]
        if "</think>" in after_open:
            thought, rest = after_open.split("</think>", 1)
            return thought.strip(), rest.strip()
        return after_open.lstrip(), ""
    if "</think>" in text:
        thought, rest = text.split("</think>", 1)
        return thought.strip(), rest.strip()
    if low.startswith("{") or "```" in low:
        return "", text.strip()
    return "", text


def extract_json(text: str) -> dict | None:
    """The first JSON object in the text (handles ```json fences and chatter around it)."""
    dec = json.JSONDecoder()
    i = text.find("{")
    while i != -1:
        try:
            obj, _ = dec.raw_decode(text, i)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        i = text.find("{", i + 1)
    return None


def _targets(pi, machines_only: bool) -> list | str:
    """Machine names a proposal applies to, or a reason it can't apply."""
    pool = C.FRED_MACHINES if machines_only else list(C.FLEET)
    if pi == "all":
        return list(C.FRED_MACHINES)
    if pi not in C.FLEET:
        return f"unknown machine {pi!r}"
    if pi not in pool:
        return f"{pi} is not a FrED machine"
    return [pi]


def check_answer(obj: dict) -> tuple[dict, list, list]:
    """Model answer -> (summary, accepted items, rejected items with reasons). Pure function."""
    summary = {
        "diagnosis": str(obj.get("diagnosis") or "").strip()[:2000],
        "scope": obj.get("scope") if obj.get("scope") in ("one", "fleet", "none") else "unclear",
    }
    lnote = str(obj.get("learning_note") or "").strip()[:280]
    if lnote:
        summary["learning_note"] = lnote
    items, rejected = [], []

    for p in obj.get("actions") or []:
        if not isinstance(p, dict):
            continue
        name, why = p.get("action"), str(p.get("why") or "")[:300]
        a = C.ACTIONS.get(name)
        if name not in PROPOSABLE or a is None:
            rejected.append({"what": f"action {name!r}", "reason": "not on the list"})
            continue
        t = _targets(p.get("pi"), a.machines_only)
        if isinstance(t, str):
            rejected.append({"what": f"{a.label} on {p.get('pi')}", "reason": t})
            continue
        for pi in t:
            items.append({"kind": "action", "pi": pi, "action": name, "label": a.label,
                          "hardware": a.hardware, "why": why})

    for s in obj.get("settings") or []:
        if not isinstance(s, dict):
            continue
        name, why = s.get("name"), str(s.get("why") or "")[:300]
        spec = SETTINGS.get(name)
        if spec is None:
            rejected.append({"what": f"setting {name!r}", "reason": "not on the list"})
            continue
        v = s.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            rejected.append({"what": spec.label, "reason": f"value {v!r} is not a number"})
            continue
        if not spec.lo <= v <= spec.hi:
            rejected.append({"what": f"{spec.label} {v} {spec.unit}",
                             "reason": f"outside {spec.lo}–{spec.hi} {spec.unit}"})
            continue
        t = _targets(s.get("pi"), True)
        if isinstance(t, str):
            rejected.append({"what": f"{spec.label} on {s.get('pi')}", "reason": t})
            continue
        for pi in t:
            items.append({"kind": "setting", "pi": pi, "name": name, "label": spec.label,
                          "value": v, "unit": spec.unit, "why": why})

    for r in obj.get("rules") or []:
        if not isinstance(r, dict):
            continue
        rule_in = dict(r)
        raw_pi = rule_in.pop("pi", None)
        if raw_pi in (None, "", "all", "fleet"):
            pi_label = "fleet"
        elif raw_pi in C.FRED_MACHINES:
            pi_label = raw_pi
        else:
            rejected.append({"what": f"rule {r.get('id') or '?'}", "reason": f"unknown machine {raw_pi!r}"})
            continue
        clean, err = validate_rule(rule_in)
        if err is not None:
            rejected.append({"what": f"rule {r.get('id') or '?'}", "reason": err})
            continue
        items.append({
            "kind": "rule",
            "pi": pi_label,
            "rule": clean,
            "label": f"Rule {clean['id']} -> {clean['action']}",
            "why": clean["reason"],
            "verification": None,
        })

    if len(items) > MAX_ITEMS:
        rejected.append({"what": f"{len(items) - MAX_ITEMS} more proposals", "reason": f"over {MAX_ITEMS}"})
        items = items[:MAX_ITEMS]
    for it in items:
        it.update(id=uuid.uuid4().hex[:8], status="pending", by=None, result=None)
    return summary, items, rejected


# ------------------------------------------------------------------ prompt
SCHEMA = """{
  "diagnosis": "plain words: what the data shows, and what it can't show",
  "scope": "one" | "fleet" | "none",
  "actions": [{"pi": "<machine or all>", "action": "<action>", "why": "<short>"}],
  "settings": [{"pi": "<machine or all>", "name": "<setting>", "value": <number>, "why": "<short>"}],
  "rules": [{"id": "<slug>", "source_run": "<run_id>", "window_s": 20,
    "when_all": [{"metric": "<metric>", "op": ">|<|>=|<=|==", "value": <number>}],
    "action": "<tier2_action>", "reason": "<plain words>"}],
  "learning_note": "<optional short takeaway for the team log, max 280 chars>"
}"""


def system_prompt() -> str:
    acts = "\n".join(f"- {n}: {C.ACTIONS[n].label}" for n in PROPOSABLE)
    sets = "\n".join(f"- {n}: {s.label}, {s.lo}–{s.hi} {s.unit}" for n, s in SETTINGS.items())
    metrics = ", ".join(METRICS)
    ops = ", ".join(OPS.keys())
    r_acts = ", ".join(ALLOWED_ACTIONS)
    return f"""You are tier 3 of FrED Copilot. The fleet is four FrED desktop fiber extruders \
({", ".join(C.FRED_MACHINES)}) plus a hub ({C.HUB}). Each FrED melts glue stick in a heated nozzle, \
pulls the fiber onto a spool with a DC motor, cools it with a fan, and measures its diameter with a camera.
You run between extrusion runs. Read the fleet data and recent 2 Hz run summaries (`recent_runs`), \
say whether a problem belongs to one machine ("one"), to all of them ("fleet"), or there is none ("none"), \
and propose what to do next.

Rules:
- Use only the data given. If `recent_runs` is empty or a channel is missing, say what you cannot see.
- Every proposal goes to a person who approves or dismisses it. Nothing happens without approval.
- Propose a Tier 2 learned rule in `rules` only when a clear repeatable fault pattern appears in `recent_runs`.
  Every rule is replay-checked on healthy runs and blocked if it raises any false alarm.
- Propose nothing when nothing is needed. Keep it short.

Actions you may propose:
{acts}

Settings you may propose for the next run (value must be inside the range):
{sets}

Tier 2 rule DSL whitelists:
- metrics: {metrics}
- ops: {ops}
- actions: {r_acts}

Reply with one JSON object and nothing else, in this form:
{SCHEMA}"""


SPLIT_AT = "Actions you may propose:"


def system_messages() -> list[dict]:
    """The instructions as two system messages: who the model is and the rules, then the lists that grow (actions,
    settings, rule measures) and the reply form. The model keeps what it has read after each message, so a new
    measure re-reads only the second one, not the first (8 Dec: one word added made it read all 783 tokens again)."""
    first, rest = system_prompt().split(SPLIT_AT, 1)
    return [{"role": "system", "content": first.rstrip()}, {"role": "system", "content": SPLIT_AT + rest}]


def _flags(t: dict) -> list:
    th = t.get("throttled") or {}
    return sorted(k for k, v in th.items() if v is True) if isinstance(th, dict) else []


def gather(hub, note: str = "") -> dict:
    """What the hub knows right now (live telemetry + recent 2 Hz runs), trimmed to what the model needs."""
    now = hub.clock()
    v = hub.view({"user": "tier3", "login": None, "role": "viewer"})
    core_pis = (v.get("core") or {}).get("pis") or {}
    machines = {}
    for pi, s in v["pis"].items():
        t = s.get("telemetry") or {}
        adc = t.get("adc") or {}
        hist = hub.history(pi, HISTORY_MIN)
        temps = [r[1] for r in hist if r[1] is not None]
        entry = {
            "role": "FrED machine" if s["machine"] else "hub",
            "status": s["status"], "seconds_since_report": s["age_s"],
            "app_running": t.get("app_running"),
            "extruder_temp_c": None if adc.get("temp_c") is None else round(adc["temp_c"], 1),
            "cpu_temp_c": t.get("cpu_c"), "load1": t.get("load1"), "mem_used_pct": t.get("mem_used_pct"),
            "power_flags": _flags(t), "camera": t.get("camera"), "last_stop": t.get("last_stop"),
            f"last_{HISTORY_MIN}_min": {
                "samples": len(hist),
                "extruder_temp_c": ({"min": round(min(temps), 1), "max": round(max(temps), 1),
                                     "mean": round(sum(temps) / len(temps), 1)} if temps else None),
                "app_running_share": round(sum(r[3] for r in hist) / len(hist), 2) if hist else None,
            },
        }
        cp = core_pis.get(pi)
        ct = cp.get("telemetry") if isinstance(cp, dict) else None
        if isinstance(ct, dict):
            entry["core"] = {
                "state": ct.get("state"),
                "mode": ct.get("mode"),
                "temp_c": ct.get("temp_c"),
                "heater_pct": ct.get("heater_pct"),
                "fan_pct": ct.get("fan_pct"),
                "spool_pct": ct.get("spool_pct"),
                "spool_rpm": ct.get("spool_rpm"),
                "extruder_rpm": ct.get("extruder_rpm"),
                "diameter_mm": ct.get("diameter_mm"),
                "tier2_enabled": cp.get("tier2_enabled"),
                "desired": cp.get("desired"),
            }
        machines[pi] = entry

    events = [{"minutes_ago": round((now - e["ts"]) / 60, 1), "pi": e["pi"], "action": e["action"],
               "by": e["user"], "ok": e["ok"], "detail": e["detail"]} for e in hub.audit(15)]

    core = getattr(hub, "core", None)
    recent_runs = core.recent_run_summaries(max_runs=4) if core is not None else []
    learned_rules = [
        {"id": r["id"], "action": r["action"], "reason": r["reason"]}
        for r in (core.list_learned_rules() if core is not None else [])
    ]
    out = {
        "machines": machines,
        "recent_runs": recent_runs,
        "recent_events": events,
        "operator_note": note[:MAX_NOTE],
    }
    if learned_rules:
        out["active_learned_rules"] = learned_rules
    return out


def _task_words(run: dict) -> str:
    """What a task adds under the fleet data: the team's matching records, and what to answer first."""
    if run.get("talk") is None:
        return ""
    records = "".join(f"\n- {r}" for r in run["talk"])
    return ((f"\nTeam records that may matter:{records}" if records else "")
            + f"\nTask from the operator: {run['note']}\nAnswer it first, in plain words, in \"diagnosis\".")


# ------------------------------------------------------------------ runs
class Tier3:
    def __init__(self, hub, model, clock=None):
        self.hub, self.model = hub, model
        self.clock = clock or hub.clock
        self.lock = threading.Lock()
        self.runs: list[dict] = []           # newest last, at most KEEP_RUNS
        self.model_ok: bool | None = None
        self.model_checked: float | None = None
        with hub.db_lock:
            hub.db.execute("CREATE TABLE IF NOT EXISTS tier3_runs(id TEXT PRIMARY KEY, started REAL, "
                           "finished REAL, user TEXT, status TEXT, data TEXT)")
            hub.db.commit()
            rows = hub.db.execute("SELECT data FROM tier3_runs ORDER BY started DESC LIMIT ?",
                                  (KEEP_RUNS,)).fetchall()
        self.runs = [json.loads(data) for (data,) in reversed(rows)]
        self._orphan = None                  # a run the keeper may still hold: resume() picks it up
        for r in self.runs:
            if r["status"] != "running":     # the hub restarted mid-run
                continue
            if r is self.runs[-1] and r.get("model_start") and getattr(model, "keeper", None):
                self._orphan = r
            else:
                r.update(status="error", error="The hub restarted during this run.")
        for r in self.runs:                  # proposals a small model made before the rule of 7 Dec
            if L.withdraw(r):
                self._save(r)

    def resume(self, wait: bool = False) -> None:
        """After a hub restart, carry on with the question the keeper holds. Call once hub.core exists."""
        run, self._orphan = self._orphan, None
        if run is None:
            return
        th = threading.Thread(target=self._resume, args=(run,), daemon=True, name="tier3-resume")
        th.start()
        if wait:
            th.join()

    # --- model health, checked in the background so the page never waits on it
    def check_health(self) -> None:
        if self.busy():
            return                          # dllama-api serves one request at a time
        ok = self.model.health()
        with self.lock:
            self.model_ok, self.model_checked = ok, self.clock()

    def start_health(self) -> None:
        def loop():
            while True:
                try:
                    self.check_health()
                except Exception:           # never let the health loop die
                    log.exception("tier3 health check")
                time.sleep(HEALTH_EVERY_S)
        threading.Thread(target=loop, daemon=True, name="tier3-health").start()

    def busy(self) -> bool:
        with self.lock:
            return bool(self.runs) and self.runs[-1]["status"] == "running"

    # --- start a run
    def start(self, me: dict, note: str = "", wait: bool = False, think: bool = False,
              talk: list | None = None, card: dict | None = None) -> dict:
        """talk: a task spoken or pressed on host-pi's own screen (ask.py), with the records that match it. That
        screen may start one; approving what it proposes still needs an operator.
        card: a spool card (spool_card.py) is then all the model reads; SpoolCard.ask has checked the role."""
        if card is None and me["role"] not in ((*C.OPS, "kiosk") if talk is not None else C.OPS):
            return {"ok": False, "error": f"Your role ({me['role']}) may not ask tier 3."}
        if self.hub.models and self.hub.models.job:
            return {"ok": False, "error": "The model is being switched. Wait for it."}
        if self.busy():
            return {"ok": False, "error": "Tier 3 is already running."}
        mode = L.mode_now(self.hub.models)
        if mode is None:
            return {"ok": False, "error": "Can't tell which model is loaded: it is off, loading or busy."}
        note = str(note or "")[:MAX_NOTE]
        if (talk is not None or card) and not L.full(mode):
            return {"ok": False, "error": "A task needs the 27B."}
        if not L.full(mode) and (no := L.refusal(note)):
            return {"ok": False, "error": no, "needs_27b": True}
        with self.lock:
            if self.runs and self.runs[-1]["status"] == "running":
                return {"ok": False, "error": "Tier 3 is already running."}
            run = {"id": uuid.uuid4().hex[:12], "user": me["user"], "role": me["role"], "started": self.clock(),
                   "status": "running", "stage": "Reading fleet data", "note": note,
                   "think": bool(think), "model": M.MODES[mode].label, "lookup": not L.full(mode), "talk": talk,
                   "model_start": None, "model_end": None, "finished": None, "summary": None,
                   "items": [], "rejected": [], "raw": None, "error": None, "prompt": None,
                   "trace": [], "stream_thought": "", "stream_output": "", "tokens_out": 0, "tok_per_s": None,
                   "card": card}
            self.runs.append(run)
            del self.runs[:-KEEP_RUNS]
        self._save(run)
        self.hub._audit(me, C.HUB, "tier3_run", None, "started, thinking on" if think else "started")
        th = threading.Thread(target=self._run, args=(run, me), daemon=True, name="tier3-run")
        th.start()
        if wait:
            th.join()
        return {"ok": True, "id": run["id"]}

    def _verify_rule_items(self, items: list[dict]) -> None:
        """Auto-verify proposed learned rules against stored healthy runs + latest incident run."""
        rule_items = [it for it in items if it["kind"] == "rule"]
        if not rule_items:
            return
        core = getattr(self.hub, "core", None)
        if core is not None:
            healthy_logs, incident_log, onset_s, expected_action = core.replay_corpus()
        else:
            healthy_logs, incident_log, onset_s, expected_action = [], None, None, None

        for it in rule_items:
            ver = verify_rule(
                it["rule"],
                healthy_logs,
                incident_log=incident_log,
                fault_onset_s=onset_s,
                expected_action=expected_action,
            )
            it["verification"] = ver
            if ver["healthy_false_alarms"] > 0:
                it["status"] = "rejected"
                it["result"] = ver["badge"]

    def _trace_start(self, run: dict, step_id: str, tool: str, label: str, detail: str = "") -> dict:
        step = {"id": step_id, "tool": tool, "label": label, "status": "running",
                "started": self.clock(), "finished": None, "summary": "", "detail": detail}
        with self.lock:
            run.setdefault("trace", []).append(step)
        return step

    def _trace_end(self, step: dict, status: str = "done", summary: str = "", detail: str | None = None) -> None:
        with self.lock:
            step["status"] = status
            step["finished"] = self.clock()
            if summary:
                step["summary"] = summary
            if detail is not None:
                step["detail"] = detail

    def _run(self, run: dict, me: dict) -> None:
        self._finish(run, me, lambda: self._ask(run, me))

    def _resume(self, run: dict) -> None:
        me = {"user": run["user"], "role": run.get("role") or "operator", "login": None}

        def read(on_token):
            try:
                return self.model.resume(run.get("ask_id") or run["id"], on_token=on_token)
            except urllib.error.URLError as e:       # no keeper, or it never had this question
                raise RuntimeError("The hub restarted during this run.") from e

        def work():
            step = next((s for s in reversed(run.get("trace") or []) if s["id"].startswith("infer")), None)
            if step is None:
                raise RuntimeError("The hub restarted during this run.")
            self._answer(run, me, step, read, resumed=True)

        self._finish(run, me, work)

    def _finish(self, run: dict, me: dict, work) -> None:
        try:
            work()
        except Exception as e:
            for step in list(run.get("trace") or []):
                if step.get("status") == "running":
                    self._trace_end(step, "error", str(e)[:120])
            with self.lock:
                run.update(status="error", stage=None, error=str(e))
            self.hub._audit(me, C.HUB, "tier3_run", False, str(e)[:200])
        finally:
            with self.lock:
                run["finished"] = self.clock()
            self._save(run)

    def _ask(self, run: dict, me: dict) -> None:
        if run.get("card"):             # no logs, no fleet data: the card is everything
            return self._send(run, me, SC.messages(run["card"]["text"]), SC.MAX_TOKENS)
        active_step = self._trace_start(run, "gather", "gather_fleet_telemetry", "Read 4-Pi live telemetry & fred-core state")
        ctx = gather(self.hub, run["note"])
        machines = ctx.get("machines") or {}
        freds = {k: v for k, v in machines.items() if v.get("role") == "FrED machine"}
        online = sum(1 for v in freds.values() if v.get("status") == "online")
        self._trace_end(active_step, "done", f"{online}/{len(freds)} FrEDs online · {len(ctx.get('recent_events') or [])} events")

        runs_step = self._trace_start(run, "runs", "read_run_logs", "Read recent 2 Hz extrusion CSV runs")
        recent = ctx.get("recent_runs") or []
        sim_n = sum(1 for r in recent if r.get("synthetic"))
        phys_n = len(recent) - sim_n
        run_detail = "\n".join(
            f"{r.get('pi', '?')} · {r.get('run_id', '?')} · "
            f"{'SIMULATED' if r.get('synthetic') else 'PHYSICAL'} · "
            f"diam {r.get('diam_mean_mm', '?')} mm ({r.get('diam_in_spec_pct', '?')}% in-spec)"
            for r in recent
        ) or "No stored 2 Hz CSV runs yet."
        self._trace_end(runs_step, "done",
                        f"{len(recent)} runs ({phys_n} physical, {sim_n} simulated)" if recent else "0 stored runs",
                        detail=run_detail)

        if not run["lookup"]:           # a look-up keeps every detail; the 27B gets the short form
            ctx = FB.brief(ctx)
        messages = [*([{"role": "system", "content": L.SYSTEM}] if run["lookup"] else system_messages()),
                    # no indenting: it adds about 1,300 tokens, and the cluster reads about 2 a second
                    {"role": "user", "content": "Fleet data:\n" + json.dumps(ctx, separators=(",", ":"))
                     + (f"\nQuestion: {run['note']}" if run["lookup"] else "") + _task_words(run)}]
        self._send(run, me, messages)

    def _send(self, run: dict, me: dict, messages: list, limit: int | None = None) -> None:
        think = bool(run.get("think"))
        name = run["model"]
        turn = (len(messages) - _leading_system(messages) + 1) // 2   # more than one only when a spool card's tool was answered
        active_step = self._trace_start(run, f"infer{turn}" if turn > 1 else "infer", "cluster_infer",
                                        f"Ask the {name} model on the Pis, thinking {'on' if think else 'off'}")
        ask_id = f"{run['id']}-{turn}" if turn > 1 else run["id"]      # the keeper never asks one id twice
        with self.lock:
            run.update(prompt=messages, stage=f"The {name} is reading the question", ask_id=ask_id,
                       model_start=run["model_start"] if turn > 1 else self.clock())
        self._save(run)

        def send(on_token):
            more = {"limit": limit} if limit else {}
            if getattr(self.model, "keeper", None):
                return self.model.stream(messages, on_token=on_token, think=think, run_id=ask_id, **more)
            if hasattr(self.model, "stream") and callable(self.model.stream):
                return self.model.stream(messages, on_token=on_token, think=think, **more)
            raw = self.model(messages, think=think)
            if raw:
                on_token(raw)
            return raw

        self._answer(run, me, active_step, send)

    def _answer(self, run: dict, me: dict, active_step: dict, get, resumed: bool = False) -> None:
        """Follow the model's answer (get(on_token) -> text), then check what it proposes."""
        t0 = run["model_start"]
        buf: list[str] = []
        tok_count = 0
        first = None          # (time, count) at the first written token: reading the prompt is not writing speed

        def rate(now: float):
            # a resumed answer arrives all at once at first, so its writing speed can't be measured
            if resumed or first is None or now <= first[0] or tok_count <= first[1]:
                return None
            return round((tok_count - first[1]) / (now - first[0]), 2)

        def on_token(piece: str) -> None:
            nonlocal tok_count, first
            buf.append(piece)
            if piece.strip() != "<think>":     # dllama-api sends this opener before it reads the prompt
                tok_count += max(1, len(piece.split())) if len(piece) > 12 else 1
                first = first or (self.clock(), tok_count)
            thought, out = split_stream("".join(buf))
            tps = rate(self.clock())
            with self.lock:
                if tok_count:
                    run["stage"] = f"The {run['model']} is answering"
                    run["words"] = len(thought.split()) + len(out.split())
                run["stream_thought"] = thought[-6000:]
                run["stream_output"] = out[-6000:]
                run["tokens_out"] = tok_count
                run["tok_per_s"] = tps
                active_step["summary"] = f"{tok_count} tokens" + (f" · {tps:.2f} tok/s" if tps else "")

        try:
            raw = get(on_token)
        except Exception as e:          # offline, timeout, bad reply
            self._trace_end(active_step, "error", str(e)[:120])
            raise RuntimeError(str(e) if resumed else f"Model did not answer: {e}") from e

        t1 = (resumed and getattr(self.model, "finished_at", None)) or self.clock()
        think = bool(run.get("think"))
        thought, out = split_stream(raw)
        elapsed = max(0.05, t1 - t0)
        est_toks = run["tokens_out"] or max(1, len(raw) // 4)
        tps = rate(t1)
        with self.lock:
            run.update(raw=raw, model_end=t1, stage="Checking proposals",
                       stream_thought=thought[-6000:], stream_output=out[-6000:],
                       tokens_out=est_toks, tok_per_s=tps)
        self._trace_end(active_step, "done", f"{est_toks} tokens in {elapsed:.1f} s, reading included"
                        + (f" · writing {tps:.2f} tok/s" if tps else ""))

        text = strip_thinking(raw).strip()
        obj = extract_json(text)
        if run.get("card") and (more := SC.next_turn(run["card"], run["prompt"], text, obj)):
            return self._send(run, me, more, SC.MAX_TOKENS)
        active_step = self._trace_start(run, "check", "validate_proposals",
                                        "Keep the answer, drop any proposal" if run["lookup"]
                                        else "Validate actions, setpoints & DSL rules")
        if obj is None and not (run["lookup"] and text):
            self._trace_end(active_step, "error", "No readable JSON object in reply")
            if think and "</think>" not in raw:
                raise RuntimeError("The model was still thinking when it reached its length limit: no answer. "
                                   "Ask again with thinking off.")
            raise RuntimeError("The model's answer had no readable JSON.")
        if run["lookup"]:
            (summary, rejected), items = L.check_reply(obj, text), []
        elif run.get("card"):           # builds the rule and replays it on the recordings
            summary, items, rejected = SC.check(run["card"], run["id"], obj, run["prompt"])
        else:
            summary, items, rejected = check_answer(obj)
        self._trace_end(active_step, "done", f"{len(items)} valid · {len(rejected)} refused")

        rule_items = [it for it in items if it["kind"] == "rule"]
        if rule_items:
            active_step = self._trace_start(run, "verify", "replay_verify_rules",
                                            "Replay proposed Tier 2 rules on stored runs")
            with self.lock:
                run["stage"] = "Verifying proposed rules"
            if not run.get("card"):
                self._verify_rule_items(items)
            passed = sum(1 for it in rule_items if (it.get("verification") or {}).get("passed"))
            blocked = len(rule_items) - passed
            ver_detail = "\n".join(
                f"{it['rule']['id']}: {(it.get('verification') or {}).get('badge', 'checked')}"
                for it in rule_items
            )
            self._trace_end(active_step, "done" if blocked == 0 else "error",
                            f"{passed}/{len(rule_items)} passed · {blocked} blocked", detail=ver_detail)

        with self.lock:
            run.update(summary=summary, items=items, rejected=rejected, status="done", stage=None)
        self.hub._audit(me, C.HUB, "tier3_run", True,
                        f"{len(items)} proposals, {len(rejected)} refused")

    # --- approve or dismiss one proposal
    def _core_in_contact(self, pi: str) -> bool:
        core = getattr(self.hub, "core", None)
        if core is None or pi not in core.pis:
            return False
        with core.lock:
            return (core.desired.get(pi) is not None and core.pis[pi]["synced"]
                    and core._in_contact(pi, self.hub.clock()))

    def decide(self, me: dict, run_id: str, item_id: str, approve: bool) -> dict:
        if me["role"] not in C.OPS:
            return {"ok": False, "error": f"Your role ({me['role']}) may not approve tier 3 proposals."}
        with self.lock:
            run = next((r for r in self.runs if r["id"] == run_id), None)
            item = run and next((i for i in run["items"] if i["id"] == item_id), None)
            if not item:
                return {"ok": False, "error": "No such proposal."}
            if item["status"] != "pending":
                return {"ok": False, "error": f"Already {item['status']}."}
            if approve and L.LOOKUP_ONLY and run.get("model") not in (None, L.FULL_LABEL):
                return {"ok": False, "error": "Only the 27B may propose. Dismiss this one."}
            if approve and item["kind"] == "rule":
                ver = item.get("verification") or {}
                if ver.get("healthy_false_alarms", 0) > 0:
                    item["status"] = "rejected"
                    item["result"] = ver.get("badge") or "Blocked: false alarms on healthy runs."
                    return {"ok": False, "error": "Blocked: rule had false alarms on healthy runs."}
            item.update(status="sending" if approve and item["kind"] == "action" else
                        ("approved" if approve else "dismissed"), by=me["user"])

        if item["kind"] == "action":
            what = f"{item['label']} on {item['pi']}"
        elif item["kind"] == "setting":
            what = f"{item['label']} {item['value']} {item['unit']} on {item['pi']}"
        else:
            what = f"{item['label']} ({item['pi']})"

        if not approve:
            self.hub._audit(me, item["pi"], "tier3_dismiss", True, what)
            self._save(run)
            return {"ok": True}

        if item["kind"] == "setting":
            core_key = CORE_SETTING_MAP.get(item["name"])
            if core_key and self._core_in_contact(item["pi"]):
                res = self.hub.core.set_setpoints(me, item["pi"], {core_key: item["value"]})
                if res.get("ok"):
                    note = f"Updated fred-core on {item['pi']}: {item['label']} = {item['value']} {item['unit']}."
                    with self.lock:
                        item["result"] = note
                        item["applied_to_core"] = True
                    self.hub._audit(me, item["pi"], "tier3_approve", True, what)
                    self._save(run)
                    return {"ok": True, "note": note, "desired": res.get("desired")}
                with self.lock:
                    item.update(status="failed", result=res.get("error") or "Failed to update fred-core.")
                self._save(run)
                return res
            if item["name"] == "spool_setpoint_rpm":
                note = (f"Type into the FrED app or calibration.yaml on {item['pi']}: "
                        f"{item['label']} = {item['value']} {item['unit']}.")
            else:
                note = f"Type into the FrED app on {item['pi']}: {item['label']} = {item['value']} {item['unit']}."
            with self.lock:
                item["result"] = note
            self.hub._audit(me, item["pi"], "tier3_approve", True, what)
            self._save(run)
            return {"ok": True, "note": note}

        if item["kind"] == "rule":
            core = getattr(self.hub, "core", None)
            if core is None:
                with self.lock:
                    item.update(status="failed", result="No core bridge available to save learned rules.")
                self._save(run)
                return {"ok": False, "error": item["result"]}
            res = core.add_learned_rule(item["rule"])
            if not res.get("ok"):
                with self.lock:
                    item.update(status="failed", result=res.get("error") or "Could not save rule.")
                self._save(run)
                return res
            badge = (item.get("verification") or {}).get("badge")
            note = f"Added rule {item['rule']['id']} to Tier 2" + (f" ({badge})." if badge else ".")
            lnote = (run.get("summary") or {}).get("learning_note")
            learn = getattr(self.hub, "learn", None)
            if lnote and learn is not None and not run.get("learning_note_saved"):
                lr = learn.note(me, lnote, "fred")
                if lr.get("ok"):
                    with self.lock:
                        run["learning_note_saved"] = True
            with self.lock:
                item["result"] = note
            self.hub._audit(me, item["pi"], "tier3_approve", True, what)
            self._save(run)
            return {"ok": True, "rule": res["rule"], "note": note}

        self.hub._audit(me, item["pi"], "tier3_approve", None, what)
        r = self.hub.act(me, item["pi"], item["action"])
        detail = {k: v for k, v in r.items() if k in ("result", "files", "killed") and v}
        with self.lock:
            item.update(status="done" if r.get("ok") else "failed",
                        result=r.get("error") or r.get("note") or ("Done." if r.get("ok") else "Failed."),
                        reply=json.dumps(detail, indent=1)[:1500] if detail else None)
        self._save(run)
        return r

    # --- page data
    def view(self, me: dict) -> dict:
        with self.lock:
            runs = [{k: v for k, v in r.items() if k not in ("prompt", "raw")} for r in self.runs]
            latest = self.runs[-1] if self.runs else None
            raw = latest and latest.get("raw")
            for r in runs:                   # a small model's own words may hold a diagnosis: stored, never sent
                if r.get("lookup") or r.get("withdrawn"):
                    r.update(stream_thought="", stream_output="", summary=L.public_summary(r))
            if latest and (latest.get("lookup") or latest.get("withdrawn")):
                raw = None
            return {"can_run": me["role"] in C.OPS, "can_decide": me["role"] in C.OPS,
                    "models": self.hub.models.view(me) if self.hub.models else None,
                    "lookup_only": L.LOOKUP_ONLY, "tools": MT.listing(PROPOSABLE, SETTINGS),
                    "model": {"ok": self.model_ok, "checked": self.model_checked,
                              "busy": self.model_ok is False and bool(getattr(self.model, "busy_elsewhere", False)),
                              "url": getattr(self.model, "base", None)},
                    "latest": runs[-1] if runs else None, "latest_raw": raw[-4000:] if raw else None,
                    "past": [{"id": r["id"], "started": r["started"], "status": r["status"], "user": r["user"],
                              "lookup": bool(r.get("lookup")), "n": len(r["items"])} for r in reversed(runs[:-1])]}

    def _save(self, run: dict) -> None:
        with self.lock:
            data = json.dumps(run)
        with self.hub.db_lock:
            self.hub.db.execute("INSERT OR REPLACE INTO tier3_runs VALUES (?,?,?,?,?,?)",
                                (run["id"], run["started"], run["finished"], run["user"], run["status"], data))
            self.hub.db.commit()

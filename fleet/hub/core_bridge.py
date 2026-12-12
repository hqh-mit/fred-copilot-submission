"""The hub's side of fred-core (contract: fleet/core/api.py; page contract: the FrED panel brief).

For each FrED machine the bridge keeps:
- the latest core telemetry, the last 20 core events and the latest camera frame (shared/own modes);
- a 60-minute history ring (2 Hz) for the page's charts;
- the DESIRED setpoints and mode: what the hub keeps sending. They live in the hub's SQLite, but the hub sends nothing
  to a Pi until that Pi's telemetry has arrived in this hub run (first contact). Then: no saved values -> take the
  core's own; saved values and the core idle or tripped -> send the saved ones; saved values and the core running or
  armed (or in an unknown state) -> take the core's own, so a hub restart never pushes old values onto a live machine.
  A Pi silent for CONTACT_LOST_S goes through first contact again when it comes back.
- the mode changes only while every FrED in contact is idle or tripped (set_mode refuses otherwise).
- a heartbeat: every api.SETPOINT_PERIOD_S the full desired values go out on core/setpoints. In the shared/own modes
  fred-core turns everything off if that heartbeat stops.
- a persistent 2 Hz flat CSV run logger (in `<db_dir>/runs/` when configured) and compact physics run summaries
  for Tier 3 reflection;
- an opt-in (<1 ms, 1 Hz) Tier 2 copilot hook (`tier2_enabled`, default False) that evaluates
  SafetyCheck -> RuleSet(learned_rules) -> optional tier2_policy through a bounded step gate with ACTIONS cooldowns,
  limits, and a 3-correction direction cap.

Requests (start, cancel, stop, clear_trip) go out on core/request and wait up to REQUEST_TIMEOUT_S for core/reply.
Stop is allowed for every role and the hub never refuses it. The GPIO23 press that really starts a machine is
checked by fred-core, not here: the hub only asks.

Rule for locks: never publish while holding self.lock. In tests and the practice hub a publish runs fred-core at once,
and fred-core's answer comes straight back into on_mqtt, which takes self.lock again.
"""
from __future__ import annotations

import collections
import csv
import json
import logging
import math
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fleet import common as C
from fleet.core import api, status_leds
from fleet.core.guard import validate_setpoints
from fleet.hub.run_logs import (
    RUN_CSV_COLUMNS,
    recent_run_summaries as _recent_run_summaries,
    replay_corpus as _replay_corpus,
    spool_pct_to_rpm as _spool_pct_to_rpm,
    summarize_run_csv,
)
from sim.fault_sim import ACTIONS, Plant
from sim.learned_rules import RuleSet, validate_rule
from sim.safety_rules import SafetyCheck

log = logging.getLogger("fred-hub.core")

STALE_S = 3.0                 # telemetry older than this is shown as Stale (it arrives every 0.5 s); set_mode
                              # also treats a machine's state as unknown past this age
HEARTBEAT_STOP_S = 5.0        # no telemetry for this long: stop sending setpoints (a few dropped messages are fine)
CONTACT_LOST_S = 30.0         # no telemetry for this long: out of contact (no heartbeat; first contact again on return)
SAFE_FOR_MODE = ("idle", "tripped")   # core states in which a mode change is allowed
EVENTS_KEEP = 20
HISTORY_KEEP_S = 3600.0       # in-memory ring per Pi: 60 minutes
HISTORY_MAX_ROWS = 8000       # 60 min at 2 Hz is 7200; a little room for jitter
HISTORY_MAX_POINTS = 600      # the page never needs more points than this
HISTORY_FIELDS = ("ts", "temp_c", "temp_filtered_c", "setpoint_c", "heater_pct", "diameter_mm", "spool_rpm", "spool_ma")
REQUEST_TIMEOUT_S = 5.0
REQUEST_ACTIONS = ("start", "confirm", "cancel", "stop", "clear_trip", "ack_alert", "set_limits", *api.ON_ACTIONS,
                   *api.OFF_ACTIONS, *api.DIRECTION_ACTIONS)
CORE_CONTROL_ROLES = (*C.OPS, "kiosk")
MODE_KEY = "_fleet_mode"      # row in the core_desired table that holds the fleet-wide mode

RUN_BUFFER_MAX = 2400         # 20 min at 2 Hz in memory for Tier 2 windowing
TIER2_PERIOD_S = 1.0          # evaluate Tier 2 at 1 Hz while running
MAX_DIRECTION_STEPS = 3       # 3-correction cap in one direction before calling operator
_PLANT = Plant()


def _num(x):
    """A finite number, or None."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        return None
    return x


def _default_data_paths(db_path: str | None) -> tuple[Path | None, Path | None]:
    """Derive default `<db_dir>/runs` and `<db_dir>/learned_rules.json` from hub.db_path."""
    env_runs = os.environ.get("FRED_RUNS_DIR")
    env_rules = os.environ.get("FRED_LEARNED_RULES")
    rdir = Path(env_runs) if env_runs else None
    rpath = Path(env_rules) if env_rules else None
    if db_path and db_path != ":memory:":
        p = Path(db_path).resolve()
        tmp_root = Path(tempfile.gettempdir()).resolve()
        if p.parent != tmp_root:
            rdir = rdir or (p.parent / "runs")
            rpath = rpath or (p.parent / "learned_rules.json")
    return rdir, rpath


class CoreBridge:
    def __init__(self, hub, runs_dir: str | Path | None = None, rules_path: str | Path | None = None):
        # The hub owns the database, the clock, the audit log and the MQTT publish function. hub.publish is looked
        # up on every send because the practice hub swaps it after the Hub is built.
        self.hub = hub
        self.lock = threading.Lock()
        self.request_timeout_s = REQUEST_TIMEOUT_S
        self.tier2_policy = None
        default_runs, default_rules = _default_data_paths(getattr(hub, "db_path", None))
        self.runs_dir: Path | None = Path(runs_dir) if runs_dir is not None else default_runs
        self.rules_path: Path | None = Path(rules_path) if rules_path is not None else default_rules
        self._learned_rules: list[dict] = []
        self._run_seq = 0
        self.pis = {
            p: {
                "telemetry": None,
                "rx": None,
                "events": collections.deque(maxlen=EVENTS_KEEP),
                "frame": None,
                "frame_ts": None,
                "pending": None,
                "synced": False,
                "history": collections.deque(maxlen=HISTORY_MAX_ROWS),
                "run": None,
                "run_rows": collections.deque(maxlen=RUN_BUFFER_MAX),
                "tier2_enabled": False,
                "tier2_held": False,
                "tier2_last_eval": None,
                "tier2_last_change": {},
                "tier2_streak": {},
                "tier2_last_action": None,
                "safety": SafetyCheck(),
                "ruleset": RuleSet([]),
            }
            for p in C.FRED_MACHINES
        }
        self.desired: dict[str, dict | None] = {p: None for p in C.FRED_MACHINES}
        self.mode: str | None = None          # fleet-wide mode last set from the page (None: never set)
        # seq starts from the clock (ms) so it keeps rising across hub restarts without writing it to disk.
        self.seq = {p: int(hub.clock() * 1000) for p in C.FRED_MACHINES}
        self.waiters: dict[str, dict] = {}
        with hub.db_lock:
            hub.db.execute("CREATE TABLE IF NOT EXISTS core_desired(pi TEXT PRIMARY KEY, data TEXT)")
            rows = hub.db.execute("SELECT pi, data FROM core_desired").fetchall()
            hub.db.commit()
        for pi, data in rows:
            try:
                d = json.loads(data)
            except ValueError:
                continue
            if pi == MODE_KEY:
                self.mode = d.get("mode") if d.get("mode") in api.MODES else None
            elif pi in self.desired and self._complete(d):
                self.desired[pi] = d
        self._load_learned_rules()

    # ------------------------------------------------------------ data dirs & learned rules
    def set_data_dir(self, data_dir: str | Path) -> None:
        """Point run CSV logging and learned_rules.json at a specific directory."""
        base = Path(data_dir)
        with self.lock:
            self.runs_dir = base / "runs"
            self.rules_path = base / "learned_rules.json"
        self._load_learned_rules()

    def _load_learned_rules(self) -> None:
        path = self.rules_path
        if path is None or not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("could not read learned_rules.json at %s", path)
            return
        items = raw.get("rules") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return
        loaded = []
        for obj in items:
            clean, err = validate_rule(obj)
            if clean is not None:
                loaded.append(clean)
            else:
                log.warning("skipping invalid learned rule: %s", err)
        with self.lock:
            self._learned_rules = loaded
            self._rebuild_rulesets_locked()

    def _save_learned_rules_locked(self) -> None:
        path = self.rules_path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"rules": self._learned_rules}, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def _rebuild_rulesets_locked(self) -> None:
        for s in self.pis.values():
            s["ruleset"] = RuleSet(self._learned_rules)

    def list_learned_rules(self) -> list[dict]:
        with self.lock:
            return [dict(r, when_all=[dict(c) for c in r["when_all"]]) for r in self._learned_rules]

    def add_learned_rule(self, rule: dict) -> dict:
        clean, err = validate_rule(rule)
        if err is not None:
            return {"ok": False, "error": err}
        with self.lock:
            self._learned_rules = [r for r in self._learned_rules if r["id"] != clean["id"]]
            self._learned_rules.append(clean)
            self._rebuild_rulesets_locked()
            self._save_learned_rules_locked()
        return {"ok": True, "rule": clean}

    def remove_learned_rule(self, me: dict, rule_id: str) -> dict:
        if me["role"] not in C.OPS:
            self.hub._audit(me, C.HUB, "core_rule_remove", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not remove learned rules."}
        rid = str(rule_id or "").strip()
        with self.lock:
            before = len(self._learned_rules)
            self._learned_rules = [r for r in self._learned_rules if r["id"] != rid]
            if len(self._learned_rules) == before:
                return {"ok": False, "error": f"Unknown rule '{rid}'."}
            self._rebuild_rulesets_locked()
            self._save_learned_rules_locked()
        self.hub._audit(me, C.HUB, "core_rule_remove", True, rid)
        return {"ok": True, "id": rid, "count": len(self._learned_rules)}

    def set_tier2_policy(self, policy) -> None:
        with self.lock:
            self.tier2_policy = policy

    def set_tier2_enabled(self, me: dict, pi: str, enabled: bool) -> dict:
        if pi not in self.pis:
            return {"ok": False, "error": "Not a FrED machine."}
        if me["role"] not in CORE_CONTROL_ROLES:
            self.hub._audit(me, pi, "core_tier2", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not toggle Tier 2."}
        flag = bool(enabled)
        with self.lock:
            s = self.pis[pi]
            s["tier2_enabled"] = flag
            s["tier2_held"] = False
            s["tier2_last_eval"] = None
            s["tier2_streak"] = {}
        self.hub._audit(me, pi, "core_tier2", True, "enabled" if flag else "disabled")
        return {"ok": True, "pi": pi, "tier2_enabled": flag}

    # ------------------------------------------------------------ run CSV logger
    def _open_run_locked(self, pi: str, now: float, run_id: str | None = None, manual: bool = False) -> Path | None:
        s = self.pis[pi]
        if s["run"] is not None:
            return s["run"]["path"]
        s["run_rows"].clear()
        s["safety"] = SafetyCheck()
        s["ruleset"] = RuleSet(self._learned_rules)
        s["tier2_held"] = False
        s["tier2_last_eval"] = None
        s["tier2_last_change"] = {}
        s["tier2_streak"] = {}
        if self.runs_dir is None:
            s["run"] = {"id": run_id or f"{pi}_mem", "path": None, "fh": None, "writer": None,
                        "start_ts": now, "rows": 0, "pending_events": [], "manual": manual}
            return None
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._run_seq += 1
        stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime(now))
        rid = run_id or f"{pi}_{stamp}_{self._run_seq:03d}"
        path = self.runs_dir / f"{rid}.csv"
        fh = open(path, "w", newline="", encoding="utf-8")
        writer = csv.DictWriter(fh, fieldnames=RUN_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        fh.flush()
        s["run"] = {"id": rid, "path": path, "fh": fh, "writer": writer,
                    "start_ts": now, "rows": 0, "pending_events": [], "manual": manual}
        return path

    def _close_run_locked(self, pi: str) -> Path | None:
        s = self.pis[pi]
        run = s["run"]
        if run is None:
            return None
        path = run["path"]
        fh = run.get("fh")
        if fh is not None:
            try:
                fh.flush()
                fh.close()
            except OSError:
                pass
        s["run"] = None
        s["tier2_held"] = False
        s["tier2_last_eval"] = None
        s["tier2_streak"] = {}
        return path

    def start_run(self, pi: str, run_id: str | None = None) -> Path | None:
        """Manually start a 2 Hz CSV run log for `pi`."""
        if pi not in self.pis:
            return None
        with self.lock:
            return self._open_run_locked(pi, self.hub.clock(), run_id=run_id, manual=True)

    def archive_run(self, pi: str) -> Path | None:
        """Close and archive any active run log for `pi`."""
        if pi not in self.pis:
            return None
        with self.lock:
            return self._close_run_locked(pi)

    def close(self) -> None:
        """Close any open CSV run handles cleanly."""
        with self.lock:
            for pi in self.pis:
                self._close_run_locked(pi)

    def recent_run_summaries(self, max_runs: int = 4) -> list[dict]:
        """Return compact physics summaries of the newest run CSVs in `runs_dir`."""
        return _recent_run_summaries(self.runs_dir, max_runs=max_runs)

    def replay_corpus(self, max_files: int = 20) -> tuple[list[list[dict]], list[dict] | None, float | None, str | None]:
        """Load stored healthy logs + latest incident log from `runs_dir` for rule verification."""
        return _replay_corpus(self.runs_dir, max_files=max_files)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _complete(d) -> bool:
        """A full desired dict: every LIMITS key in range and a known mode."""
        if not isinstance(d, dict) or d.get("mode") not in api.MODES:
            return False
        new, err = validate_setpoints({k: d.get(k) for k in api.LIMITS}, {"mode": d["mode"]})
        return err is None

    def _save(self, key: str, data: dict) -> None:
        with self.hub.db_lock:
            self.hub.db.execute("INSERT OR REPLACE INTO core_desired VALUES (?, ?)", (key, json.dumps(data)))
            self.hub.db.commit()

    def _publish(self, pi: str, kind: str, msg: dict) -> None:
        try:
            self.hub.publish(api.core_topic(pi, kind), json.dumps(msg))
        except Exception:  # noqa: BLE001  a broker problem must not break a page request or the heartbeat
            log.exception("publish %s to %s failed", kind, pi)

    def _in_contact(self, pi: str, now: float) -> bool:
        """Telemetry heard in this hub run, within CONTACT_LOST_S. Call with self.lock held."""
        rx = self.pis[pi]["rx"]
        return rx is not None and now - rx <= CONTACT_LOST_S

    def _send_setpoints(self, pi: str, user: str) -> bool:
        """Publish the full desired values for one Pi. False if the hub doesn't know them yet, or the Pi hasn't
        been heard from in this hub run (or not for CONTACT_LOST_S)."""
        with self.lock:
            d = self.desired.get(pi)
            rx = self.pis[pi]["rx"]
            # No heartbeat to a Pi whose telemetry has stopped for HEARTBEAT_STOP_S: in shared/own its 2 s link
            # cutoff then turns the outputs off, rather than a machine running unseen until CONTACT_LOST_S.
            if (d is None or not self.pis[pi]["synced"] or rx is None
                    or self.hub.clock() - rx > HEARTBEAT_STOP_S):
                return False
            self.seq[pi] += 1
            hint = self._led_hint_locked(pi, self.hub.clock())
            msg = {"seq": self.seq[pi], "ts": self.hub.clock(), "user": user, **d}
            if hint is not None:
                msg["led_hint"] = hint
        self._publish(pi, "setpoints", msg)
        return True

    # ------------------------------------------------------------ Tier 2 copilot evaluation (<1 ms)
    @staticmethod
    def _setting_step_spec(setting: str, step: float, low: float, high: float) -> tuple[str, float, float, float]:
        if setting == "heater_set_c":
            lo, hi = api.LIMITS["temp_c"]
            return "temp_c", step, max(low, lo), min(high, hi)
        if setting == "fan_pct":
            lo, hi = api.LIMITS["fan_pct"]
            return "fan_pct", step, max(low, lo), min(high, hi)
        if setting == "feed_rpm":
            lo, hi = api.LIMITS["extruder_rpm"]
            return "extruder_rpm", step, max(low, lo), min(high, hi)
        if setting == "spool_rpm":
            lo, hi = api.LIMITS["spool_pct"]
            step_pct = round(step * _PLANT.motor_slope, 1)
            pct_lo = max(lo, round(_PLANT.motor_slope * low + _PLANT.motor_intercept, 1))
            pct_hi = min(hi, round(_PLANT.motor_slope * high + _PLANT.motor_intercept, 1))
            return "spool_pct", step_pct, pct_lo, pct_hi
        raise KeyError(setting)

    def _eval_tier2_locked(self, pi: str, now: float) -> tuple[str, str, str, dict | None] | None:
        """Evaluate SafetyCheck -> RuleSet -> optional tier2_policy at 1 Hz. Call with self.lock held."""
        s = self.pis[pi]
        if not s["tier2_enabled"]:
            return None
        last_ev = s["tier2_last_eval"]
        if last_ev is not None and now - last_ev < TIER2_PERIOD_S - 1e-6:
            return None
        s["tier2_last_eval"] = now
        rows = list(s["run_rows"])
        if not rows:
            return None

        # 1. Hard safety invariant: SafetyCheck ALWAYS runs first, even after hold_call.
        try:
            safe_hit = s["safety"](rows)
        except Exception as exc:  # noqa: BLE001  a failing safety check must fail closed to stop
            err_detail = f"safety check error: {type(exc).__name__}: {exc}"
            prev = s.get("tier2_last_action") or {}
            already_reported = (
                s["tier2_held"]
                and prev.get("action") == "stop"
                and prev.get("detail") == err_detail
            )
            s["tier2_held"] = True
            s["tier2_last_action"] = {"ts": now, "action": "stop", "source_tier": "error", "detail": err_detail}
            if already_reported:
                return None
            log.exception("tier2 safety check failed for %s", pi)
            s["events"].appendleft({"ts": now, "kind": "tier2_stop", "detail": err_detail})
            return "stop", "error", err_detail, None

        if safe_hit is not None:
            rule_name, reason = safe_hit
            s["tier2_held"] = True
            detail = f"safety/{rule_name}: {reason}"
            s["tier2_last_action"] = {"ts": now, "action": "stop", "source_tier": "safety", "detail": detail}
            s["events"].appendleft({"ts": now, "kind": "tier2_stop", "detail": detail})
            return "stop", "safety", detail, None

        if s["tier2_held"]:
            return None

        try:
            # 2. Learned rules from Tier 3
            chosen: tuple[str, str, str] | None = None
            learned_hit = s["ruleset"](rows)
            if learned_hit is not None:
                act, rid, reason = learned_hit
                chosen = (act, "learned", f"{rid}: {reason}")
            elif self.tier2_policy is not None:
                # 3. Optional Tier 2 tree / rules policy
                act = self.tier2_policy(rows)
                if act and act != "no_change":
                    chosen = (act, "tree", f"tier2 policy: {act}")

            if chosen is None or chosen[0] == "no_change":
                return None

            act, source_tier, detail = chosen
            if act == "stop":
                s["tier2_held"] = True
                s["tier2_last_action"] = {"ts": now, "action": "stop", "source_tier": source_tier, "detail": detail}
                s["events"].appendleft({"ts": now, "kind": "tier2_stop", "detail": detail})
                return "stop", source_tier, detail, None

            if act == "hold_call":
                s["tier2_held"] = True
                s["tier2_last_action"] = {"ts": now, "action": "hold_call", "source_tier": source_tier, "detail": detail}
                s["events"].appendleft({"ts": now, "kind": "tier2_call", "detail": detail})
                return "hold_call", source_tier, detail, None

            spec = ACTIONS.get(act)
            if spec is None:
                return None
            if now - s["tier2_last_change"].get(spec.setting, -1e9) < spec.wait:
                return None

            # 3-correction cap in one direction -> escalate to hold_call
            direction = 1 if spec.step > 0 else -1
            prev_dir, prev_cnt = s["tier2_streak"].get(spec.setting, (0, 0))
            if prev_dir == direction and prev_cnt >= MAX_DIRECTION_STEPS:
                s["tier2_held"] = True
                cap_detail = f"3-correction cap reached for {spec.setting}; calling operator ({detail})"
                s["tier2_last_action"] = {"ts": now, "action": "hold_call", "source_tier": source_tier, "detail": cap_detail}
                s["events"].appendleft({"ts": now, "kind": "tier2_call", "detail": cap_detail})
                return "hold_call", source_tier, cap_detail, None

            d = self.desired.get(pi)
            if d is None:
                return None
            core_key, step_val, lo, hi = self._setting_step_spec(spec.setting, spec.step, spec.low, spec.high)
            cur_val = float(d[core_key])
            new_val = round(cur_val + step_val, 3)
            if not (lo <= new_val <= hi):
                s["tier2_held"] = True
                lim_detail = f"{core_key} limit ({lo:g}–{hi:g}) reached; calling operator ({detail})"
                s["tier2_last_action"] = {"ts": now, "action": "hold_call", "source_tier": source_tier, "detail": lim_detail}
                s["events"].appendleft({"ts": now, "kind": "tier2_call", "detail": lim_detail})
                return "hold_call", source_tier, lim_detail, None

            new_desired = {**d, core_key: new_val}
            self.desired[pi] = new_desired
            s["tier2_last_change"][spec.setting] = now
            s["tier2_streak"][spec.setting] = (direction, prev_cnt + 1 if prev_dir == direction else 1)
            act_detail = f"{detail} ({core_key} {cur_val:g} -> {new_val:g})"
            s["tier2_last_action"] = {"ts": now, "action": act, "source_tier": source_tier, "detail": act_detail}
            s["events"].appendleft({"ts": now, "kind": "tier2_action", "detail": act_detail})
            return act, source_tier, act_detail, dict(new_desired)
        except Exception as exc:  # noqa: BLE001  fail closed; never abort telemetry/CSV logging
            log.exception("tier2 evaluation failed for %s", pi)
            s["tier2_held"] = True
            err_detail = f"tier2 evaluation error: {type(exc).__name__}: {exc}"
            s["tier2_last_action"] = {"ts": now, "action": "hold_call", "source_tier": "error", "detail": err_detail}
            s["events"].appendleft({"ts": now, "kind": "tier2_call", "detail": err_detail})
            return "hold_call", "error", err_detail, None

    # ------------------------------------------------------------ MQTT in
    def on_mqtt(self, pi: str, kind: str, payload: bytes) -> None:
        """fred/<pi>/core/<kind>. The hub also hears its own setpoints, request and diameter messages: ignored."""
        if pi not in self.pis or kind not in ("telemetry", "event", "reply", "frame"):
            return
        now = self.hub.clock()
        if kind == "frame":
            with self.lock:
                self.pis[pi]["frame"] = bytes(payload)
                self.pis[pi]["frame_ts"] = now
            return
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if kind == "telemetry":
            self._on_telemetry(pi, msg, now)
        elif kind == "event":
            with self.lock:
                # Hub clock, so ages on the page never depend on the Pi's clock (the last-will event has no ts).
                ev_kind = str(msg.get("kind") or "error")
                ev_detail = str(msg.get("detail") or "")
                self.pis[pi]["events"].appendleft({"ts": now, "kind": ev_kind, "detail": ev_detail})
                run = self.pis[pi]["run"]
                if run is not None:
                    run["pending_events"].append(f"{ev_kind}:{ev_detail}"[:120])
        elif kind == "reply":
            with self.lock:
                w = self.waiters.get(msg.get("id"))
            if w:
                w["reply"] = msg
                w["event"].set()

    def _on_telemetry(self, pi: str, t: dict, now: float) -> None:
        sp = t.get("setpoints") if isinstance(t.get("setpoints"), dict) else {}
        state, mode = t.get("state"), t.get("mode")
        cand = {k: sp.get(k) for k in api.LIMITS}
        cand["mode"] = mode
        core_vals = {**{k: float(cand[k]) for k in api.LIMITS}, "mode": mode} if self._complete(cand) else None
        audit = None            # (action, detail) to write after the lock
        save = send = False
        tier2_out = None        # (act, source_tier, detail, new_desired)
        with self.lock:
            s = self.pis[pi]
            if not self._in_contact(pi, now):
                s["synced"] = False          # first telemetry in this run, or back after CONTACT_LOST_S
            s["telemetry"], s["rx"] = t, now
            s["history"].append((now, _num(t.get("temp_c")), _num(t.get("temp_filtered_c")),
                                 _num(sp.get("temp_c")), _num(t.get("heater_pct")),
                                 _num(t.get("diameter_mm")), _num(t.get("spool_rpm")), _num(t.get("spool_ma"))))
            while s["history"] and s["history"][0][0] < now - HISTORY_KEEP_S:
                s["history"].popleft()
            d = self.desired[pi]
            if not s["synced"]:
                # First contact. Never push defaults or old saved values onto a core that may be running.
                if d is None:
                    if core_vals:
                        self.desired[pi] = core_vals
                        audit = ("core_adopt", f"took fred-core's settings: mode {mode}, {core_vals['temp_c']:g} °C")
                elif state in SAFE_FOR_MODE:
                    s["synced"] = True       # idle or tripped: the saved values go out now
                    log.info("%s is %s: sending the saved settings", pi, state)
                elif core_vals:
                    self.desired[pi] = core_vals
                    audit = ("core_adopt", f"{pi} is {state}: saved settings (mode {d['mode']}, {d['temp_c']:g} °C) "
                                           f"replaced by the machine's own (mode {mode}, {core_vals['temp_c']:g} °C)")
                # else: running or unknown state and its values incomplete -> send nothing until they are known
                if audit:
                    s["synced"] = save = True
                send = s["synced"]
            elif d and state in ("running", "armed") and mode in api.MODES and mode != d["mode"]:
                # A mode change didn't reach this core before it started: keep the core's mode, because a running
                # core rejects a whole setpoints message that changes the mode.
                self.desired[pi] = {**d, "mode": mode}
                save = True
                audit = ("core_mode_kept", f"{pi} is {state} in mode {mode}; the change to {d['mode']} was dropped")
            new = dict(self.desired[pi]) if save else None

            # 2 Hz CSV run logger + opt-in Tier 2 evaluation
            if state == "running" or (s["run"] is not None and s["run"].get("manual")):
                if s["run"] is None:
                    self._open_run_locked(pi, now, manual=False)
                run = s["run"]
                t_s = round(max(0.0, now - run["start_ts"]), 2)
                tc = _num(t.get("temp_c"))
                h_set = _num(sp.get("temp_c"))
                if h_set is None and self.desired[pi]:
                    h_set = float(self.desired[pi]["temp_c"])
                h_duty = _num(t.get("heater_pct"))
                feed = _num(t.get("extruder_rpm"))
                sp_pct = _num(t.get("spool_pct"))
                sp_set_pct = _num(sp.get("spool_pct"))
                sp_set_rpm = _num(sp.get("spool_set_rpm"))
                if sp_set_rpm is None:
                    sp_set_rpm = _spool_pct_to_rpm(sp_set_pct if sp_set_pct is not None else sp_pct)
                sp_rpm = _num(t.get("spool_rpm"))
                fan = _num(t.get("fan_pct"))
                diam = _num(t.get("diameter_mm"))
                target = _num(sp.get("target_diam_mm"))
                if target is None and self.desired[pi]:
                    target = float(self.desired[pi]["target_diam_mm"])
                row_mem = {
                    "t_s": t_s,
                    "wall_ts": round(now, 3),
                    "temp_c": 0.0 if tc is None else tc,
                    "temp2_c": 0.0 if tc is None else tc,
                    "heater_set_c": api.DEFAULTS["temp_c"] if h_set is None else h_set,
                    "heater_duty": 0.0 if h_duty is None else h_duty,
                    "feed_rpm": 0.0 if feed is None else feed,
                    "spool_set_rpm": sp_set_rpm,
                    "spool_rpm": 0.0 if sp_rpm is None else sp_rpm,
                    "spool_duty": 0.0 if sp_pct is None else sp_pct, "spool_ma": _num(t.get("spool_ma")),
                    "fan_pct": 0.0 if fan is None else fan,
                    "diameter_mm": diam,
                    "target_mm": api.DEFAULTS["target_diam_mm"] if target is None else target,
                }
                s["run_rows"].append(row_mem)
                if state == "running":
                    tier2_out = self._eval_tier2_locked(pi, now)
                ev_str = "; ".join(run["pending_events"])
                run["pending_events"].clear()
                act_str = tier2_out[0] if tier2_out else ""
                tier_str = tier2_out[1] if tier2_out else ""
                if run["writer"] is not None:
                    csv_row = {
                        "t_s": t_s,
                        "wall_ts": round(now, 3),
                        "temp_c": "" if tc is None else round(tc, 2),
                        "heater_set_c": "" if h_set is None else round(h_set, 1),
                        "heater_duty": "" if h_duty is None else round(h_duty, 2),
                        "feed_rpm": "" if feed is None else round(feed, 3),
                        "spool_set_rpm": round(sp_set_rpm, 2),
                        "spool_rpm": "" if sp_rpm is None else round(sp_rpm, 2),
                        "spool_duty": "" if sp_pct is None else round(sp_pct, 1), "spool_ma": row_mem["spool_ma"],
                        "fan_pct": "" if fan is None else round(fan, 1),
                        "diameter_mm": "" if diam is None else round(diam, 4),
                        "target_mm": "" if target is None else round(target, 4),
                        "event": ev_str,
                        "action": act_str,
                        "source_tier": tier_str,
                    }
                    run["writer"].writerow(csv_row)
                    run["fh"].flush()
                run["rows"] += 1
            elif s["run"] is not None:
                self._close_run_locked(pi)

        if save:
            self._save(pi, new)
        if audit:
            log.info("%s: %s", pi, audit[1])
            self.hub._audit({"user": "hub", "role": "admin"}, pi, audit[0], True, audit[1])
        if send:
            self._send_setpoints(pi, "hub")      # at once: a linked core times out after LINK_TIMEOUT_S

        if tier2_out is not None:
            act, source_tier, detail, new_desired = tier2_out
            actor = {"user": f"tier2:{source_tier}", "role": "admin"}
            if act == "stop":
                if hasattr(self.hub, "party_mode"):
                    self.hub.party_mode = False
                self._publish(pi, "request", {
                    "id": uuid.uuid4().hex, "ts": now,
                    "user": actor["user"], "role": "admin", "action": "stop",
                })
                self.hub._audit(actor, pi, "tier2_stop", True, detail)
            elif act == "hold_call":
                self.hub._audit(actor, pi, "tier2_call", True, detail)
            elif new_desired is not None:
                self._save(pi, new_desired)
                self._send_setpoints(pi, actor["user"])
                self.hub._audit(actor, pi, "tier2_action", True, detail)

    # ------------------------------------------------------------ heartbeat
    def beat(self) -> None:
        """One heartbeat: the full desired values to every FrED whose values the hub knows."""
        for pi in C.FRED_MACHINES:
            self._send_setpoints(pi, "hub")

    def run_heartbeat(self, stop: threading.Event | None = None, connected=None) -> None:
        """Thread body: beat() every SETPOINT_PERIOD_S until `stop` is set. `connected()` False skips a beat, so a
        broker outage doesn't queue a pile of old setpoints."""
        stop = stop or threading.Event()
        while not stop.wait(api.SETPOINT_PERIOD_S):
            if connected is None or connected():
                try:
                    self.beat()
                except Exception:  # noqa: BLE001  the heartbeat must keep going
                    log.exception("heartbeat failed")

    def reading(self, pi: str) -> dict | None:
        """fred-core's temperature for the Machines screens: while it runs, the fleet agent can't read the sensor."""
        s = self.pis.get(pi) or {}
        t, rx = s.get("telemetry") or {}, s.get("rx")
        ok = rx is not None and self.hub.clock() - rx <= STALE_S and t.get("temp_c") is not None
        return {"temp_c": t["temp_c"], "volts": t.get("volts"), "ts": t.get("ts"), "core": True} if ok else None

    # ------------------------------------------------------------ views
    def view(self) -> dict:
        now = self.hub.clock()
        with self.lock:
            out = {}
            for pi, s in self.pis.items():
                age = None if s["rx"] is None else now - s["rx"]
                d = self.desired[pi]
                p = s["pending"]
                out[pi] = {
                    "telemetry": s["telemetry"],
                    "age_s": None if age is None else round(age, 1),
                    "stale": age is None or age > STALE_S,
                    "desired": dict(d) if d else None,
                    "events": list(s["events"]),
                    "frame_ts": s["frame_ts"],
                    "pending": dict(p) if p else None,
                    "tier2_enabled": s["tier2_enabled"],
                    "tier2_held": s["tier2_held"],
                    "tier2_last_action": dict(s["tier2_last_action"]) if s["tier2_last_action"] else None,
                    "led_mode": self._led_mode_locked(pi, now),
                }
            return {
                "mode": self._fleet_mode(),
                "pis": out,
                "learned_rules_count": len(self._learned_rules),
                "learned_rules": [dict(r, when_all=[dict(c) for c in r["when_all"]]) for r in self._learned_rules],
            }


    def _led_hint_locked(self, pi: str, now: float) -> str | None:
        """Derive a hub-side status LED hint for `pi` (fault/diagnosed > tier2 > party). The strips show hardware;
        what the model is doing has its own line at the top of the screens."""
        s = self.pis[pi]
        act = s.get("tier2_last_action")
        if act and isinstance(act.get("ts"), (int, float)) and now - act["ts"] < 15.0:
            if act.get("action") in ("stop", "hold_call"):
                return "fault"
            return "tier2_action"
        tier3 = getattr(self.hub, "tier3", None)
        latest = None
        if tier3 is not None:
            t3_lock = getattr(tier3, "lock", None)
            if t3_lock is not None:
                with t3_lock:
                    runs = getattr(tier3, "runs", None) or []
                    latest = dict(runs[-1]) if runs else None
            else:
                runs = getattr(tier3, "runs", None) or []
                latest = dict(runs[-1]) if runs else None
        if isinstance(latest, dict):
            st = latest.get("status")
            fin = latest.get("finished")
            if st == "done" and isinstance(fin, (int, float)) and now - fin < 60.0:
                summary = latest.get("summary") or {}
                scope = str(summary.get("scope") or "").lower()
                items = latest.get("items") or []
                item_pis = {it.get("pi") for it in items if isinstance(it, dict) and it.get("pi")}
                if scope == "fleet" or pi in item_pis or "all" in item_pis:
                    return "diagnosed"
        if getattr(self.hub, "party_mode", False):
            return "party"
        return None

    def _led_mode_locked(self, pi: str, now: float) -> str:
        """Resolved LED mode for UI mirror (matches physical NeoPixel priority)."""
        s = self.pis[pi]
        t = s.get("telemetry") or {}
        sp = t.get("setpoints") or self.desired.get(pi) or {}
        age = None if s["rx"] is None else now - s["rx"]
        hint = self._led_hint_locked(pi, now)
        return status_leds.choose_led_mode(
            t.get("state") if t else "idle",
            trip=t.get("trip"),
            spool_warning=bool(t.get("spool_warning") and not t.get("spool_seen")),
            link_lost=bool(age is not None and age > STALE_S and t.get("state") == "running"),
            temp_c=t.get("temp_filtered_c") if t.get("temp_filtered_c") is not None else t.get("temp_c"),
            setpoint_c=sp.get("temp_c") if (t.get("parts") or {"heater": 1}).get("heater") else None,   # off: not "heating"
            diam_mm=t.get("diameter_mm"),
            target_diam_mm=sp.get("target_diam_mm"),
            hint=hint,
            party=bool(getattr(self.hub, "party_mode", False)),
        )

    def _fleet_mode(self) -> str:
        """The mode last set from the page; before that, the mode most of the known machines are in."""
        if self.mode:
            return self.mode
        modes = [d["mode"] for d in self.desired.values() if d]
        if not modes:
            return api.MODES[0]
        return max(api.MODES, key=modes.count)

    def history(self, pi: str, minutes) -> dict:
        try:
            minutes = float(minutes)
        except (TypeError, ValueError):
            minutes = 10.0
        if not math.isfinite(minutes) or minutes <= 0:
            minutes = 10.0
        since = self.hub.clock() - min(minutes, 60.0) * 60
        with self.lock:
            rows = [r for r in self.pis[pi]["history"] if r[0] >= since] if pi in self.pis else []
        step = max(1, math.ceil(len(rows) / HISTORY_MAX_POINTS))
        rows = rows[::step]
        return {f: [r[i] for r in rows] for i, f in enumerate(HISTORY_FIELDS)}

    def frame(self, pi: str) -> bytes | None:
        with self.lock:
            return self.pis[pi]["frame"] if pi in self.pis else None

    # ------------------------------------------------------------ actions from the page
    def set_setpoints(self, me: dict, pi: str, changes) -> dict:
        if pi not in self.pis:
            return {"ok": False, "error": "Not a FrED machine."}
        if me["role"] not in CORE_CONTROL_ROLES:
            self.hub._audit(me, pi, "core_setpoints", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not change settings."}
        if not isinstance(changes, dict) or not changes:
            return {"ok": False, "error": "No changes."}
        unknown = sorted(str(k) for k in changes if k not in api.LIMITS)
        if unknown:
            return {"ok": False, "error": f"Unknown setting: {', '.join(unknown)}"}
        # Check and write under one lock hold, so a set_mode in between can't be undone by writing back an old mode.
        with self.lock:
            cur = self.desired[pi]
            known = cur is not None and self.pis[pi]["synced"] and self._in_contact(pi, self.hub.clock())
            new, err = validate_setpoints(changes, cur) if known else (None, None)
            if known and not err:
                self.desired[pi] = new
        if not known:
            return {"ok": False, "error": f"No contact with fred-core on {pi}, so its current settings aren't known."}
        if err:
            self.hub._audit(me, pi, "core_setpoints", False, err)
            return {"ok": False, "error": err}
        self._save(pi, new)
        self._send_setpoints(pi, me["user"])
        self.hub._audit(me, pi, "core_setpoints", True,
                        ", ".join(f"{k} {cur[k]:g} -> {new[k]:g}" for k in api.LIMITS if k in changes))
        return {"ok": True, "desired": dict(new)}

    def set_mode(self, me: dict, mode) -> dict:
        if me["role"] not in CORE_CONTROL_ROLES:
            self.hub._audit(me, "all", "core_mode", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not change the mode."}
        if mode not in api.MODES:
            return {"ok": False, "error": f"Mode must be one of {', '.join(api.MODES)}."}
        now = self.hub.clock()
        skipped, busy = [], []
        with self.lock:
            # Only while every FrED in contact is idle or tripped. A machine out of contact is safe to skip: on its
            # return the hub hears its state first (see _on_telemetry) before it sends anything.
            for pi in C.FRED_MACHINES:
                s = self.pis[pi]
                if not self._in_contact(pi, now):
                    skipped.append(pi)
                elif now - s["rx"] > STALE_S:
                    busy.append(f"{pi} state unknown (no telemetry for {now - s['rx']:.0f} s)")
                elif (s["telemetry"] or {}).get("state") not in SAFE_FOR_MODE:
                    busy.append(f"{pi} is {(s['telemetry'] or {}).get('state') or 'in an unknown state'}")
                elif self.desired[pi] is None:
                    skipped.append(pi)       # values unknown; never invent them
            if not busy:
                self.mode = mode
                for pi in C.FRED_MACHINES:
                    if self.desired[pi] is not None:
                        self.desired[pi] = {**self.desired[pi], "mode": mode}
                saved = {pi: dict(d) for pi, d in self.desired.items() if d}
        if busy:
            err = "; ".join(busy) + ". The mode changes only while every FrED in contact is idle or tripped."
            self.hub._audit(me, "all", "core_mode", False, f"to {mode}: " + "; ".join(busy))
            return {"ok": False, "error": err}
        self._save(MODE_KEY, {"mode": mode})
        for pi, d in saved.items():
            self._save(pi, d)
            self._send_setpoints(pi, me["user"])
        self.hub._audit(me, "all", "core_mode", True,
                        f"mode {mode}" + (f"; not yet in contact: {', '.join(skipped)}" if skipped else ""))
        return {"ok": True, "mode": mode, "skipped": skipped}

    def _stop(self, me: dict, pi: str, w: dict) -> dict:
        """A Stop also takes the fleet agent's path, which kills the stock FrED app and drives the pins low: fred-core
        only knows its own outputs, and on a FrED without it a core request goes nowhere. Only the agent's answer
        counts as stopped."""
        agent = self.hub.act(me, pi, "stop")
        core = w["reply"]
        bad = agent if not agent.get("ok") else core if core and not core.get("ok") else None
        reply = {"ok": bad is None, "state": core.get("state") if core else None}
        if bad is not None:
            err = str(bad.get("error") or "Not confirmed.").strip()
            reply["error"] = err if "12 V" in err else f"{err} Use the 12 V switch."
        self.hub._audit(me, pi, "core_stop", reply["ok"], reply.get("error") or f"state {reply['state']}")
        return reply

    def request(self, me: dict, pi: str, action, limits=None) -> dict:
        if pi not in self.pis or action not in REQUEST_ACTIONS:
            return {"ok": False, "error": "Unknown machine or action."}
        name = "core_" + action
        if action != "stop" and me["role"] not in CORE_CONTROL_ROLES:
            self.hub._audit(me, pi, name, False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not {action.replace('_', ' ')}."}
        if action in api.START_ACTIONS and me["role"] != api.START_ROLE:
            self.hub._audit(me, pi, name, False, "not the host-pi screen")
            return {"ok": False, "error": "Start is on the host-pi touchscreen."}
        if action in api.ON_ACTIONS and me["role"] != api.START_ROLE:
            self.hub._audit(me, pi, name, False, "not the host-pi screen")
            return {"ok": False, "error": "On is on the host-pi touchscreen."}
        extra = {}
        if action == "set_limits":
            if me["role"] != api.START_ROLE:
                self.hub._audit(me, pi, name, False, "not the host-pi screen")
                return {"ok": False, "error": "Safety limits are set on the host-pi touchscreen."}
            if not isinstance(limits, dict) or not limits:
                return {"ok": False, "error": "No changes."}
            extra = {"limits": limits}
        rid = uuid.uuid4().hex
        now = self.hub.clock()
        w = {"event": threading.Event(), "reply": None}
        with self.lock:
            self.waiters[rid] = w
            self.pis[pi]["pending"] = {"action": action, "id": rid, "since": now}
        try:
            self._publish(pi, "request", {"id": rid, "ts": now, "user": me["user"], "role": me["role"],
                                          "action": action, **extra})
            if action == "stop":
                return self._stop(me, pi, w)
            if not w["event"].wait(self.request_timeout_s):
                self.hub._audit(me, pi, name, False, "no reply")
                return {"ok": False, "error": f"No reply from fred-core on {pi}."}
            r = w["reply"]
            reply = {"ok": bool(r.get("ok")), "state": r.get("state")}
            if not reply["ok"]:
                reply["error"] = str(r.get("error") or "Refused.")
            asked = ", ".join(f"{k} {v}" for k, v in extra.get("limits", {}).items())
            self.hub._audit(me, pi, name, reply["ok"], reply.get("error") or asked or f"state {reply['state']}")
            return reply
        finally:
            with self.lock:
                self.waiters.pop(rid, None)
                p = self.pis[pi]["pending"]
                if p and p["id"] == rid:
                    self.pis[pi]["pending"] = None

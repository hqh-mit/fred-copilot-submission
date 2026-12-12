"""Safe JSON rule DSL for Tier 2 learned rules (self-improving loop).

Tier 3 (the 27B model) proposes new detection/action rules in this restricted JSON schema.
Every rule is validated against strict whitelists (metrics, comparison operators, bounded
actions — NO eval, NO arbitrary Python), replayed against stored healthy runs plus the
incident run via `verify_rule()`, and only runs AFTER `sim/safety_rules.py`'s `SafetyCheck`.

Standard library only so it runs identically on host-pi, FrED Pis, and desktop tests.
"""
from __future__ import annotations

import csv
import math
import operator
import re
import statistics
from pathlib import Path

if __package__:
    from .fault_sim import ACTIONS, DT, LOG_EVERY, Plant
    from .safety_rules import ROOM_C, ROW_S, SETTLE_S, SafetyCheck, first_unseen
else:
    from fault_sim import ACTIONS, DT, LOG_EVERY, Plant
    from safety_rules import ROOM_C, ROW_S, SETTLE_S, SafetyCheck, first_unseen

METRICS = (
    "d_ratio_med",
    "d_spread",
    "zero_frac",
    "temp_c_med",
    "temp_err_med",
    "heater_duty_med",
    "duty_gap_c",
    "spool_duty_med",
    "spool_err_med",
    "spool_rpm_med",
    "spool_ma_med",
    "feed_rpm_med",
    "fan_pct_med",
    "frozen_rows",
    "d_slope_mm_min",
)
METRIC_SET = frozenset(METRICS)

OPS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
}

ALLOWED_ACTIONS = tuple(ACTIONS.keys()) + ("no_change",)
ACTION_SET = frozenset(ALLOWED_ACTIONS)

RULE_KEYS = frozenset({"id", "source_run", "window_s", "when_all", "action", "reason"})
COND_KEYS = frozenset({"metric", "op", "value"})
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
MIN_WINDOW_S = 2.0
MAX_WINDOW_S = 300.0
MAX_CONDITIONS = 8
ZERO_MM = 0.05
FROZEN_COLS = ("temp_c", "heater_duty", "diameter_mm", "spool_rpm")
NUMERIC_CSV_COLS = (
    "t_s", "wall_ts", "temp_c", "temp2_c", "ambient_c", "heater_set_c", "heater_duty",
    "feed_rpm", "spool_set_rpm", "spool_rpm", "spool_duty", "spool_ma", "fan_pct", "diameter_mm",
    "target_mm",
)


def _num(val) -> float | None:
    """Parse a finite float (rejecting booleans and NaN/Inf), or None."""
    if isinstance(val, bool) or val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    if isinstance(val, str):
        try:
            f = float(val)
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


def _pct(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolation percentile matching gen_train.pct, q in 0..100."""
    pos = (len(sorted_vals) - 1) * q / 100.0
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def load_csv_log(path: str | Path) -> list[dict]:
    """Read a flat 2 Hz CSV log into numeric row dicts suitable for SafetyCheck and RuleSet."""
    rows: list[dict] = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for raw in csv.DictReader(fh):
            row: dict = {}
            for k, v in raw.items():
                if k in NUMERIC_CSV_COLS:
                    n = _num(v)
                    if n is not None:
                        row[k] = n
                elif k is not None:
                    row[k] = v
            if "t_s" not in row:
                continue
            if "temp_c" in row and "temp2_c" not in row:
                row["temp2_c"] = row["temp_c"]
            rows.append(row)
    return rows


def validate_rule(obj) -> tuple[dict | None, str | None]:
    """Validate and canonicalize a JSON rule dict. Returns (clean_rule, None) or (None, reason)."""
    if not isinstance(obj, dict):
        return None, "rule must be a JSON object"
    extra = sorted(str(k) for k in obj if k not in RULE_KEYS)
    if extra:
        return None, f"unknown rule field(s): {', '.join(extra)}"

    rid = obj.get("id")
    if not isinstance(rid, str) or not ID_RE.fullmatch(rid.strip()):
        return None, "id must be 1-64 characters (letters, digits, _, -, .)"
    rid = rid.strip()

    source_run = obj.get("source_run", "")
    if source_run is None:
        source_run = ""
    if not isinstance(source_run, str):
        return None, "source_run must be a string"
    source_run = source_run.strip()[:80]

    raw_win = obj.get("window_s", 20.0)
    win = _num(raw_win)
    if win is None or not (MIN_WINDOW_S <= win <= MAX_WINDOW_S):
        return None, f"window_s must be a number in {MIN_WINDOW_S:g}–{MAX_WINDOW_S:g} s"

    when_all = obj.get("when_all")
    if not isinstance(when_all, list) or not when_all:
        return None, "when_all must be a non-empty list of conditions"
    if len(when_all) > MAX_CONDITIONS:
        return None, f"when_all has too many conditions (max {MAX_CONDITIONS})"

    clean_conds: list[dict] = []
    for idx, cond in enumerate(when_all):
        if not isinstance(cond, dict):
            return None, f"condition {idx + 1} must be an object"
        cextra = sorted(str(k) for k in cond if k not in COND_KEYS)
        if cextra:
            return None, f"condition {idx + 1} has unknown field(s): {', '.join(cextra)}"
        metric = cond.get("metric")
        op = cond.get("op")
        val = _num(cond.get("value"))
        if metric not in METRIC_SET:
            return None, f"unknown metric {metric!r}"
        if op not in OPS:
            return None, f"unknown operator {op!r}"
        if val is None:
            return None, f"condition value for {metric} must be a finite number"
        clean_conds.append({"metric": metric, "op": op, "value": val})

    action = obj.get("action")
    if not isinstance(action, str) or action not in ACTION_SET:
        return None, f"action {action!r} is not allowed"

    reason = obj.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return None, "reason must be a non-empty plain-words explanation"
    reason = reason.strip()[:300]

    clean = {
        "id": rid,
        "source_run": source_run,
        "window_s": round(win, 2),
        "when_all": clean_conds,
        "action": action,
        "reason": reason,
    }
    return clean, None


def _step_heater_model(rows: list[dict], plant: Plant, model_c: float | None = None, start: int = 0) -> float | None:
    """Integrate the SafetyCheck heater model from `start` through the end of `rows`."""
    p = plant
    mc = model_c
    for r in rows[start:]:
        tc = _num(r.get("temp_c"))
        duty = _num(r.get("heater_duty"))
        if tc is None:
            continue
        if mc is None:
            mc = tc
        if duty is None:
            duty = 0.0
        x = mc - ROOM_C
        mc += ROW_S / p.heater_tau * (p.heater_gain * duty - x * (1.0 + p.heater_loss_b * x / 100.0))
        mc += ROW_S / SETTLE_S * (tc - mc)
    return mc


def _trailing_frozen(rows: list[dict], limit: int = 120) -> int:
    """Count trailing rows identical to the last row on core sensor columns."""
    if not rows:
        return 0
    tail = rows[-limit:]
    ref = tuple(tail[-1].get(c) for c in FROZEN_COLS)
    count = 0
    for r in reversed(tail):
        if tuple(r.get(c) for c in FROZEN_COLS) == ref:
            count += 1
        else:
            break
    return count


def _linear_slope_per_min(points: list[tuple[float, float]]) -> float | None:
    """Ordinary least-squares slope of (t_s, y) in units per minute."""
    n = len(points)
    if n < 4:
        return None
    t_mean = sum(t for t, _ in points) / n
    y_mean = sum(y for _, y in points) / n
    denom = sum((t - t_mean) ** 2 for t, _ in points)
    if denom <= 1e-9:
        return None
    numer = sum((t - t_mean) * (y - y_mean) for t, y in points)
    return (numer / denom) * 60.0


def compute_metrics(
    rows: list[dict],
    window_s: float = 20.0,
    plant: Plant | None = None,
    model_c: float | None = None,
) -> dict[str, float | None]:
    """Compute all whitelisted sliding-window metrics from flat 2 Hz rows."""
    need = max(2, int(round(window_s / ROW_S)))
    win = rows[-need:]
    if not win:
        return {m: None for m in METRICS}

    p = plant or Plant()
    if model_c is None:
        model_c = _step_heater_model(rows, p)

    targets = [v for r in win if (v := _num(r.get("target_mm"))) is not None and v > 0]
    target = targets[-1] if targets else None

    d_present = [v for r in win if (v := _num(r.get("diameter_mm"))) is not None]
    good_d = sorted(v for v in d_present if v > ZERO_MM)
    enough_d = len(good_d) >= min(4, len(win))

    d_ratio_med = (statistics.median(good_d) / target) if (enough_d and target) else None
    d_spread = ((_pct(good_d, 95) - _pct(good_d, 5)) / target) if (len(good_d) >= 4 and target) else None
    zero_frac = (sum(1 for v in d_present if v <= ZERO_MM) / len(d_present)) if d_present else None

    temps = [v for r in win if (v := _num(r.get("temp_c"))) is not None]
    temp_c_med = statistics.median(temps) if temps else None

    temp_errs = [
        tc - sp
        for r in win
        if (tc := _num(r.get("temp_c"))) is not None and (sp := _num(r.get("heater_set_c"))) is not None
    ]
    temp_err_med = statistics.median(temp_errs) if temp_errs else None

    duties = [v for r in win if (v := _num(r.get("heater_duty"))) is not None]
    heater_duty_med = statistics.median(duties) if duties else None

    duty_gap_c = (model_c - temp_c_med) if (model_c is not None and temp_c_med is not None) else None

    sp_duties = [v for r in win if (v := _num(r.get("spool_duty"))) is not None]
    spool_duty_med = statistics.median(sp_duties) if sp_duties else None

    sp_errs = [
        rpm - sp
        for r in win
        if (rpm := _num(r.get("spool_rpm"))) is not None and (sp := _num(r.get("spool_set_rpm"))) is not None
    ]
    spool_err_med = statistics.median(sp_errs) if sp_errs else None

    sp_rpms = [v for r in win if (v := _num(r.get("spool_rpm"))) is not None]
    spool_rpm_med = statistics.median(sp_rpms) if sp_rpms else None

    sp_mas = [v for r in win if (v := _num(r.get("spool_ma"))) is not None]
    spool_ma_med = statistics.median(sp_mas) if sp_mas else None

    feeds = [v for r in win if (v := _num(r.get("feed_rpm"))) is not None]
    feed_rpm_med = statistics.median(feeds) if feeds else None

    fans = [v for r in win if (v := _num(r.get("fan_pct"))) is not None]
    fan_pct_med = statistics.median(fans) if fans else None

    frozen_rows = float(_trailing_frozen(rows, limit=max(len(win), 60)))

    d_pts = [
        (t, d)
        for r in win
        if (t := _num(r.get("t_s"))) is not None
        and (d := _num(r.get("diameter_mm"))) is not None
        and d > ZERO_MM
    ]
    d_slope_mm_min = _linear_slope_per_min(d_pts)

    return {
        "d_ratio_med": d_ratio_med,
        "d_spread": d_spread,
        "zero_frac": zero_frac,
        "temp_c_med": temp_c_med,
        "temp_err_med": temp_err_med,
        "heater_duty_med": heater_duty_med,
        "duty_gap_c": duty_gap_c,
        "spool_duty_med": spool_duty_med,
        "spool_err_med": spool_err_med,
        "spool_rpm_med": spool_rpm_med,
        "spool_ma_med": spool_ma_med,
        "feed_rpm_med": feed_rpm_med,
        "fan_pct_med": fan_pct_med,
        "frozen_rows": frozen_rows,
        "d_slope_mm_min": d_slope_mm_min,
    }


def _matches(rule: dict, metrics: dict[str, float | None]) -> bool:
    for cond in rule["when_all"]:
        val = metrics.get(cond["metric"])
        if val is None or not OPS[cond["op"]](val, cond["value"]):
            return False
    return True


class RuleSet:
    """Callable policy over validated JSON rules. Returns (action, rule_id, reason) or None."""

    def __init__(self, rules: list[dict], plant: Plant | None = None):
        self.plant = plant or Plant()
        self.rules: list[dict] = []
        for r in rules:
            clean, err = validate_rule(r)
            if err is not None:
                raise ValueError(f"invalid rule: {err}")
            self.rules.append(clean)
        self._last = None
        self._model_c: float | None = None

    def _update_model(self, rows: list[dict]) -> float | None:
        start = first_unseen(rows, self._last)
        if start == 0:
            self._model_c = None
        if len(rows) > start:
            self._model_c = _step_heater_model(rows, self.plant, self._model_c, start=start)
        self._last = rows[-1] if rows else None
        return self._model_c

    def __call__(self, rows: list[dict]) -> tuple[str, str, str] | None:
        if not self.rules or not rows:
            return None
        model_c = self._update_model(rows)
        cache: dict[float, dict[str, float | None]] = {}
        n = len(rows)
        for rule in self.rules:
            ws = rule["window_s"]
            need = max(2, int(round(ws / ROW_S)))
            if n < need:
                continue
            metrics = cache.get(ws)
            if metrics is None:
                metrics = compute_metrics(rows, window_s=ws, plant=self.plant, model_c=model_c)
                cache[ws] = metrics
            if _matches(rule, metrics):
                return rule["action"], rule["id"], rule["reason"]
        return None


def _coerce_log(log_or_path) -> list[dict]:
    if isinstance(log_or_path, (str, Path)):
        return load_csv_log(log_or_path)
    return list(log_or_path)


def _replay_rule(rule: dict, rows: list[dict], step_rows: int = 2) -> list[tuple[float, str]]:
    """Replay a single validated rule at 1 Hz (every 2 rows) and return [(t_s, action), ...]."""
    rs = RuleSet([rule])
    hits: list[tuple[float, str]] = []
    need = max(2, int(round(rule["window_s"] / ROW_S)))
    buf: list[dict] = []
    idx = 0
    total = len(rows)
    for end in range(need, total + 1, step_rows):
        buf.extend(rows[idx:end])
        idx = end
        hit = rs(buf)
        if hit is not None and hit[0] != "no_change":
            t_s = _num(buf[-1].get("t_s"))
            hits.append((0.0 if t_s is None else t_s, hit[0]))
    return hits


def verify_rule(
    rule: dict,
    healthy_logs: list,
    incident_log=None,
    fault_onset_s: float | None = None,
    expected_action: str | None = None,
) -> dict:
    """Replay-verify a proposed rule against healthy logs and an optional incident log.

    Pass requirement:
    - Rule must be valid.
    - `healthy_false_alarms` must be 0 across all `healthy_logs`.
    - If `incident_log` is provided, the rule must catch the incident (matching `expected_action`
      if specified) without firing before `fault_onset_s`.
    """
    clean, err = validate_rule(rule)
    if err is not None:
        return {
            "passed": False,
            "healthy_total": len(healthy_logs),
            "healthy_false_alarms": 0,
            "incident_caught": None if incident_log is None else False,
            "incident_delay_s": None,
            "incident_action": None,
            "incident_early_alarm": False,
            "badge": f"FAIL · invalid rule ({err})",
        }

    healthy_total = len(healthy_logs)
    healthy_false_alarms = 0
    for hlog in healthy_logs:
        rows = _coerce_log(hlog)
        if _replay_rule(clean, rows):
            healthy_false_alarms += 1

    incident_caught: bool | None = None
    incident_delay_s: float | None = None
    incident_action: str | None = None
    incident_early_alarm = False

    if incident_log is not None:
        inc_rows = _coerce_log(incident_log)
        hits = _replay_rule(clean, inc_rows)
        if fault_onset_s is not None:
            early = [h for h in hits if h[0] < fault_onset_s]
            after = [h for h in hits if h[0] >= fault_onset_s]
            incident_early_alarm = bool(early)
            if after:
                t_hit, act = after[0]
                incident_action = act
                incident_delay_s = round(t_hit - fault_onset_s, 1)
                incident_caught = (expected_action is None) or (act == expected_action)
            else:
                incident_caught = False
        else:
            if hits:
                t0 = _num(inc_rows[0].get("t_s")) or 0.0
                t_hit, act = hits[0]
                incident_action = act
                incident_delay_s = round(t_hit - t0, 1)
                incident_caught = (expected_action is None) or (act == expected_action)
            else:
                incident_caught = False

    passed = healthy_false_alarms == 0 and (
        incident_log is None or (incident_caught is True and not incident_early_alarm)
    )

    parts = ["PASS" if passed else "FAIL", f"{healthy_false_alarms}/{healthy_total} false alarms"]
    if incident_log is not None:
        if incident_early_alarm:
            parts.append("early alarm before onset")
        elif incident_caught:
            delay_txt = f"{incident_delay_s:g} s" if incident_delay_s is not None else "0 s"
            parts.append(f"catches incident in {delay_txt}")
        elif incident_action and expected_action and incident_action != expected_action:
            parts.append(f"wrong action {incident_action} (expected {expected_action})")
        else:
            parts.append("missed incident")

    return {
        "passed": passed,
        "healthy_total": healthy_total,
        "healthy_false_alarms": healthy_false_alarms,
        "incident_caught": incident_caught,
        "incident_delay_s": incident_delay_s,
        "incident_action": incident_action,
        "incident_early_alarm": incident_early_alarm,
        "badge": " · ".join(parts),
    }


def tiered_policy(learned_rules: list[dict], tree_policy=None, plant: Plant | None = None):
    """Hard safety invariant policy: SafetyCheck -> RuleSet(learned_rules) -> tree_policy.

    Returns a callable `policy(rows) -> action_str | None` compatible with `fault_sim.simulate()`.
    `SafetyCheck` always runs first and cannot be overridden or suppressed by any learned rule.
    """
    safety = SafetyCheck(plant=plant)
    ruleset = RuleSet(learned_rules, plant=plant)

    def policy(rows: list[dict]) -> str | None:
        policy.last_source = None
        policy.last_detail = None

        hit = safety(rows)
        if hit is not None:
            policy.fired = hit
            policy.last_source = "safety"
            policy.last_detail = hit
            return "stop"

        learned = ruleset(rows)
        if learned is not None:
            act, rid, reason = learned
            policy.last_source = "learned"
            policy.last_detail = (rid, reason)
            return None if act == "no_change" else act

        if tree_policy is not None:
            act = tree_policy(rows)
            if act and act != "no_change":
                policy.last_source = "tree"
                policy.last_detail = (act, "tier2 policy")
                return act
        return None

    policy.fired = None
    policy.last_source = None
    policy.last_detail = None
    policy.safety = safety
    policy.ruleset = ruleset
    return policy

"""Persistent 2 Hz run CSV helpers: schema, physics summaries, and replay corpus loader.

Used by `fleet/hub/core_bridge.py` for 2 Hz run logging, compact run summaries fed to
Tier 3 (`recent_run_summaries`), and loading stored healthy + incident runs for Tier 3's
automated rule replay verification (`replay_corpus`).
"""
from __future__ import annotations

import csv
import json
import math
import statistics
from pathlib import Path

from fleet import common as C
from sim.fault_sim import Plant
from sim.learned_rules import load_csv_log

RUN_CSV_COLUMNS = (
    "t_s", "wall_ts", "temp_c", "heater_set_c", "heater_duty", "feed_rpm",
    "spool_set_rpm", "spool_rpm", "spool_duty", "spool_ma", "fan_pct",
    "diameter_mm", "target_mm", "event", "action", "source_tier",
)

_PLANT = Plant()


def fnum(x) -> float | None:
    """Parse finite float from int/float/numeric string, or None."""
    if isinstance(x, bool) or x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def spool_pct_to_rpm(pct: float | None) -> float:
    if pct is None or pct <= 0.0:
        return 0.0
    return round(max(0.0, (pct - _PLANT.motor_intercept) / _PLANT.motor_slope), 2)


def _med(vals: list[float], nd: int = 2) -> float | None:
    return round(statistics.median(vals), nd) if vals else None


def _slice_stats(rows: list[dict], target_mm: float | None) -> dict:
    """Compact median telemetry stats over a slice of flat 2 Hz rows."""
    ds = [v for r in rows if (v := fnum(r.get("diameter_mm"))) is not None and v > 0.05]
    ts = [v for r in rows if (v := fnum(r.get("temp_c"))) is not None]
    hd = [v for r in rows if (v := fnum(r.get("heater_duty"))) is not None]
    sr = [v for r in rows if (v := fnum(r.get("spool_rpm"))) is not None]
    sd = [v for r in rows if (v := fnum(r.get("spool_duty"))) is not None]
    se = [
        rpm - sp
        for r in rows
        if (rpm := fnum(r.get("spool_rpm"))) is not None and (sp := fnum(r.get("spool_set_rpm"))) is not None
    ]
    ma = [v for r in rows if (v := fnum(r.get("spool_ma"))) is not None]
    fan = [v for r in rows if (v := fnum(r.get("fan_pct"))) is not None]
    d_med = _med(ds, 4)
    return {
        "diameter_mm": d_med,
        "d_ratio": round(d_med / target_mm, 3) if (d_med is not None and target_mm) else None,
        "temp_c": _med(ts, 1),
        "heater_duty": _med(hd, 1),
        "spool_rpm": _med(sr, 1),
        "spool_duty": _med(sd, 1),
        "spool_ma": _med(ma, 0),
        "spool_err_rpm": _med(se, 1),
        "fan_pct": _med(fan, 0),
    }


def compute_bad_mm(rows: list[dict], target_mm: float | None, tolerance: float = 0.10) -> tuple[float, float]:
    """Return (bad_mm, total_mm) wound fiber length using the stock spool diameter (15.2 mm)."""
    if not rows or not target_mm or target_mm <= 0:
        return 0.0, 0.0
    bad = total = 0.0
    prev_t = fnum(rows[0].get("t_s"))
    for i, r in enumerate(rows):
        t = fnum(r.get("t_s"))
        dt = 0.5 if (i == 0 or t is None or prev_t is None or t <= prev_t) else min(t - prev_t, 5.0)
        if t is not None:
            prev_t = t
        rpm = fnum(r.get("spool_rpm"))
        if rpm is None or rpm <= 0:
            continue
        v_mm_s = math.pi * _PLANT.spool_mm * rpm / 60.0
        mm = v_mm_s * dt
        total += mm
        d = fnum(r.get("diameter_mm"))
        if d is None or d <= 0.05 or abs(d / target_mm - 1.0) > tolerance:
            bad += mm
    return round(bad, 1), round(total, 1)


def _read_sidecar(path: Path) -> dict:
    sidecar = path.with_suffix(".json")
    if not sidecar.is_file():
        return {}
    try:
        loaded = json.loads(sidecar.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        return {}


def summarize_run_csv(path: Path) -> dict | None:
    """Build a compact physics summary from one flat 2 Hz run CSV (and optional .json sidecar)."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        return None
    if not rows:
        return None

    meta = _read_sidecar(path)
    t0 = fnum(rows[0].get("t_s")) or 0.0
    t1 = fnum(rows[-1].get("t_s")) or t0
    targets = [v for r in rows if (v := fnum(r.get("target_mm"))) is not None and v > 0]
    target_mm = round(targets[-1], 4) if targets else None
    bad_mm, total_mm = compute_bad_mm(rows, target_mm)

    n = len(rows)
    steady_end = max(1, min(n, max(20, n // 3)))
    tail_start = max(0, n - min(120, max(20, n // 4)))

    actions, events = [], []
    for r in rows:
        act = (r.get("action") or "").strip()
        if act:
            tier = (r.get("source_tier") or "").strip()
            ts = fnum(r.get("t_s"))
            actions.append(f"{ts:.0f}s:{act}" + (f"({tier})" if tier else "") if ts is not None else act)
        ev = (r.get("event") or "").strip()
        if ev:
            ts = fnum(r.get("t_s"))
            events.append(f"{ts:.0f}s:{ev[:80]}" if ts is not None else ev[:80])

    pi = meta.get("pi") or next((m for m in C.FRED_MACHINES if path.stem.startswith(m)), "unknown")
    out = {
        "run_id": meta.get("run_id") or path.stem,
        "pi": pi,
        "duration_s": round(max(0.0, t1 - t0), 1),
        "rows": n,
        "target_mm": target_mm,
        "bad_mm": bad_mm,
        "total_mm": total_mm,
        "steady": _slice_stats(rows[:steady_end], target_mm),
        "tail": _slice_stats(rows[tail_start:], target_mm),
        "actions": actions[:12],
        "events": events[:12],
    }
    if "healthy" in meta:
        out["healthy"] = bool(meta["healthy"])
    if meta.get("data_origin"):
        out["data_origin"] = str(meta["data_origin"])
    if meta.get("operator_note"):
        out["operator_note"] = str(meta["operator_note"])[:240]
    return out


def recent_run_summaries(runs_dir: Path | None, max_runs: int = 4) -> list[dict]:
    """Return compact physics summaries of the newest run CSVs in `runs_dir`."""
    if runs_dir is None or not runs_dir.is_dir():
        return []
    files = sorted(
        (p for p in runs_dir.glob("*.csv") if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    out: list[dict] = []
    for p in files:
        s = summarize_run_csv(p)
        if s is not None:
            out.append(s)
            if len(out) >= max_runs:
                break
    return out


def replay_corpus(
    runs_dir: Path | None, max_files: int = 20
) -> tuple[list[list[dict]], list[dict] | None, float | None, str | None]:
    """Load stored healthy logs + latest incident log from `runs_dir` for rule verification."""
    if runs_dir is None or not runs_dir.is_dir():
        return [], None, None, None
    files = sorted(
        (p for p in runs_dir.glob("*.csv") if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
    )[-max_files:]

    healthy_logs: list[list[dict]] = []
    incident_log: list[dict] | None = None
    fault_onset_s: float | None = None
    expected_action: str | None = None

    for p in files:
        rows = load_csv_log(p)
        if not rows:
            continue
        meta = _read_sidecar(p)
        if "healthy" in meta:
            is_healthy = bool(meta["healthy"])
        else:
            summary = summarize_run_csv(p)
            has_alarm = bool(summary and any(
                ("hold_call" in a or "stop" in a) for a in summary.get("actions", [])
            ))
            is_healthy = bool(summary and summary["bad_mm"] < 50.0 and not has_alarm)

        if is_healthy:
            healthy_logs.append(rows)
        else:
            incident_log = rows
            fault_onset_s = fnum(meta.get("fault_onset_s"))
            exp = meta.get("expected_action")
            expected_action = str(exp) if isinstance(exp, str) and exp else None

    return healthy_logs, incident_log, fault_onset_s, expected_action

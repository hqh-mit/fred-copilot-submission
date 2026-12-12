#!/usr/bin/env python3
"""Hardware-anchored fault injector for the Self-Improving FrEDge Factory showcase.

Takes a real healthy FrED CSV (flat 2 Hz or stock multi-section CSV) — or generates a
simulated healthy baseline if `--base` is omitted — overlays one of 4 curated showcase
scenarios, and writes flat 2 Hz CSV(s) + sidecar JSON metadata + `operator_note.txt`
straight into a target hub run folder for Tier 3 reflection and replay verification.

Every generated file is explicitly tagged with `data_origin`:
- `OVERLAID` when anchored on a real healthy CSV (`--base`), or
- `SIMULATED` when synthesized from `sim/fault_sim.py`.

Scenarios:
- `half_rate_encoder`  : encoder misses half its pulses; spool PWM rises >70%, fiber thins.
- `1_vs_4_fleet_drift` : 1 machine drifts vs. 3 healthy (`--scope one`) or all 4 drift (`--scope fleet`).
- `operator_desk_fan`  : external desk fan causes diameter wobble & extra heater load + note.
- `wire_leak_note`     : loose thermistor wire (thermistor_out) + operator note -> stop.

Usage:
    python3 scripts/inject_scenario.py --scenario half_rate_encoder --out /tmp/runs
    python3 scripts/inject_scenario.py --scenario operator_desk_fan --base real.csv --out /tmp/runs
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fleet import common as C  # noqa: E402
from fleet.hub.core_bridge import RUN_CSV_COLUMNS  # noqa: E402
from scripts.stock_to_flat import is_stock_csv, parse_stock_csv, resample_to_flat  # noqa: E402
from sim.fault_sim import Fault, overlay as sim_overlay, simulate  # noqa: E402
from sim.learned_rules import load_csv_log  # noqa: E402

SCENARIOS = (
    "half_rate_encoder",
    "1_vs_4_fleet_drift",
    "operator_desk_fan",
    "wire_leak_note",
)


def _load_baseline(base_csv: str | Path | None, duration_s: float, seed: int) -> tuple[list[dict], str]:
    if base_csv is not None:
        p = Path(base_csv)
        if is_stock_csv(p):
            rows = resample_to_flat(parse_stock_csv(p))
        else:
            rows = load_csv_log(p)
        if not rows:
            raise ValueError(f"Baseline CSV {p} had no readable rows.")
        return rows, "OVERLAID"
    sim_res = simulate(Fault("none"), seed=seed, duration=duration_s)
    return [dict(r) for r in sim_res.log], "SIMULATED"


def _to_run_rows(rows: list[dict], wall_start: float) -> list[dict]:
    out = []
    for r in rows:
        t_s = float(r.get("t_s", 0.0))
        out.append({
            "t_s": round(t_s, 2),
            "wall_ts": round(wall_start + t_s, 3),
            "temp_c": round(float(r.get("temp_c", 95.0)), 2),
            "heater_set_c": round(float(r.get("heater_set_c", 95.0)), 1),
            "heater_duty": round(float(r.get("heater_duty", 13.5)), 2),
            "feed_rpm": round(float(r.get("feed_rpm", 0.12)), 3),
            "spool_set_rpm": round(float(r.get("spool_set_rpm", 31.0)), 2),
            "spool_rpm": round(float(r.get("spool_rpm", 31.0)), 2),
            "spool_duty": round(float(r.get("spool_duty", 28.0)), 1),
            "fan_pct": round(float(r.get("fan_pct", 30.0)), 1),
            "diameter_mm": round(float(r.get("diameter_mm", 0.35)), 4),
            "target_mm": round(float(r.get("target_mm", 0.35)), 4),
            "event": str(r.get("event") or ""),
            "action": str(r.get("action") or ""),
            "source_tier": str(r.get("source_tier") or ""),
        })
    return out


def _write_run(out_dir: Path, run_id: str, rows: list[dict], meta: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{run_id}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=RUN_CSV_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    meta_path = csv_path.with_suffix(".json")
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return csv_path


def _overlay_half_rate_encoder(rows: list[dict], onset_s: float) -> list[dict]:
    out = []
    for r in rows:
        nr = dict(r)
        t = float(nr["t_s"])
        if t >= onset_s:
            frac = min(1.0, (t - onset_s) / 5.0)
            nr["spool_rpm"] = round(float(nr["spool_rpm"]) * (1.0 - 0.50 * frac), 2)
            base_duty = float(nr.get("spool_duty", 28.0))
            nr["spool_duty"] = round(min(98.0, base_duty + (86.0 - base_duty) * frac), 1)
            nr["diameter_mm"] = round(max(0.0, float(nr["diameter_mm"]) * (1.0 - 0.24 * frac)), 4)
        out.append(nr)
    return out


def _overlay_desk_fan(rows: list[dict], onset_s: float, seed: int) -> list[dict]:
    rng = random.Random(f"desk_fan_{seed}")
    out = []
    for r in rows:
        nr = dict(r)
        t = float(nr["t_s"])
        if t >= onset_s:
            frac = min(1.0, (t - onset_s) / 8.0)
            wobble = 0.14 * math.sin((t - onset_s) * 0.45) + rng.gauss(0.0, 0.03)
            nr["diameter_mm"] = round(max(0.08, float(nr["diameter_mm"]) * (1.0 + frac * (0.14 + wobble))), 4)
            nr["temp_c"] = round(float(nr["temp_c"]) - 3.2 * frac, 2)
            nr["heater_duty"] = round(min(100.0, float(nr["heater_duty"]) + 14.0 * frac), 2)
        out.append(nr)
    return out


def _overlay_drift(rows: list[dict], onset_s: float, seed: int) -> list[dict]:
    fault = Fault("feed_slip", severity=0.30, onset=onset_s, ramp=15.0)
    return sim_overlay(rows, fault, seed=seed)


def _overlay_wire_leak(rows: list[dict], onset_s: float, seed: int) -> list[dict]:
    fault = Fault("thermistor_out", severity=0.45, onset=onset_s, ramp=30.0)
    return sim_overlay(rows, fault, seed=seed)


def inject_scenario(
    scenario: str,
    out_dir: str | Path,
    base_csv: str | Path | None = None,
    pi: str = "baran-pi",
    onset_s: float = 200.0,
    duration_s: float = 480.0,
    healthy_runs: int = 3,
    scope: str = "one",
    seed: int = 0,
) -> dict:
    """Inject a curated scenario into `out_dir` and return a manifest of created files."""
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario {scenario!r}; expected one of {', '.join(SCENARIOS)}")
    if pi not in C.FRED_MACHINES:
        raise ValueError(f"Unknown FrED machine {pi!r}; expected one of {', '.join(C.FRED_MACHINES)}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wall_base = time.time() - duration_s
    created: list[str] = []

    # Optional healthy baseline runs for Tier 3 replay verification (0 false-alarm check)
    if scenario != "1_vs_4_fleet_drift" or scope == "fleet":
        for idx in range(healthy_runs):
            h_rows, origin = _load_baseline(base_csv, duration_s, seed=seed + 100 + idx)
            rid = f"healthy_{idx + 1:02d}"
            meta = {
                "run_id": rid,
                "pi": C.FRED_MACHINES[idx % len(C.FRED_MACHINES)],
                "scenario": "healthy_baseline",
                "healthy": True,
                "data_origin": "PHYSICAL" if base_csv is not None else "SIMULATED",
                "fault_onset_s": None,
                "expected_action": None,
                "operator_note": "",
            }
            p = _write_run(out, rid, _to_run_rows(h_rows, wall_base - (healthy_runs - idx) * 600), meta)
            created.append(str(p))

    if scenario == "half_rate_encoder":
        base_rows, origin = _load_baseline(base_csv, duration_s, seed=seed)
        faulted = _overlay_half_rate_encoder(base_rows, onset_s)
        note = (f"Spool motor sounded faster than normal on {pi} after ~{onset_s:.0f} s "
                f"and the drawn fiber looked thin.")
        rid = f"{pi}_half_rate_encoder"
        meta = {
            "run_id": rid,
            "pi": pi,
            "scenario": scenario,
            "healthy": False,
            "data_origin": origin,
            "fault_onset_s": onset_s,
            "expected_action": "hold_call",
            "operator_note": note,
        }
        p = _write_run(out, rid, _to_run_rows(faulted, wall_base), meta)
        created.append(str(p))

    elif scenario == "1_vs_4_fleet_drift":
        note = ("Switched to a new glue-stick batch before this run. "
                + (f"Only {pi} looked thin on the camera." if scope == "one"
                   else "All four machines started drifting thin together."))
        for idx, m_pi in enumerate(C.FRED_MACHINES):
            base_rows, origin = _load_baseline(base_csv, duration_s, seed=seed + 20 + idx)
            is_faulted = (scope == "fleet") or (m_pi == pi)
            rows_use = _overlay_drift(base_rows, onset_s, seed=seed + idx) if is_faulted else base_rows
            rid = f"{m_pi}_fleet_batch"
            meta = {
                "run_id": rid,
                "pi": m_pi,
                "scenario": scenario,
                "scope": scope,
                "healthy": not is_faulted,
                "data_origin": origin if is_faulted else ("PHYSICAL" if base_csv is not None else "SIMULATED"),
                "fault_onset_s": onset_s if is_faulted else None,
                "expected_action": "spool_down" if is_faulted else None,
                "operator_note": note if is_faulted else "",
            }
            p = _write_run(out, rid, _to_run_rows(rows_use, wall_base + idx * 5), meta)
            created.append(str(p))

    elif scenario == "operator_desk_fan":
        base_rows, origin = _load_baseline(base_csv, duration_s, seed=seed)
        faulted = _overlay_desk_fan(base_rows, onset_s, seed=seed)
        note = f"Desk fan was switched on next to {pi} around {onset_s:.0f} s into the draw."
        rid = f"{pi}_operator_desk_fan"
        meta = {
            "run_id": rid,
            "pi": pi,
            "scenario": scenario,
            "healthy": False,
            "data_origin": origin,
            "fault_onset_s": onset_s,
            "expected_action": "fan_down",
            "operator_note": note,
        }
        p = _write_run(out, rid, _to_run_rows(faulted, wall_base), meta)
        created.append(str(p))

    else:  # wire_leak_note
        base_rows, origin = _load_baseline(base_csv, duration_s, seed=seed)
        faulted = _overlay_wire_leak(base_rows, onset_s, seed=seed)
        note = f"Noticed thermistor wire looked slightly loose on {pi}'s heater block before starting."
        rid = f"{pi}_wire_leak"
        meta = {
            "run_id": rid,
            "pi": pi,
            "scenario": scenario,
            "healthy": False,
            "data_origin": origin,
            "fault_onset_s": onset_s,
            "expected_action": "stop",
            "operator_note": note,
        }
        p = _write_run(out, rid, _to_run_rows(faulted, wall_base), meta)
        created.append(str(p))

    note_path = out / "operator_note.txt"
    note_path.write_text(note + "\n", encoding="utf-8")
    return {
        "scenario": scenario,
        "out_dir": str(out),
        "files": created,
        "operator_note": note,
        "operator_note_path": str(note_path),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", required=True, choices=SCENARIOS)
    ap.add_argument("--out", required=True, help="Target hub runs directory")
    ap.add_argument("--base", help="Optional real healthy FrED CSV (flat or stock GUI format)")
    ap.add_argument("--pi", default="baran-pi", choices=C.FRED_MACHINES)
    ap.add_argument("--onset", type=float, default=200.0, help="Fault onset time in seconds (default 200)")
    ap.add_argument("--duration", type=float, default=480.0, help="Simulated duration if --base omitted (default 480)")
    ap.add_argument("--healthy-runs", type=int, default=3, help="Healthy baseline runs to add for replay checks")
    ap.add_argument("--scope", choices=("one", "fleet"), default="one", help="For 1_vs_4_fleet_drift")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    res = inject_scenario(
        scenario=args.scenario,
        out_dir=args.out,
        base_csv=args.base,
        pi=args.pi,
        onset_s=args.onset,
        duration_s=args.duration,
        healthy_runs=args.healthy_runs,
        scope=args.scope,
        seed=args.seed,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()

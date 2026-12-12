#!/usr/bin/env python3
"""Convert a stock FrED app CSV (fred-device/database.py) into a flat 2 Hz LOG_COLUMNS CSV.

The stock FrED GUI writes five stacked tables separated by blank lines (TEMPERATURE DATA,
EXTRUDER MOTOR DATA, COOLING DATA, DIAMETER DATA, SPOOLER DATA), each with its own timestamps.
This script aligns all five streams onto a uniform 2 Hz grid (`t_s = 0.0, 0.5, 1.0, ...`) using
causal sample-and-hold (latest reading at or before each tick) and emits `sim/fault_sim.py`'s
`LOG_COLUMNS` so `sim/learned_rules.py`, `tier2/tree_baseline/replay_real.py`, and
`fleet/hub/tier3.py` can read real runs directly.

Usage:
    python3 scripts/stock_to_flat.py stock_run.csv -o flat_run.csv
"""
from __future__ import annotations

import argparse
import bisect
import csv
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.fault_sim import LOG_COLUMNS  # noqa: E402

SECTION_HEADERS = frozenset({
    "TEMPERATURE DATA",
    "EXTRUDER MOTOR DATA",
    "COOLING DATA",
    "DIAMETER DATA",
    "SPOOLER DATA",
})


def _num(val) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        f = float(s)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def is_stock_csv(path: str | Path) -> bool:
    """True if the file looks like a multi-section stock FrED app CSV."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for line in fh:
            first = line.strip().strip('"').split(",")[0].strip()
            if not first:
                continue
            return first in SECTION_HEADERS
    return False


def parse_stock_csv(path: str | Path) -> dict[str, list[dict[str, float]]]:
    """Parse the stacked section tables written by fred-device/database.py."""
    sections: dict[str, list[dict[str, float]]] = {name: [] for name in SECTION_HEADERS}
    cur_section: str | None = None
    cur_cols: list[str] | None = None

    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        for row in reader:
            cleaned = [c.strip() for c in row]
            if not any(cleaned):
                cur_cols = None
                continue
            first = cleaned[0]
            if first in SECTION_HEADERS and all(c == "" for c in cleaned[1:]):
                cur_section = first
                cur_cols = None
                continue
            if cur_section is None:
                continue
            if cur_cols is None:
                cur_cols = cleaned
                continue
            ts = _num(cleaned[0]) if cleaned else None
            if ts is None:
                continue
            rec: dict[str, float] = {"t_s": ts}
            for col, raw_val in zip(cur_cols[1:], cleaned[1:]):
                n = _num(raw_val)
                if n is not None:
                    rec[col] = n
            sections[cur_section].append(rec)

    for rows in sections.values():
        rows.sort(key=lambda r: r["t_s"])
    return sections


def _build_lookup(records: list[dict[str, float]]):
    times = [r["t_s"] for r in records]

    def at(t: float, col: str, default: float = 0.0) -> float:
        if not records:
            return default
        idx = bisect.bisect_right(times, t) - 1
        if idx < 0:
            idx = 0
        # Walk back to the most recent sample that has this column if missing on idx.
        for j in range(idx, -1, -1):
            if col in records[j]:
                return records[j][col]
        for j in range(idx + 1, len(records)):
            if col in records[j]:
                return records[j][col]
        return default

    return at


def resample_to_flat(
    sections: dict[str, list[dict[str, float]]],
    dt: float = 0.5,
    ambient_c: float = 23.0,
    keep_t0: bool = False,
    default_target_mm: float = 0.35,
) -> list[dict]:
    """Align parsed stock sections onto a uniform `dt` (default 0.5 s = 2 Hz) grid."""
    all_ts = [r["t_s"] for rows in sections.values() for r in rows]
    if not all_ts:
        return []
    t_min = min(all_ts)
    t_max = max(all_ts)
    t0 = 0.0 if keep_t0 else t_min
    span = max(0.0, t_max - t_min)
    steps = int(math.floor(span / dt + 1e-9)) + 1

    temp_at = _build_lookup(sections.get("TEMPERATURE DATA", []))
    ext_at = _build_lookup(sections.get("EXTRUDER MOTOR DATA", []))
    fan_at = _build_lookup(sections.get("COOLING DATA", []))
    diam_at = _build_lookup(sections.get("DIAMETER DATA", []))
    spool_at = _build_lookup(sections.get("SPOOLER DATA", []))

    out: list[dict] = []
    for i in range(steps):
        t_raw = t_min + i * dt
        t_out = round(t_raw - t0, 3)
        tc = temp_at(t_raw, "Temperature (C)", temp_at(t_raw, "Temperature filtered (C)", ambient_c))
        out.append({
            "t_s": t_out,
            "temp_c": round(tc, 2),
            "temp2_c": round(tc, 2),  # stock FrED has one thermistor
            "ambient_c": round(ambient_c, 1),
            "heater_set_c": round(temp_at(t_raw, "Temperature setpoint (C)", 95.0), 1),
            "heater_duty": round(temp_at(t_raw, "Temperature Duty Cycle %", 0.0), 2),
            "feed_rpm": round(ext_at(t_raw, "Extruder RPM", 0.0), 3),
            "spool_set_rpm": round(spool_at(t_raw, "Spooler setpoint (RPM)", 0.0), 2),
            "spool_rpm": round(spool_at(t_raw, "Spooler RPM", 0.0), 2),
            "spool_duty": round(spool_at(t_raw, "Spooler Duty Cycle %", 0.0), 1),
            "fan_pct": round(fan_at(t_raw, "Fan Duty Cycle %", 0.0), 1),
            "diameter_mm": round(max(0.0, diam_at(t_raw, "Diameter (mm)", 0.0)), 4),
            "target_mm": round(diam_at(t_raw, "Diameter setpoint (mm)", default_target_mm), 4),
        })
    return out


def convert_file(
    src: str | Path,
    dst: str | Path,
    dt: float = 0.5,
    ambient_c: float = 23.0,
    keep_t0: bool = False,
) -> list[dict]:
    """Convert a stock FrED CSV at `src` into a flat 2 Hz CSV at `dst`."""
    sections = parse_stock_csv(src)
    rows = resample_to_flat(sections, dt=dt, ambient_c=ambient_c, keep_t0=keep_t0)
    dst_path = Path(dst)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with open(dst_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", help="Path to stock FrED CSV exported by fred-device/database.py")
    ap.add_argument("-o", "--out", required=True, help="Destination flat 2 Hz CSV path")
    ap.add_argument("--dt", type=float, default=0.5, help="Sample period in seconds (default 0.5 = 2 Hz)")
    ap.add_argument("--ambient", type=float, default=23.0, help="Assumed room temperature in C (default 23.0)")
    ap.add_argument("--keep-t0", action="store_true", help="Keep original timestamps instead of rebasing to 0.0 s")
    args = ap.parse_args()
    rows = convert_file(args.src, args.out, dt=args.dt, ambient_c=args.ambient, keep_t0=args.keep_t0)
    print(f"Wrote {len(rows)} rows ({rows[-1]['t_s'] if rows else 0:.1f} s) to {args.out}")


if __name__ == "__main__":
    main()

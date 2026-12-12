#!/usr/bin/env python3
"""Unified loss/metrics calculator and Jarvis-style dark HTML report generator.

Uses the exact same scoring code path for real physical FrED logs and overlaid/simulated
logs, always labeling data provenance clearly (`PHYSICAL` vs `SIMULATED / OVERLAID`).
Outputs a self-contained HTML report with inline SVG charts and zero internet assets.

Usage:
    python3 scripts/score_and_plot.py --before run1.csv --after run2.csv --out report.html
    python3 scripts/score_and_plot.py --before run1.csv --rule rule.json --out report.html
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.fault_sim import Plant  # noqa: E402
from sim.learned_rules import RuleSet, load_csv_log, tiered_policy  # noqa: E402

_PLANT = Plant()


def _fnum(v) -> float | None:
    if isinstance(v, bool) or v is None or v == "":
        return None
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def normalize_origin(origin: str | None) -> str:
    if origin and str(origin).strip().upper() == "PHYSICAL":
        return "PHYSICAL"
    return "SIMULATED / OVERLAID"


def _apply_offline_policy(rows: list[dict], policy) -> list[dict]:
    """Evaluate a policy at 1 Hz over recorded rows (stops counting further bad_mm after stop)."""
    out = [dict(r) for r in rows]
    buf: list[dict] = []
    held = False
    stopped = False
    for idx, r in enumerate(out):
        if stopped:
            r["spool_rpm"] = 0.0
            r["heater_duty"] = 0.0
            r["action"] = ""
            r["source_tier"] = ""
            continue
        buf.append(r)
        r["action"] = ""
        r["source_tier"] = ""
        if idx % 2 == 1 and not held:
            res = policy(buf)
            if isinstance(res, tuple):
                act, rid, _ = res
                tier = f"learned:{rid}"
            else:
                act = res
                tier = getattr(policy, "last_source", None) or "policy"
            if act and act != "no_change":
                r["action"] = act
                r["source_tier"] = tier
                if act in ("hold_call", "stop"):
                    held = True
                if act == "stop":
                    stopped = True
    return out


def score_rows(
    rows: list[dict],
    onset_s: float | None = None,
    tolerance: float = 0.10,
    data_origin: str = "SIMULATED / OVERLAID",
    label: str = "Run",
    healthy: bool = False,
    policy=None,
) -> tuple[dict, list[dict]]:
    """Compute unified loss and detection metrics over flat 2 Hz rows."""
    used = _apply_offline_policy(rows, policy) if policy is not None else [dict(r) for r in rows]
    origin = normalize_origin(data_origin)
    if not used:
        return {
            "label": label,
            "data_origin": origin,
            "duration_s": 0.0,
            "onset_s": onset_s,
            "target_mm": None,
            "bad_mm": 0.0,
            "total_mm": 0.0,
            "bad_pct": 0.0,
            "time_to_detect_s": None,
            "false_alarms": 0,
            "actions_after": 0,
            "actions": [],
        }, used

    t0 = _fnum(used[0].get("t_s")) or 0.0
    t1 = _fnum(used[-1].get("t_s")) or t0
    targets = [v for r in used if (v := _fnum(r.get("target_mm"))) is not None and v > 0]
    target = round(targets[-1], 4) if targets else 0.35

    bad_mm = 0.0
    total_mm = 0.0
    actions: list[dict] = []
    prev_t = t0

    for i, r in enumerate(used):
        t = _fnum(r.get("t_s"))
        dt = 0.5 if (i == 0 or t is None or t <= prev_t) else min(t - prev_t, 5.0)
        if t is not None:
            prev_t = t
        act = str(r.get("action") or "").strip()
        if act and act != "no_change":
            actions.append({
                "t_s": round(0.0 if t is None else t, 1),
                "action": act,
                "source_tier": str(r.get("source_tier") or "").strip(),
            })
        if onset_s is not None and (t is None or t < onset_s):
            continue
        rpm = _fnum(r.get("spool_rpm")) or 0.0
        if rpm <= 0.0:
            continue
        v_mm_s = math.pi * _PLANT.spool_mm * rpm / 60.0
        mm = v_mm_s * dt
        total_mm += mm
        d = _fnum(r.get("diameter_mm"))
        if d is None or d <= 0.05 or abs(d / target - 1.0) > tolerance:
            bad_mm += mm

    if onset_s is not None:
        before = [a for a in actions if a["t_s"] < onset_s]
        after = [a for a in actions if a["t_s"] >= onset_s]
        false_alarms = len(before)
        ttd = round(after[0]["t_s"] - onset_s, 1) if after else None
        actions_after = len(after)
    else:
        false_alarms = len(actions) if healthy else 0
        ttd = round(actions[0]["t_s"] - t0, 1) if (actions and not healthy) else None
        actions_after = 0 if healthy else len(actions)

    bad_pct = round(100.0 * bad_mm / total_mm, 1) if total_mm > 0 else 0.0
    metrics = {
        "label": label,
        "data_origin": origin,
        "duration_s": round(max(0.0, t1 - t0), 1),
        "onset_s": onset_s,
        "target_mm": target,
        "bad_mm": round(bad_mm, 1),
        "total_mm": round(total_mm, 1),
        "bad_pct": bad_pct,
        "time_to_detect_s": ttd,
        "false_alarms": false_alarms,
        "actions_after": actions_after,
        "actions": actions,
    }
    return metrics, used


def score_csv(
    path: str | Path,
    onset_s: float | None = None,
    tolerance: float = 0.10,
    data_origin: str | None = None,
    label: str | None = None,
    policy=None,
) -> tuple[dict, list[dict]]:
    """Load a flat 2 Hz CSV (plus optional .json sidecar) and compute unified score metrics."""
    p = Path(path)
    rows = load_csv_log(p)
    meta: dict = {}
    sidecar = p.with_suffix(".json")
    if sidecar.is_file():
        try:
            loaded = json.loads(sidecar.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            pass
    eff_onset = onset_s if onset_s is not None else _fnum(meta.get("fault_onset_s"))
    eff_origin = normalize_origin(data_origin or meta.get("data_origin"))
    eff_label = label or meta.get("run_id") or p.stem
    healthy = bool(meta.get("healthy", False))
    return score_rows(
        rows,
        onset_s=eff_onset,
        tolerance=tolerance,
        data_origin=eff_origin,
        label=eff_label,
        healthy=healthy,
        policy=policy,
    )


def compare_runs(before: dict, after: dict) -> dict:
    """Compute Before vs. After deltas for Rule Graduation reporting."""
    saved = round(before["bad_mm"] - after["bad_mm"], 1)
    pct = round(100.0 * saved / before["bad_mm"], 1) if before["bad_mm"] > 0 else 0.0
    b_ttd, a_ttd = before["time_to_detect_s"], after["time_to_detect_s"]
    detect_delta = round(a_ttd - b_ttd, 1) if (b_ttd is not None and a_ttd is not None) else None
    return {
        "before": before,
        "after": after,
        "bad_mm_saved": saved,
        "bad_mm_reduction_pct": pct,
        "detect_delta_s": detect_delta,
        "false_alarm_delta": after["false_alarms"] - before["false_alarms"],
    }


# ------------------------------------------------------------------ inline SVG helpers
def _downsample(rows: list[dict], max_pts: int = 260) -> list[dict]:
    if len(rows) <= max_pts:
        return rows
    step = max(1, len(rows) // max_pts)
    sampled = rows[::step]
    if sampled[-1] is not rows[-1]:
        sampled.append(rows[-1])
    return sampled


def _polyline(points: list[tuple[float, float]]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def _svg_diameter_chart(
    before_rows: list[dict],
    after_rows: list[dict],
    before_score: dict,
    after_score: dict,
) -> str:
    w, h = 840, 250
    pl, pr, pt, pb = 54, 18, 22, 34
    pw, ph = w - pl - pr, h - pt - pb

    all_rows = before_rows + after_rows
    ts = [v for r in all_rows if (v := _fnum(r.get("t_s"))) is not None]
    t_min, t_max = (min(ts), max(ts)) if ts else (0.0, 1.0)
    if t_max <= t_min:
        t_max = t_min + 1.0

    target = after_score.get("target_mm") or before_score.get("target_mm") or 0.35
    ds = [v for r in all_rows if (v := _fnum(r.get("diameter_mm"))) is not None and v > 0.0]
    y_min = min([target * 0.65] + ds) if ds else target * 0.6
    y_max = max([target * 1.35] + ds) if ds else target * 1.4
    y_min = max(0.0, y_min - 0.02)
    y_max = y_max + 0.02

    sx = lambda t: pl + (t - t_min) / (t_max - t_min) * pw
    sy = lambda y: pt + ph - (y - y_min) / (y_max - y_min) * ph

    band_hi = sy(target * 1.10)
    band_lo = sy(target * 0.90)
    band_h = max(1.0, band_lo - band_hi)

    b_pts = [
        (sx(t), sy(d))
        for r in _downsample(before_rows)
        if (t := _fnum(r.get("t_s"))) is not None and (d := _fnum(r.get("diameter_mm"))) is not None
    ]
    a_pts = [
        (sx(t), sy(d))
        for r in _downsample(after_rows)
        if (t := _fnum(r.get("t_s"))) is not None and (d := _fnum(r.get("diameter_mm"))) is not None
    ]

    grid = []
    for i in range(5):
        yv = y_min + (y_max - y_min) * i / 4.0
        yy = sy(yv)
        grid.append(
            f'<line x1="{pl}" y1="{yy:.1f}" x2="{w - pr}" y2="{yy:.1f}" stroke="rgba(120,200,210,0.12)" />'
            f'<text x="{pl - 8}" y="{yy + 4:.1f}" fill="#6f878c" font-size="11" text-anchor="end">{yv:.2f}</text>'
        )
    for i in range(6):
        tv = t_min + (t_max - t_min) * i / 5.0
        xx = sx(tv)
        grid.append(
            f'<text x="{xx:.1f}" y="{h - 10}" fill="#6f878c" font-size="11" text-anchor="middle">{tv:.0f} s</text>'
        )

    markers = []
    onset = after_score.get("onset_s") if after_score.get("onset_s") is not None else before_score.get("onset_s")
    if onset is not None and t_min <= onset <= t_max:
        ox = sx(onset)
        markers.append(
            f'<line x1="{ox:.1f}" y1="{pt}" x2="{ox:.1f}" y2="{pt + ph}" '
            f'stroke="#ffb547" stroke-dasharray="5 4" stroke-width="1.5" />'
            f'<text x="{ox + 5:.1f}" y="{pt + 13}" fill="#ffb547" font-size="11">Onset {onset:.0f} s</text>'
        )
    for act in after_score.get("actions", [])[:3]:
        ax = sx(act["t_s"])
        markers.append(
            f'<line x1="{ax:.1f}" y1="{pt}" x2="{ax:.1f}" y2="{pt + ph}" '
            f'stroke="#c8f3f6" stroke-dasharray="2 3" stroke-width="1.4" />'
            f'<text x="{ax + 5:.1f}" y="{pt + 28}" fill="#c8f3f6" font-size="11">'
            f'{html.escape(act["action"])} @ {act["t_s"]:.0f} s</text>'
        )

    return f"""<svg viewBox="0 0 {w} {h}" role="img" aria-label="Fiber diameter before versus after">
  <rect x="{pl}" y="{pt}" width="{pw}" height="{ph}" fill="rgba(120,200,210,0.02)" stroke="rgba(120,200,210,0.18)" />
  <rect x="{pl}" y="{band_hi:.1f}" width="{pw}" height="{band_h:.1f}" fill="rgba(79,140,148,0.16)" />
  <line x1="{pl}" y1="{sy(target):.1f}" x2="{w - pr}" y2="{sy(target):.1f}" stroke="rgba(130,179,186,0.45)" stroke-dasharray="3 3" />
  {''.join(grid)}
  {''.join(markers)}
  <polyline fill="none" stroke="#ff5b6e" stroke-width="1.8" opacity="0.88" points="{_polyline(b_pts)}" />
  <polyline fill="none" stroke="#c8f3f6" stroke-width="2.0" points="{_polyline(a_pts)}" />
  <text x="14" y="{pt + ph / 2:.1f}" fill="#82b3ba" font-size="11" transform="rotate(-90 14 {pt + ph / 2:.1f})" text-anchor="middle">Diameter (mm)</text>
</svg>"""


def _svg_telemetry_chart(rows: list[dict], onset_s: float | None) -> str:
    w, h = 840, 210
    pl, pr, pt, pb = 54, 18, 22, 34
    pw, ph = w - pl - pr, h - pt - pb
    sampled = _downsample(rows)
    ts = [v for r in sampled if (v := _fnum(r.get("t_s"))) is not None]
    t_min, t_max = (min(ts), max(ts)) if ts else (0.0, 1.0)
    if t_max <= t_min:
        t_max = t_min + 1.0
    sx = lambda t: pl + (t - t_min) / (t_max - t_min) * pw
    sy = lambda y: pt + ph - max(0.0, min(100.0, y)) / 100.0 * ph

    spool_duty_pts = [
        (sx(t), sy(v))
        for r in sampled
        if (t := _fnum(r.get("t_s"))) is not None and (v := _fnum(r.get("spool_duty"))) is not None
    ]
    heater_duty_pts = [
        (sx(t), sy(v))
        for r in sampled
        if (t := _fnum(r.get("t_s"))) is not None and (v := _fnum(r.get("heater_duty"))) is not None
    ]
    spool_rpm_pts = [
        (sx(t), sy(v))
        for r in sampled
        if (t := _fnum(r.get("t_s"))) is not None and (v := _fnum(r.get("spool_rpm"))) is not None
    ]

    grid = []
    for yv in (0, 25, 50, 75, 100):
        yy = sy(yv)
        grid.append(
            f'<line x1="{pl}" y1="{yy:.1f}" x2="{w - pr}" y2="{yy:.1f}" stroke="rgba(120,200,210,0.12)" />'
            f'<text x="{pl - 8}" y="{yy + 4:.1f}" fill="#6f878c" font-size="11" text-anchor="end">{yv}</text>'
        )
    onset_svg = ""
    if onset_s is not None and t_min <= onset_s <= t_max:
        ox = sx(onset_s)
        onset_svg = f'<line x1="{ox:.1f}" y1="{pt}" x2="{ox:.1f}" y2="{pt + ph}" stroke="#ffb547" stroke-dasharray="5 4" stroke-width="1.5" />'

    return f"""<svg viewBox="0 0 {w} {h}" role="img" aria-label="Spool duty, spool RPM, and heater duty">
  <rect x="{pl}" y="{pt}" width="{pw}" height="{ph}" fill="rgba(120,200,210,0.02)" stroke="rgba(120,200,210,0.18)" />
  {''.join(grid)}
  {onset_svg}
  <polyline fill="none" stroke="#ffb547" stroke-width="1.8" points="{_polyline(spool_duty_pts)}" />
  <polyline fill="none" stroke="#a7acff" stroke-width="1.6" points="{_polyline(heater_duty_pts)}" />
  <polyline fill="none" stroke="#4f8c94" stroke-width="1.6" points="{_polyline(spool_rpm_pts)}" />
  <text x="14" y="{pt + ph / 2:.1f}" fill="#82b3ba" font-size="11" transform="rotate(-90 14 {pt + ph / 2:.1f})" text-anchor="middle">Duty % / RPM</text>
</svg>"""


def _svg_kpi_bars(before: dict, after: dict) -> str:
    w, h = 840, 150
    max_bad = max(before["bad_mm"], after["bad_mm"], 1.0)
    bar_w = 560.0
    b_len = max(4.0, before["bad_mm"] / max_bad * bar_w)
    a_len = max(4.0, after["bad_mm"] / max_bad * bar_w)
    return f"""<svg viewBox="0 0 {w} {h}" role="img" aria-label="Before versus after out-of-tolerance fiber">
  <text x="16" y="42" fill="#9db2b6" font-size="12">Run 1 (Before)</text>
  <rect x="150" y="24" width="{b_len:.1f}" height="24" fill="#ff5b6e" opacity="0.82" />
  <text x="{158 + b_len:.1f}" y="41" fill="#e4eef0" font-size="12">{before['bad_mm']:.1f} mm ({before['bad_pct']:.1f}%)</text>

  <text x="16" y="96" fill="#9db2b6" font-size="12">Run 2 (After)</text>
  <rect x="150" y="78" width="{a_len:.1f}" height="24" fill="#c8f3f6" opacity="0.88" />
  <text x="{158 + a_len:.1f}" y="95" fill="#e4eef0" font-size="12">{after['bad_mm']:.1f} mm ({after['bad_pct']:.1f}%)</text>
</svg>"""


def render_report_html(
    before_score: dict,
    after_score: dict,
    before_rows: list[dict],
    after_rows: list[dict],
    title: str = "FrED Copilot — Before vs. After & Rule Graduation",
    rule: dict | None = None,
) -> str:
    """Render a self-contained dark Jarvis Dash HTML report (inline SVG, zero internet assets)."""
    cmp = compare_runs(before_score, after_score)
    origin = after_score["data_origin"] if after_score["data_origin"] == before_score["data_origin"] else "SIMULATED / OVERLAID"
    origin_cls = "ok" if origin == "PHYSICAL" else "amb"
    b_ttd = "—" if before_score["time_to_detect_s"] is None else f"{before_score['time_to_detect_s']:.1f} s"
    a_ttd = "—" if after_score["time_to_detect_s"] is None else f"{after_score['time_to_detect_s']:.1f} s"
    rule_block = ""
    if rule:
        rule_json = html.escape(json.dumps(rule, indent=2))
        rule_block = f"""
    <section class="pnl">
      <div class="ph"><h2 class="lbl">Graduated Tier 2 Rule</h2><span class="rule"></span>
        <span class="chip ok">{html.escape(str(rule.get('id', '')))} → {html.escape(str(rule.get('action', '')))}</span></div>
      <pre class="code">{rule_json}</pre>
    </section>"""

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{
  --bg: #04090b; --panel: rgba(120,190,200,.03);
  --line: rgba(120,200,210,.13); --line2: rgba(120,200,210,.30);
  --lbl: #82b3ba; --txt: #e4eef0; --mut: #9db2b6; --dim: #6f878c; --now: #c8f3f6;
  --red: #ff5b6e; --amb: #ffb547; --ok: #4f8c94; --vio: #a7acff;
  --mono: ui-monospace, "JetBrains Mono", "SF Mono", Menlo, Consolas, monospace;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, Ubuntu, sans-serif;
  color-scheme: dark;
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--txt); font: 15px/1.45 var(--sans); font-variant-numeric: tabular-nums; }}
main {{ max-width: 960px; margin: 0 auto; padding: 20px 18px 36px; display: flex; flex-direction: column; gap: 16px; }}
.head {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; border-bottom: 1px solid var(--line); padding-bottom: 12px; }}
.head h1 {{ margin: 0; font: 600 1.25rem/1.2 var(--sans); }}
.sub {{ color: var(--mut); font-size: 0.88rem; margin-top: 4px; }}
.chip {{ font: 600 0.72rem/1 var(--mono); letter-spacing: .12em; text-transform: uppercase; padding: 6px 9px; border: 1px solid var(--line2); }}
.chip.amb {{ color: var(--amb); border-color: rgba(255,181,71,.55); background: rgba(255,181,71,.08); }}
.chip.ok {{ color: var(--now); border-color: rgba(200,243,246,.45); background: rgba(200,243,246,.07); }}
.pnl {{ position: relative; padding: 14px 16px; background: var(--panel); border: 1px solid var(--line); }}
.pnl::before {{ content: ""; position: absolute; inset: -1px; pointer-events: none; --k: var(--line2);
  background:
    linear-gradient(var(--k), var(--k)) top left / 10px 1px, linear-gradient(var(--k), var(--k)) top left / 1px 10px,
    linear-gradient(var(--k), var(--k)) top right / 10px 1px, linear-gradient(var(--k), var(--k)) top right / 1px 10px,
    linear-gradient(var(--k), var(--k)) bottom left / 10px 1px, linear-gradient(var(--k), var(--k)) bottom left / 1px 10px,
    linear-gradient(var(--k), var(--k)) bottom right / 10px 1px, linear-gradient(var(--k), var(--k)) bottom right / 1px 10px;
  background-repeat: no-repeat; }}
.ph {{ display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }}
.lbl {{ margin: 0; font: 600 0.72rem/1 var(--mono); letter-spacing: .16em; text-transform: uppercase; color: var(--lbl); }}
.rule {{ flex: 1; height: 1px; background: var(--line); }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; }}
.kpi {{ padding: 10px 12px; border: 1px solid var(--line); background: rgba(120,200,210,.02); }}
.kpi .k {{ font: 600 0.7rem var(--mono); letter-spacing: .12em; text-transform: uppercase; color: var(--dim); }}
.kpi .v {{ font: 600 1.35rem/1.25 var(--mono); color: var(--now); margin-top: 4px; }}
.kpi .v.r {{ color: var(--red); }}
.kpi .d {{ color: var(--mut); font-size: 0.82rem; margin-top: 2px; }}
.leg {{ display: flex; gap: 16px; flex-wrap: wrap; font: 0.78rem var(--mono); color: var(--mut); margin-bottom: 6px; }}
.sw {{ display: inline-block; width: 10px; height: 3px; vertical-align: middle; margin-right: 5px; }}
.sw.r {{ background: var(--red); }} .sw.c {{ background: var(--now); }} .sw.a {{ background: var(--amb); }}
.sw.v {{ background: var(--vio); }} .sw.t {{ background: var(--ok); }}
svg {{ width: 100%; height: auto; display: block; }}
table {{ width: 100%; border-collapse: collapse; font: 0.86rem var(--mono); }}
th, td {{ text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line); }}
th {{ color: var(--lbl); font-size: 0.74rem; text-transform: uppercase; letter-spacing: .1em; }}
.code {{ margin: 0; padding: 10px; background: rgba(120,200,210,.03); border: 1px solid var(--line); font: 0.78rem/1.45 var(--mono); color: var(--mut); overflow-x: auto; }}
.foot {{ color: var(--dim); font-size: 0.78rem; }}
</style>
</head>
<body>
<main>
  <header class="head">
    <div>
      <h1>{html.escape(title)}</h1>
      <div class="sub">Unified scoring path (same loss &amp; detection code for physical and overlaid/simulated runs).</div>
    </div>
    <span class="chip {origin_cls}">DATA: {html.escape(origin)}</span>
  </header>

  <section class="kpis">
    <div class="kpi">
      <div class="k">Out-of-tolerance fiber</div>
      <div class="v">{after_score['bad_mm']:.1f} mm</div>
      <div class="d">Before: {before_score['bad_mm']:.1f} mm · Saved {cmp['bad_mm_saved']:.1f} mm ({cmp['bad_mm_reduction_pct']:.1f}%)</div>
    </div>
    <div class="kpi">
      <div class="k">Time to detect</div>
      <div class="v">{a_ttd}</div>
      <div class="d">Before: {b_ttd}</div>
    </div>
    <div class="kpi">
      <div class="k">False alarms</div>
      <div class="v {'r' if after_score['false_alarms'] > 0 else ''}">{after_score['false_alarms']}</div>
      <div class="d">Before: {before_score['false_alarms']}</div>
    </div>
    <div class="kpi">
      <div class="k">Target tolerance</div>
      <div class="v">{(after_score['target_mm'] or 0.35):.2f} mm ±10%</div>
      <div class="d">Origin: {html.escape(origin)}</div>
    </div>
  </section>

  <section class="pnl">
    <div class="ph"><h2 class="lbl">Fiber diameter — Run 1 (Before) vs. Run 2 (After)</h2><span class="rule"></span><span class="chip {origin_cls}">{html.escape(origin)}</span></div>
    <div class="leg">
      <span><i class="sw r"></i>Before ({html.escape(before_score['label'])})</span>
      <span><i class="sw c"></i>After ({html.escape(after_score['label'])})</span>
      <span><i class="sw a"></i>Fault onset</span>
    </div>
    {_svg_diameter_chart(before_rows, after_rows, before_score, after_score)}
  </section>

  <section class="pnl">
    <div class="ph"><h2 class="lbl">Spool PWM, Spool RPM &amp; Heater Duty</h2><span class="rule"></span><span class="chip {origin_cls}">{html.escape(origin)}</span></div>
    <div class="leg">
      <span><i class="sw a"></i>Spool duty (%)</span>
      <span><i class="sw t"></i>Spool speed (RPM)</span>
      <span><i class="sw v"></i>Heater duty (%)</span>
    </div>
    {_svg_telemetry_chart(before_rows, before_score.get('onset_s'))}
  </section>

  <section class="pnl">
    <div class="ph"><h2 class="lbl">Rule Graduation Summary (Run 1 → Run 2)</h2><span class="rule"></span></div>
    {_svg_kpi_bars(before_score, after_score)}
    <table>
      <thead>
        <tr><th>Metric</th><th>Run 1 (Before)</th><th>Run 2 (After)</th><th>Delta</th></tr>
      </thead>
      <tbody>
        <tr><td>Run label</td><td>{html.escape(before_score['label'])}</td><td>{html.escape(after_score['label'])}</td><td>—</td></tr>
        <tr><td>Data provenance</td><td>{html.escape(before_score['data_origin'])}</td><td>{html.escape(after_score['data_origin'])}</td><td>—</td></tr>
        <tr><td>Out-of-tolerance fiber (bad_mm)</td><td>{before_score['bad_mm']:.1f} mm ({before_score['bad_pct']:.1f}%)</td><td>{after_score['bad_mm']:.1f} mm ({after_score['bad_pct']:.1f}%)</td><td>-{cmp['bad_mm_saved']:.1f} mm</td></tr>
        <tr><td>Time to detect</td><td>{b_ttd}</td><td>{a_ttd}</td><td>{'—' if cmp['detect_delta_s'] is None else f"{cmp['detect_delta_s']:+.1f} s"}</td></tr>
        <tr><td>False alarms</td><td>{before_score['false_alarms']}</td><td>{after_score['false_alarms']}</td><td>{cmp['false_alarm_delta']:+d}</td></tr>
        <tr><td>Actions after onset</td><td>{before_score['actions_after']}</td><td>{after_score['actions_after']}</td><td>{after_score['actions_after'] - before_score['actions_after']:+d}</td></tr>
      </tbody>
    </table>
  </section>
  {rule_block}
  <footer class="foot">Generated by scripts/score_and_plot.py · Self-contained dark Jarvis instrument panel · Origin: {html.escape(origin)}</footer>
</main>
</body>
</html>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--before", required=True, help="Run 1 (Before) flat 2 Hz CSV")
    ap.add_argument("--after", help="Run 2 (After) flat 2 Hz CSV (optional if --rule is given)")
    ap.add_argument("--rule", help="Optional JSON rule file to replay against --before to produce After")
    ap.add_argument("--onset", type=float, help="Fault onset time in seconds (defaults to sidecar JSON)")
    ap.add_argument("--origin", help="Override data provenance label (PHYSICAL or SIMULATED / OVERLAID)")
    ap.add_argument("--title", default="FrED Copilot — Before vs. After & Rule Graduation")
    ap.add_argument("--out", required=True, help="Output self-contained HTML report path")
    args = ap.parse_args()

    rule_obj = None
    policy = None
    if args.rule:
        raw = json.loads(Path(args.rule).read_text(encoding="utf-8"))
        rule_obj = raw["rules"][0] if isinstance(raw, dict) and isinstance(raw.get("rules"), list) else raw
        policy = tiered_policy([rule_obj])

    before_score, before_rows = score_csv(
        args.before, onset_s=args.onset, data_origin=args.origin, label="Run 1 (Before)"
    )
    if args.after:
        after_score, after_rows = score_csv(
            args.after, onset_s=args.onset, data_origin=args.origin, label="Run 2 (After)", policy=policy
        )
    elif policy is not None:
        after_score, after_rows = score_csv(
            args.before, onset_s=args.onset, data_origin=args.origin, label="Run 2 (With Graduated Rule)", policy=policy
        )
    else:
        raise SystemExit("Provide --after or --rule.")

    report = render_report_html(before_score, after_score, before_rows, after_rows, title=args.title, rule=rule_obj)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    summary = compare_runs(before_score, after_score)
    print(json.dumps({
        "out": str(out_path),
        "origin": after_score["data_origin"],
        "before_bad_mm": before_score["bad_mm"],
        "after_bad_mm": after_score["bad_mm"],
        "bad_mm_saved": summary["bad_mm_saved"],
        "before_ttd_s": before_score["time_to_detect_s"],
        "after_ttd_s": after_score["time_to_detect_s"],
        "after_false_alarms": after_score["false_alarms"],
    }, indent=2))


if __name__ == "__main__":
    main()

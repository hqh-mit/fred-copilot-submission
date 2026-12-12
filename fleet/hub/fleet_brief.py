"""The fleet data as the 27B reads it: one short line for a healthy Pi, more only where something is wrong or running.

Why: the cluster reads about 1.4 words a second, and everything it reads also takes memory (34 kB a word). The
full data (tier3.gather) made a 3,700-word question that took 34 minutes to read (8 Dec 2026).
"""
from __future__ import annotations

HOT_PI_C = 80
MAX_EVENTS = 6
RUN_CHANNELS = ("temp_c", "heater_duty", "spool_rpm", "spool_duty", "spool_err_rpm", "spool_ma", "fan_pct",
                "diameter_mm", "d_ratio")


def _n(v) -> str:
    return "?" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _problems(m: dict) -> list[str]:
    out = []
    if m.get("status") != "online":
        out.append(f"{m.get('status')}, last report {_n(m.get('seconds_since_report'))} s ago")
    # "_since_boot" heat flags are normal on these uncooled Pis; low power is not.
    out += [f for f in m.get("power_flags") or [] if f.endswith("_now") or f == "undervolt_since_boot"]
    if (m.get("cpu_temp_c") or 0) >= HOT_PI_C:
        out.append(f"Pi at {m['cpu_temp_c']:.0f} C")
    if m.get("camera") is False:
        out.append("camera missing")
    core = m.get("core")
    if m.get("role") == "FrED machine" and not core:
        out.append("no fred-core data")
    if core and core.get("state") == "tripped":
        out.append("safety trip")
    return out


def machine_line(m: dict) -> str:
    bad = _problems(m)
    parts = ["PROBLEM: " + ", ".join(bad) if bad else "healthy"]
    if m.get("role") != "FrED machine":
        return parts[0] + " (hub)"
    core = m.get("core") or {}
    if core:
        parts.append(str(core.get("state")))
        if core.get("mode") not in (None, "normal"):
            parts.append(f"mode {core['mode']}")
    if m.get("app_running"):
        parts.append("stock app running")
    temp = core.get("temp_c", m.get("extruder_temp_c"))
    hour = next((v for k, v in m.items() if k.startswith("last_") and isinstance(v, dict) and "samples" in v), {})
    span = hour.get("extruder_temp_c")
    parts.append(f"extruder {_n(temp)} C" + (f" (last hour {_n(span['min'])} to {_n(span['max'])})" if span else ""))
    live = ("heater_pct", "fan_pct", "spool_pct", "extruder_rpm")
    if any(core.get(k) for k in live):
        parts.append(" ".join(f"{k} {_n(core.get(k))}" for k in live + ("spool_rpm", "diameter_mm")))
    want = core.get("desired") or {}
    if want:
        parts.append(f"set {_n(want.get('temp_c'))} C, fan {_n(want.get('fan_pct'))}%, spool {_n(want.get('spool_pct'))}%,"
                     f" extruder {_n(want.get('extruder_rpm'))} rpm, target {_n(want.get('target_diam_mm'))} mm")
    if core:
        parts.append("tier2 on" if core.get("tier2_enabled") else "tier2 off")
    return "; ".join(parts)


def run_line(r: dict) -> str:
    """One run: each channel as start->end, plus what the machine itself noticed (not the buttons people pressed)."""
    first, last = r.get("steady") or {}, r.get("tail") or {}
    # The names the instructions use stay whole: a proposed rule quotes run_id back as its source_run.
    parts = [f"{r.get('pi')} run_id {r.get('run_id', '?')}, {_n(r.get('duration_s'))} s"]
    if r.get("target_mm"):
        parts.append(f"target_mm {_n(r['target_mm'])}")
    for k in RUN_CHANNELS:
        a, b = first.get(k), last.get(k)
        if a is not None or b is not None:
            parts.append(f"{k} {_n(a)}" if a == b else f"{k} {_n(a)}->{_n(b)}")
    if first.get("diameter_mm") is None and last.get("diameter_mm") is None:
        parts.append("no diameter reading")
    if r.get("total_mm"):
        parts.append(f"bad_mm {_n(r.get('bad_mm'))} of total_mm {_n(r.get('total_mm'))}")
    for k in ("healthy", "data_origin", "synthetic", "operator_note"):
        if k in r:
            parts.append(f"{k}: {r[k]}")
    notes = [e for e in r.get("events") or [] if ":switched:" not in e] + list(r.get("actions") or [])
    return "; ".join(parts + notes)


def event_lines(events: list[dict]) -> list[str]:
    """Newest first. The same thing on several Pis is one line; a "sent" with a result is dropped."""
    answered = {(e.get("pi"), e.get("action")) for e in events if e.get("ok") is not None}
    groups: dict[tuple, list] = {}
    for e in events:
        if e.get("action") == "tier3_run":
            continue
        if e.get("ok") is None and (e.get("pi"), e.get("action")) in answered:
            continue
        ok = "no reply yet" if e.get("ok") is None else "ok" if e["ok"] else "FAILED"
        key = (round(e.get("minutes_ago") or 0), e.get("action"), e.get("by"), ok, e.get("detail") or "")
        pis = groups.setdefault(key, [])
        if e.get("pi") not in pis:
            pis.append(e.get("pi"))
    out = []
    for (ago, action, by, ok, detail), pis in groups.items():
        if len(out) < MAX_EVENTS or ok == "FAILED":
            out.append(f"{ago} min ago: {action} on {', '.join(str(p) for p in pis)} by {by}, {ok}"
                       + (f" ({detail})" if detail else ""))
    return out


def brief(ctx: dict) -> dict:
    """The same top-level keys as tier3.gather (the instructions name them), with each entry as one line."""
    out = dict(ctx)
    out["machines"] = {pi: machine_line(m) for pi, m in (ctx.get("machines") or {}).items()}
    out["recent_runs"] = [run_line(r) for r in ctx.get("recent_runs") or []]
    out["recent_events"] = event_lines(ctx.get("recent_events") or [])
    return out

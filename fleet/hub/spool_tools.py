"""The spool card's tools: host-pi does the arithmetic, the model gets one short line per tool, never a log.

Given with the question: which signals work (signals) and the current comparison (compare). On request, at most
MAX_CALLS times: try_rule and show_rows.
"""
from __future__ import annotations

import math
import re
import statistics

WINDOW_S = 5.0               # a rule judges the median of this long (2 Hz readings)
MIN_STEP_MA = 5.0            # the simple threshold's smallest change (a chosen floor, not measured)
MAX_CALLS = 2                # tool requests per question: each one costs another slow read
SHOWN = 10                   # readings show_rows gives


def medians(ma: list) -> list:
    """The 5 s medians a rule would see."""
    k = int(round(WINDOW_S * 2))
    return [statistics.median(ma[i:i + k]) for i in range(max(1, len(ma) - k + 1))]


def stats(rows: list[dict]) -> dict:
    ma = [r["spool_ma"] for r in rows if r.get("spool_ma") is not None]
    ordered, meds = sorted(ma), medians(ma)
    rpm = [r["spool_rpm"] for r in rows if r.get("spool_rpm") is not None]
    return {
        "n": len(ma),
        "secs": round(rows[-1]["t_s"] - rows[0]["t_s"] + 0.5),
        "duty": round(statistics.median(r["spool_duty"] for r in rows), 1),
        "ma_med": round(statistics.median(ma), 1),
        "ma_p5": round(ordered[int(0.05 * (len(ordered) - 1))], 1),
        "ma_p95": round(ordered[int(math.ceil(0.95 * (len(ordered) - 1)))], 1),
        "ma_max": round(ordered[-1], 1),
        "ma_lo": round(min(meds), 1),
        "ma_hi": round(max(meds), 1),
        "rpm_med": round(statistics.median(rpm), 1) if rpm else 0.0,
    }


# ------------------------------------------------------------------ given with the question
def signals(recordings: list[tuple[str, dict]]) -> str:
    counts = [s["n"] for _, s in recordings]
    speed = ("reads 0: ignore speed" if not any(s["rpm_med"] for _, s in recordings)
             else ", ".join(f"{name} {s['rpm_med']:.0f} rpm" for name, s in recordings))
    return (f"Signals: current sensor working ({min(counts)} or more readings each). Speed encoder: {speed}. "
            f"Heater off. Spool power {recordings[0][1]['duty']:.0f} % in all.")


def compare(normals: list[tuple[str, dict]], now: dict) -> list[str]:
    line = ("{name}: median {ma_med:.0f} mA, 90 % of readings {ma_p5:.0f} to {ma_p95:.0f}, highest {ma_max:.0f}, "
            "5 s medians {ma_lo:.0f} to {ma_hi:.0f}.")
    out = [line.format(name=name, **s) for name, s in [*normals, ("now", now)]]
    base = statistics.mean(s["ma_med"] for _, s in normals)
    diff = now["ma_med"] - base
    share = f" ({100 * diff / base:+.0f} %)" if abs(base) >= 5 else ""
    tail = f"now minus normal: {diff:+.0f} mA{share}."
    if len(normals) > 1:
        meds = [s["ma_med"] for _, s in normals]
        tail += f" The normal recordings differ from each other by {max(meds) - min(meds):.0f} mA."
    return out + [tail]


def card_text(pi: str, normals: list[tuple[str, dict]], now: dict, simulated: bool) -> str:
    """The only data the model reads without asking."""
    source = "SIMULATED numbers, not a real machine." if simulated else "Real sensor readings."
    return "\n".join([f"{pi}. {source}", signals([*normals, ("now", now)]), *compare(normals, now)])


def threshold(normals: list[tuple[str, dict]], now: dict) -> bool:
    """The plain check the model is compared with: "now" differs if its median is MIN_STEP_MA or more from the
    normal ones and none of its 5 s medians fall inside their range."""
    base = statistics.mean(s["ma_med"] for _, s in normals)
    lo, hi = min(s["ma_lo"] for _, s in normals), max(s["ma_hi"] for _, s in normals)
    return abs(now["ma_med"] - base) >= MIN_STEP_MA and (now["ma_lo"] > hi or now["ma_hi"] < lo)


# ------------------------------------------------------------------ on request
def try_rule(series: list, op, value) -> str:
    if op not in (">", "<") or isinstance(value, bool) or not isinstance(value, (int, float)):
        return 'try_rule needs "op" ">" or "<" and a number "value" in mA.'
    parts = []
    for name, ma in series:
        meds = medians(ma)
        hits = sum((m > value) if op == ">" else (m < value) for m in meds)
        parts.append(f"{name} {hits} of {len(meds)}")
    return f"Rule 5 s median {op} {value:g} mA fires in these windows: {', '.join(parts)}."


def show_rows(series: list, which) -> str:
    want = "now" if which == "now" else "normal"
    name, ma = next((n, v) for n, v in series if n.startswith(want))
    start = max(0, (len(ma) - SHOWN) // 2)
    shown = " ".join(f"{v:.0f}" for v in ma[start:start + SHOWN])
    return f"{name}, {SHOWN} readings in a row from the middle, half a second apart, mA: {shown}."


def used(messages: list) -> list[str]:
    """The tools the model has asked for so far, from the conversation."""
    asked = (m["content"] for m in messages if m["role"] == "assistant")
    return [(re.search(r'"tool"\s*:\s*"(\w{1,20})', c) or [None, "?"])[1] for c in asked]


def next_turn(card: dict, messages: list, reply: str, obj) -> list | None:
    """The conversation with the tool's answer added, or None when the reply is the final answer."""
    if not isinstance(obj, dict) or "tool" not in obj or len(used(messages)) >= MAX_CALLS:
        return None
    name = str(obj.get("tool"))[:20]
    if name == "try_rule":
        result = try_rule(card["series"], obj.get("op"), obj.get("value"))
    elif name == "show_rows":
        result = show_rows(card["series"], obj.get("which"))
    else:
        result = "No such tool."
    left = MAX_CALLS - len(used(messages)) - 1
    result += f" Tool requests left: {left}." if left else " No tool requests left: answer now."
    return [*messages, {"role": "assistant", "content": reply}, {"role": "user", "content": result}]

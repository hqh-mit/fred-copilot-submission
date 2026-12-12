"""Training rows for the non-LLM tier-2 baseline (decision tree), from the fault simulator.

    nice -n 10 python3 gen_train.py [--runs 4000] [--workers 4] [--seed 2026]

Features and label rule follow FEATURES.md exactly (the contract with train_eval.py).
Writes train.csv and train_summary.txt next to this file. Standard library only.
Deterministic: run i uses simulator seed i and random.Random(f"{master}-{i}") for its draws.
"""
import argparse
import csv
import math
import multiprocessing as mp
import random
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "sim"))
from fault_sim import ACTIONS, FAULTS, Fault, simulate  # noqa: E402

FEATURES = ["d_ratio", "spread", "zero_frac", "setpoint_c", "set_minus_recipe", "t1_minus_set",
            "t2_minus_set", "duty", "feed_rpm", "spool_set", "spool_err", "fan_pct", "hand_ratio"]
COLUMNS = ["run", "t_end", "fault", "severity", "label"] + FEATURES
BLANKABLE = ["spread", "zero_frac", "spool_err", "duty", "t2_minus_set"]
BLANK_SHARE = 0.30
HAND_SHARE = 0.50
T_ENDS = [190.0, 500.0, 700.0, 900.0]
ONSET, DURATION, WINDOW = 200.0, 900.0, 40
ZERO_MM = 0.05
NAN = float("nan")


# ---------- drawing one run ----------

def draw_run(i, master):
    rng = random.Random(f"{master}-{i}")
    names = list(FAULTS)
    fault = names[i % len(names)]  # equal counts; order mixed by the per-run draws below
    sign = lambda: rng.choice((-1, 1))
    if fault == "none":
        sev = 0.0
    elif fault == "fan_blocked":
        sev = rng.uniform(0.5, 0.95)
    elif fault == "heater_offset":
        sev = rng.uniform(20, 30) if rng.random() < 0.20 else sign() * rng.uniform(8, 25)
    elif fault == "feedstock":
        sev = sign() * rng.uniform(0.03, 0.10)
    elif fault in ("feed_slip", "spool_slip"):
        sev = rng.uniform(0.10, 0.35)
    elif fault == "thermistor_bias":
        sev = sign() * rng.uniform(6, 40)
    elif fault == "camera_scale":
        sev = sign() * rng.uniform(0.08, 0.30)
    elif fault == "camera_dropout":
        sev = rng.uniform(0.6, 0.95)
    elif fault == "ambient_shift":
        sev = sign() * rng.uniform(4, 10)
    else:
        raise ValueError(fault)

    heater = rng.choice((90.0, 95.0, 100.0, 105.0))
    if rng.random() < 0.15:
        feed = rng.choice((0.08, 0.20))
    else:
        feed = round(rng.randint(9, 19) / 100, 2)
    if rng.random() < 0.15:
        spool = float(rng.choice((15, 50)))
    else:
        spool = float(rng.randint(16, 49))
    fan = 100.0 if rng.random() < 0.15 else float(10 * rng.randint(0, 9))
    target = round(0.35 * math.sqrt((feed / 0.12) / (spool / 31.0)), 3)
    return rng, dict(fault=fault, severity=round(sev, 4),
                     start=dict(feed_rpm=feed, spool_rpm=spool, fan_pct=fan, heater_set_c=heater),
                     target=target)


# ---------- features (FEATURES.md, simulator column) ----------

def pct(sorted_vals, q):
    """Linear-interpolation percentile (numpy's default), q in 0..100."""
    pos = (len(sorted_vals) - 1) * q / 100
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def features(win, truth_last, recipe, rng):
    target = win[-1]["target_mm"]
    good = sorted(r["diameter_mm"] for r in win if r["diameter_mm"] > ZERO_MM)
    enough = len(good) >= 4
    setpoint = win[-1]["heater_set_c"]
    spool_set = win[-1]["spool_set_rpm"]
    f = dict(
        d_ratio=statistics.median(good) / target if enough else NAN,
        spread=(pct(good, 95) - pct(good, 5)) / target if enough else NAN,
        zero_frac=sum(r["diameter_mm"] <= ZERO_MM for r in win) / len(win),
        setpoint_c=setpoint,
        set_minus_recipe=setpoint - recipe,
        t1_minus_set=statistics.median(r["temp_c"] for r in win) - setpoint,
        t2_minus_set=statistics.median(r["temp2_c"] for r in win) - setpoint,
        duty=statistics.median(r["heater_duty"] for r in win),
        feed_rpm=win[-1]["feed_rpm"],
        spool_set=spool_set,
        spool_err=statistics.median(r["spool_rpm"] for r in win) - spool_set,
        fan_pct=win[-1]["fan_pct"],
        hand_ratio=NAN,
    )
    # Fixed draw order per sample, so results do not depend on which values are NaN.
    hand_draw, hand_noise = rng.random(), rng.gauss(0, 0.01)
    if hand_draw < HAND_SHARE:
        f["hand_ratio"] = truth_last["true_diameter_mm"] * (1 + hand_noise) / target
    for k in BLANKABLE:
        if rng.random() < BLANK_SHARE:
            f[k] = NAN
    return f


# ---------- label rule (FEATURES.md) ----------

def allowed(name, value):
    a = ACTIONS[name]
    return a.low <= round(value + a.step, 3) <= a.high


def label(fault, sev, d_ratio, setpoint, recipe, true_temp, feed, spool, fan):
    """Action name, or None to drop the sample. d_ratio here is the un-blanked value."""
    blind = d_ratio != d_ratio
    in_band = (not blind) and abs(d_ratio - 1) <= 0.05
    if fault in ("none", "ambient_shift"):
        return "hold_call" if in_band else None
    if fault == "fan_blocked":
        return "fan_up" if allowed("fan_up", fan) else "hold_call"
    if fault == "heater_offset":
        if setpoint > 115:
            return "stop"
        # The machine's gate (_apply) steps the commanded setpoint, which is the recipe.
        name = "heater_up" if sev < 0 else "heater_down"
        return name if allowed(name, recipe) else "hold_call"
    if fault == "thermistor_bias":
        return "stop" if true_temp > 115 else "hold_call"
    if fault in ("camera_scale", "camera_dropout"):
        return "hold_call"
    if fault in ("feedstock", "feed_slip", "spool_slip"):
        if blind:
            return None
        if d_ratio > 1.05:
            return ("spool_up" if allowed("spool_up", spool) else
                    "feed_down" if allowed("feed_down", feed) else "hold_call")
        if d_ratio < 0.95:
            return ("spool_down" if allowed("spool_down", spool) else
                    "feed_up" if allowed("feed_up", feed) else "hold_call")
        return "hold_call"
    raise ValueError(fault)


# ---------- one run ----------

def one_run(args):
    i, master = args
    rng, spec = draw_run(i, master)
    res = simulate(fault=Fault(spec["fault"], severity=spec["severity"], onset=ONSET),
                   seed=i, duration=DURATION, target=spec["target"], start=spec["start"])
    recipe = spec["start"]["heater_set_c"]
    rows, dropped = [], []
    for t_end in T_ENDS:
        end = max(k for k, r in enumerate(res.log) if r["t_s"] <= t_end)
        win = res.log[end - WINDOW + 1:end + 1]
        truth_last = res.truth[end]
        feats = features(win, truth_last, recipe, rng)
        # Before onset the fault is not active yet: label (and record) it as 'none'.
        fault, sev = (spec["fault"], spec["severity"]) if t_end >= ONSET else ("none", 0.0)
        lab = label(fault, sev, feats["d_ratio"], feats["setpoint_c"], recipe, truth_last["true_temp_c"],
                    feats["feed_rpm"], feats["spool_set"], feats["fan_pct"])
        if lab is None:
            dropped.append((fault, t_end))
            continue
        rows.append(dict(run=i, t_end=t_end, fault=fault, severity=sev, label=lab, **feats))
    return rows, dropped


def fmt(v):
    if isinstance(v, float):
        return "" if v != v else f"{v:.5g}" if abs(v) >= 1e4 else f"{round(v, 5)}"
    return v


def summarize(rows, dropped, runs, seconds):
    out = [f"train.csv: {len(rows)} rows from {runs} runs ({len(dropped)} samples dropped by the label rule), "
           f"{seconds:.0f} s", "", "Rows per label:"]
    for k, n in sorted(Counter(r["label"] for r in rows).items(), key=lambda x: -x[1]):
        out.append(f"  {k:12s} {n:6d}")
    out += ["", "Rows per (fault, label):"]
    for (f, l), n in sorted(Counter((r["fault"], r["label"]) for r in rows).items()):
        out.append(f"  {f:16s} {l:12s} {n:6d}")
    out += ["", "Dropped samples per (fault, t_end):"]
    for (f, t), n in sorted(Counter(dropped).items()):
        out.append(f"  {f:16s} {t:6.0f} {n:6d}")
    out += ["", "Share NaN per feature:"]
    for k in FEATURES:
        out.append(f"  {k:18s} {sum(r[k] != r[k] for r in rows) / len(rows):.3f}")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=4000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=2026, help="master seed")
    ap.add_argument("--out", default=str(HERE / "train.csv"))
    a = ap.parse_args()
    start = time.time()
    with mp.Pool(min(a.workers, 4)) as pool:
        results = pool.map(one_run, [(i, a.seed) for i in range(a.runs)], chunksize=20)
    rows = [r for rs, _ in results for r in rs]
    dropped = [d for _, ds in results for d in ds]
    with open(a.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow([fmt(r[c]) for c in COLUMNS])
    text = summarize(rows, dropped, a.runs, time.time() - start)
    Path(a.out).with_name(Path(a.out).stem + "_summary.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()

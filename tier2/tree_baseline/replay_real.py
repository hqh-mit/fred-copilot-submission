#!/usr/bin/env python3
"""Score tier-2 policies on a REAL FrED log, offline (no hardware is touched).

Input: a flat CSV with one row per half second and the simulator's column names (sim/fault_sim.py LOG_COLUMNS):
t_s, temp_c, heater_set_c, heater_duty, feed_rpm, spool_set_rpm, spool_rpm, fan_pct, diameter_mm, target_mm
(temp2_c, ambient_c, spool_duty optional). Plus an events sheet you write at the machine:

    events.csv:  t_s,event,expected
                 0,steady,no_change
                 300,fan covered (cardboard, about 80%),fan_up
                 600,fan uncovered,no_change

`expected` is what the team says tier 2 should do from that moment on (an action from the list, no_change,
hold_call or stop). The script walks the log in 20 s windows (every 5 s), asks the tree and the tier-1 rule table
what they would do, and compares with `expected`. It never sends anything to a machine.

    python3 replay_real.py LOG.csv EVENTS.csv --recipe 95 [--out report.md]

A recorded log cannot respond to an action, so this measures detection and choice, not whether the fix works.
"""
import argparse, csv, collections, sys
from pathlib import Path

import train_eval_v2 as v2
import gen_train
from closed_loop import NoDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sim"))
from fault_sim import rules

NUMERIC = ("t_s", "temp_c", "temp2_c", "ambient_c", "heater_set_c", "heater_duty", "feed_rpm", "spool_set_rpm",
           "spool_rpm", "spool_duty", "fan_pct", "diameter_mm", "target_mm")


def load_log(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            row = {k: float(r[k]) for k in NUMERIC if r.get(k) not in (None, "")}
            row.setdefault("temp2_c", row["temp_c"])  # one thermistor: the rule table's disagreement check stays quiet
            rows.append(row)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log")
    ap.add_argument("events")
    ap.add_argument("--recipe", type=float, required=True, help="heater setpoint on the run sheet, C")
    ap.add_argument("--out")
    a = ap.parse_args()
    rows = load_log(a.log)
    events = sorted(({"t_s": float(e["t_s"]), "event": e["event"], "expected": e["expected"]}
                     for e in csv.DictReader(open(a.events))), key=lambda e: e["t_s"])
    model, depth = v2.fit_tree()
    out, tally = [], collections.Counter()
    for end in range(40, len(rows) + 1, 10):
        win = rows[end - 40:end]
        t = win[-1]["t_s"]
        ev = [e for e in events if e["t_s"] <= t]
        if not ev:
            continue
        f = gen_train.features(win, None, a.recipe, NoDraw())
        tree = model.predict([[f[k] for k in v2.FEATURES]])[0]
        rule = rules(rows[:end]) or "no_change"
        exp = ev[-1]["expected"]
        tally["tree"] += tree == exp
        tally["rules"] += rule == exp
        tally["n"] += 1
        out.append(f"| {t:.0f} | {ev[-1]['event']} | {exp} | {tree} | {rule} | {f['d_ratio']:.3f} |")
    n = max(tally["n"], 1)
    lines = [f"# Replay of {Path(a.log).name} (REAL log, offline)", "",
             f"Tree (v2, depth {depth}) matches the team's expected action in {tally['tree']}/{tally['n']} windows "
             f"({100*tally['tree']/n:.0f}%); tier-1 rule table {tally['rules']}/{tally['n']} "
             f"({100*tally['rules']/n:.0f}%).", "",
             "| t, s | event | expected | tree | rules | diameter / target |", "|---|---|---|---|---|---|"] + out
    text = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()

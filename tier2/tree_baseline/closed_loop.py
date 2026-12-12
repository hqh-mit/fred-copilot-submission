#!/usr/bin/env python3
"""Closed-loop test: does the tree's action actually fix the fault in the simulator?

Each policy drives a simulated FrED for 15 minutes (fault starts at 200 s). It is asked once per simulated second,
like `sim/fault_sim.py compare`, and every answer goes through the simulator's gate (_apply: action list, limits, wait
times). A hold_call or stop ends the policy's control for that run (a person is called). Policies:
- none:  never acts.
- rules: the tier-1 rule table in sim/fault_sim.py (`rules`).
- tree:  the v2 decision tree (train_eval_v2.fit_tree), on the same 20 s window the training rows used, with the run
         sheet's setpoint known and no caliper reading. Same settle guard as `rules`: no new answer until 20 s after
         any setting changed. A predicted step that would leave its limits becomes hold_call (as in the label rule).

Two test sets, simulator seeds never used for training (training used 0-3999):
- standard: the 10 simulator faults at their default size, default settings, 20 seeds each (50000+).
- random:   400 runs drawn the way gen_train.py draws training runs (random size, sign and settings), seeds 60000+.

Metric (fault_sim.score): fiber length wound after onset whose true diameter is more than 10% off target. Plus breaks,
calls (hold_call/stop) after onset, false alarms (call or action before onset), and actions rejected by the gate.
SIMULATED: this tests the tree against the simulator it was trained on; it is not evidence about a real FrED.

    python3 closed_loop.py [--workers 6]
Writes closed_loop.md and closed_loop_runs.csv.
"""
import argparse, csv, math, statistics, collections, multiprocessing as mp, random, sys, time
from pathlib import Path
import numpy as np

import train_eval_v2 as v2
import gen_train
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sim"))
from fault_sim import ACTIONS, FAULTS, Fault, simulate, score, rules

W = Path(__file__).parent
ONSET, DURATION, WINDOW = 200.0, 900.0, 40
SETTINGS = ("spool_set_rpm", "feed_rpm", "fan_pct", "heater_set_c")
POLS = ("none", "rules", "tree", "tree+rules")
TREE = None  # (children_left, children_right, feature, threshold, missing_left, leaf_class), set in main


class NoDraw:
    """Stub rng for gen_train.features: no caliper reading, nothing blanked."""
    def random(self):
        return 0.99

    def gauss(self, mu, sigma):
        return 0.0


def tree_predict(x):
    left, right, feat, thr, miss_left, leaf = TREE
    node = 0
    while left[node] != -1:
        v = x[feat[node]]
        go_left = miss_left[node] if v != v else v <= thr[node]
        node = left[node] if go_left else right[node]
    return leaf[node]


def tree_policy(recipe):
    def policy(rows):
        if len(rows) < WINDOW:
            return None
        win = rows[-WINDOW:]
        if any(r[s] != win[-1][s] for r in win for s in SETTINGS):
            return None  # wait for the last change to reach the camera (same guard as `rules`)
        f = gen_train.features(win, None, recipe, NoDraw())
        name = tree_predict([f[k] for k in v2.FEATURES])
        if name == "no_change":
            return None
        a = ACTIONS.get(name)
        if a is not None:
            col = {"spool_rpm": "spool_set_rpm"}.get(a.setting, a.setting)
            if not a.low <= round(win[-1][col] + a.step, 3) <= a.high:
                return "hold_call"
        return name
    return policy


def tree_then_rules(recipe, calls):
    """The tree decides; after it calls a person (hold_call), the tier-1 rule table keeps correcting the diameter
    until the person arrives, instead of every setting freezing. A stop still stops everything."""
    tree = tree_policy(recipe)

    def policy(rows):
        if calls:
            return rules(rows) if rules(rows) != "hold_call" else None
        name = tree(rows)
        if name == "hold_call":
            calls.append(rows[-1]["t_s"])
            return None
        return name
    return policy


def one(job):
    suite, i, fault, sev, start, target, pol = job
    recipe = start["heater_set_c"] if start else 95.0
    calls = []
    policy = {"none": None, "rules": rules, "tree": tree_policy(recipe),
              "tree+rules": tree_then_rules(recipe, calls)}[pol]
    res = simulate(fault=Fault(fault, severity=sev, onset=ONSET), policy=policy, seed=i, duration=DURATION,
                   target=target, start=start)
    s = score(res)
    before = [a for a in res.actions if a["t_s"] < ONSET]
    after = [a for a in res.actions if a["t_s"] >= ONSET]
    first = next((a["t_s"] - ONSET for a in after if a["result"] == "done"), None)
    return dict(suite=suite, seed=i, fault=fault, severity=sev, policy=pol, bad_mm=s["bad_mm_true"],
                broke=s["broke"], called=int(any(a["action"] in ("hold_call", "stop") for a in after)
                                             or any(t >= ONSET for t in calls)),
                stopped=int(any(a["action"] == "stop" for a in after)),
                false_alarm=int(any(a["action"] in ("hold_call", "stop") or a["result"] == "done" for a in before)
                                or any(t < ONSET for t in calls)),
                actions=s["actions"], rejected=sum(a["result"] != "done" for a in res.actions),
                first_action_s="" if first is None else round(first, 1),
                acts=" ".join(f"{a['t_s']:.0f}:{a['action']}" + ("" if a["result"] == "done" else "(x)")
                              for a in res.actions[:12]))


def jobs():
    out = []
    for k, name in enumerate(FAULTS):
        for j in range(20):
            for pol in POLS:
                out.append(("standard", 50000 + 100 * k + j, name, None, None, 0.35, pol))
    for i in range(400):
        _, spec = gen_train.draw_run(i, "closed-loop-test")
        for pol in POLS:
            out.append(("random", 60000 + i, spec["fault"], spec["severity"], spec["start"], spec["target"], pol))
    return out


def init(tree):
    global TREE
    TREE = tree


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    model, depth = v2.fit_tree()
    t = model.tree_
    leaf = [model.classes_[int(np.argmax(t.value[n][0]))] for n in range(t.node_count)]
    tree = (t.children_left.tolist(), t.children_right.tolist(), t.feature.tolist(), t.threshold.tolist(),
            [bool(v) for v in t.missing_go_to_left], leaf)
    # Check the hand-walked tree against sklearn on the training rows.
    init(tree)
    X, _, _ = v2.load_train()
    agree = np.mean([tree_predict(list(x)) == p for x, p in zip(X[:3000], model.predict(X[:3000]))])
    assert agree == 1.0, agree

    t0 = time.time()
    js = jobs()
    with mp.Pool(a.workers, initializer=init, initargs=(tree,)) as pool:
        rows = pool.map(one, js, chunksize=4)
    with open(W / "closed_loop_runs.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    report(rows, depth, time.time() - t0)


def report(rows, depth, secs):
    acting = ("rules", "tree", "tree+rules")
    L = ["# Closed-loop test of the tier-2 tree in the fault simulator (SIMULATED)", "",
         f"v2 decision tree (depth {depth}) vs the tier-1 rule table vs doing nothing. 15-minute runs, fault at 200 s, "
         "policy asked once per second, every answer checked by the simulator's gate. "
         f"{len(rows)} runs in {secs/60:.1f} min. **Simulated: the tree is tested on the simulator it was trained on.**",
         "", "Policies: **none** never acts; **rules** = tier-1 rule table (sim/fault_sim.py); **tree** = v2 tree, and "
         "a hold_call freezes every setting until the person comes; **tree+rules** = the tree decides, and after it "
         "calls a person the rule table keeps correcting the diameter.", "",
         "Bad fiber = metres wound after the fault started whose true diameter is more than 10% off target "
         "(lower is better). Calls = runs where the policy called a person (hold_call or stop) after onset. "
         "Early = runs where it called or changed a setting before the fault started (with random settings the "
         "starting diameter can already be off target, so not every early action is a false alarm).", ""]
    for suite, title in (("standard", "Standard faults (default size and settings, 20 seeds each)"),
                         ("random", "Random faults (400 draws like the training runs, different seeds)")):
        R = [r for r in rows if r["suite"] == suite]
        L += [f"## {title}", "", "| Fault | runs | bad fiber, m: none / rules / tree / tree+rules "
              "| calls: rules / tree | stops: tree | early: rules / tree |", "|---|---|---|---|---|---|---|"]
        groups = [(f, [r for r in R if r["fault"] == f]) for f in FAULTS] + [("**all**", R)]
        for f, G in groups:
            g = {p: [r for r in G if r["policy"] == p] for p in POLS}
            if not g["none"]:
                continue
            m = " / ".join(f"{statistics.fmean(r['bad_mm'] for r in g[p]) / 1000:.2f}" for p in POLS)
            cnt = lambda k, ps: " / ".join(str(sum(r[k] for r in g[p])) for p in ps)
            L.append(f"| {f} | {len(g['none'])} | {m} | {cnt('called', ('rules', 'tree'))} | "
                     f"{cnt('stopped', ('tree',))} | {cnt('false_alarm', ('rules', 'tree'))} |")
        key = lambda r: (r["seed"], r["fault"])
        rb = {key(r): r["bad_mm"] for r in R if r["policy"] == "rules"}
        for p in ("tree", "tree+rules"):
            T = [r for r in R if r["policy"] == p]
            better = sum(r["bad_mm"] < rb[key(r)] - 50 for r in T)
            worse = sum(r["bad_mm"] > rb[key(r)] + 50 for r in T)
            L.append(f"\n{p} vs rules, run by run (same machine, same noise): better in {better}, worse in {worse}, "
                     f"within 5 cm in {len(T) - better - worse} of {len(T)}.")
        L.append("")
    L += ["Files: closed_loop_runs.csv (every run, with the first 12 actions; (x) = rejected by the gate)."]
    (W / "closed_loop.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

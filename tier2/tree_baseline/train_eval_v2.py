#!/usr/bin/env python3
"""Tree baseline on the v2 answer key (council + Hung's choices, 4 Dec 2026).

Changes from train_eval.py (v1), all taken from docs/design-memos/fred-answer-key/SYNTHESIS.md section 5:
- Hung 1: a healthy-looking run is `no_change` (leave settings, keep watching), not hold_call.
- Hung 2: a real FrED has one thermistor, so the tree loses the second-thermistor feature (t2_minus_set).
- Hung 4: a feed losing grip -> call. In the simulator the tree cannot see grip loss, so only the old fallback
  (feed_up when spool_down is at its limit) becomes hold_call; thin fiber with no visible slip stays spool_down.
- Hung 5: a heater setpoint that moved by itself -> hold_call (above 115 C it stays stop).
Training rows are train.csv relabelled by these rules (no new simulator runs). The 5 new v2 question types
(thermistor out/open, spool build-up, fiber break, camera step) are not in the simulator, so they are scored
separately. Writes results_v2.md and predictions_v2.csv. Needs numpy and scikit-learn.
"""
import csv, json, math, collections
from pathlib import Path
import numpy as np
from sklearn.tree import DecisionTreeClassifier, export_text
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold, cross_val_score

import train_eval as v1

W = Path(__file__).parent
DATA = v1.DATA
FEATURES = [f for f in v1.FEATURES if f != "t2_minus_set"]
LOG_ONLY = [f for f in FEATURES if f not in ("set_minus_recipe", "hand_ratio")]
NEW_TYPES = {"thermistor_out", "thermistor_open", "spool_buildup", "fiber_break", "camera_step"}
SEED = 0


def relabel(fault, label, d_ratio):
    """v1 label -> v2 label (rules in the module docstring)."""
    in_band = not math.isnan(d_ratio) and abs(d_ratio - 1) <= 0.05
    if fault in ("none", "ambient_shift") and label == "hold_call":
        return "no_change"
    if fault in ("feedstock", "feed_slip", "spool_slip") and label == "hold_call" and in_band:
        return "no_change"
    if fault == "heater_offset" and label in ("heater_up", "heater_down"):
        return "hold_call"
    if fault == "feed_slip" and label == "feed_up":
        return "hold_call"
    return label


def load_train():
    rows = list(csv.DictReader(open(W / "train.csv")))
    X = np.array([[v1.num(r[f]) for f in FEATURES] for r in rows])
    y = np.array([relabel(r["fault"], r["label"], v1.num(r["d_ratio"])) for r in rows])
    groups = np.array([int(r["run"]) for r in rows])
    return X, y, groups


def load_questions():
    feats = {r["id"]: [v1.num(r[f]) for f in FEATURES]
             for r in csv.DictReader(open(W / "questions_features_v2.csv"))}
    items = [json.loads(l) for l in open(DATA / "fred_actions_v2.jsonl") if l.strip()]
    shots = [json.loads(l) for l in open(DATA / "fred_shots_v2.jsonl") if l.strip()]
    return feats, items, shots


def fit_tree(depth=None, cols=None):
    """The v2 tree used by closed_loop.py. depth=None -> the cross-validated choice."""
    X, y, groups = load_train()
    if cols is not None:
        X = X[:, [FEATURES.index(c) for c in cols]]
    if depth is None:
        depth = pick_depth(X, y, groups)[0]
    m = DecisionTreeClassifier(max_depth=depth, min_samples_leaf=10, random_state=SEED).fit(X, y)
    return m, depth


def pick_depth(X, y, groups):
    cv = GroupKFold(n_splits=5)
    scores = {d: cross_val_score(DecisionTreeClassifier(max_depth=d, min_samples_leaf=10, random_state=SEED),
                                 X, y, groups=groups, cv=cv).mean() for d in (3, 4, 5, 6, 8, 10, 12)}
    return max(scores, key=scores.get), scores


def score(name, predict_proba, classes, feats, items, cols=None):
    out = []
    for it in items:
        x = np.array([feats[it["id"]]])
        if cols is not None:
            x = x[:, cols]
        p = dict(zip(classes, predict_proba(x)[0]))
        i, scores = v1.pick(p, it["choices"])
        ok = "ABCD"[i] == it["answer"]
        out.append(dict(model=name, id=it["id"], fault=it["fault"], answer=it["answer"], pred="ABCD"[i],
                        pred_action=v1.action(it["choices"][i]), correct=int(ok),
                        scores=" ".join(f"{s:.2f}" for s in scores)))
    return out


def main():
    X, y, groups = load_train()
    feats, items, shots = load_questions()
    log_cols = [FEATURES.index(f) for f in LOG_ONLY]
    cv = GroupKFold(n_splits=5)
    best, depth_cv = pick_depth(X, y, groups)
    models = {
        f"Decision tree (depth {best})": (DecisionTreeClassifier(max_depth=best, min_samples_leaf=10,
                                                                random_state=SEED), None),
        "Decision tree, depth 4 (readable)": (DecisionTreeClassifier(max_depth=4, min_samples_leaf=10,
                                                                     random_state=SEED), None),
        "Random forest (300 trees)": (RandomForestClassifier(n_estimators=300, min_samples_leaf=5, n_jobs=4,
                                                             random_state=SEED), None),
        f"Decision tree, Pi log only (depth {best})": (DecisionTreeClassifier(
            max_depth=best, min_samples_leaf=10, random_state=SEED), log_cols),
    }
    results, preds = [], []
    for name, (m, cols) in models.items():
        Xm = X if cols is None else X[:, cols]
        sim_cv = cross_val_score(m, Xm, y, groups=groups, cv=cv).mean()
        m.fit(Xm, y)
        out = score(name, m.predict_proba, m.classes_, feats, items, cols)
        shot_out = score(name, m.predict_proba, m.classes_, feats, shots, cols)
        results.append((name, out, sum(o["correct"] for o in shot_out), sim_cv))
        preds += out
        if name.startswith("Decision tree, depth 4"):
            (W / "tree_rules_v2.txt").write_text(export_text(m, feature_names=FEATURES, decimals=3))

    # Baselines on the same 50: always hold_call, always no_change (when offered), the sim rule table.
    def const(act):
        return [dict(model=f"Always {act}", id=it["id"], fault=it["fault"], answer=it["answer"],
                     correct=int(v1.action(it["choices"]["ABCD".index(it["answer"])]) == act)) for it in items]
    full = {r["id"]: [v1.num(r[k]) for k in v1.FEATURES]
            for r in csv.DictReader(open(W / "questions_features_v2.csv"))}
    rule_out = []
    for it in items:
        a = v1.rules_tier1(full[it["id"]])
        if a == "hold_call" and "hold_call" not in [v1.action(c) for c in it["choices"]]:
            a = "no_change"  # the sim rules return None (no action) for in-band diameter
        acts = [v1.action(c) for c in it["choices"]]
        ok = a in acts and "ABCD"[acts.index(a)] == it["answer"]
        rule_out.append(dict(model="Tier-1 rule table (sim rules)", id=it["id"], fault=it["fault"],
                             answer=it["answer"], correct=int(ok)))
    for name, out in (("Tier-1 rule table (sim rules)", rule_out), ("Always hold_call", const("hold_call")),
                      ("Always no_change", const("no_change"))):
        results.append((name, out, None, None))
    with open(W / "predictions_v2.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(preds[0].keys()))
        w.writeheader(); w.writerows(preds)

    n = len(items)
    old = [it["id"] for it in items if it["fault"] not in NEW_TYPES]
    lines = ["# Tree baseline on the v2 FrED answer key (council + Hung, 4 Dec 2026)", "",
             f"**Simulated training data ({len(y)} windows, train.csv relabelled by Hung's v2 choices). "
             "The answer key is simulator-and-physics reasoning, not measured on a FrED.**", "",
             "Depth by 5-fold grouped cross-validation on simulator runs: "
             + ", ".join(f"{d} = {100*v:.1f}%" for d, v in depth_cv.items()), "",
             f"| Method | v2 set ({n}) | 95% interval | {len(old)} simulator-type questions | 5 new types | "
             "6 worked examples | Sim cross-val |", "|---|---|---|---|---|---|---|"]
    for name, out, s, c in results:
        r = sum(o["correct"] for o in out)
        r_old = sum(o["correct"] for o in out if o["id"] in old)
        lo, hi = v1.wilson(r, n)
        lines.append(f"| {name} | {r}/{n} = {100*r/n:.0f}% | {100*lo:.0f}–{100*hi:.0f}% | {r_old}/{len(old)} | "
                     f"{r - r_old}/{n - len(old)} | {'' if s is None else f'{s}/6'} | "
                     f"{'' if c is None else f'{100*c:.1f}%'} |")
    faults = sorted({it["fault"] for it in items})
    lines += ["", "## Correct per hidden fault", "", "| Method | " + " | ".join(faults) + " |",
              "|---|" + "---|" * len(faults)]
    for name, out, *_ in results:
        if name.startswith("Always"):
            continue
        per = collections.defaultdict(list)
        for o in out:
            per[o["fault"]].append(o["correct"])
        lines.append(f"| {name} | " + " | ".join(f"{sum(per[f])}/{len(per[f])}" for f in faults) + " |")
    wrong = [p for p in preds if p["model"] == results[0][0] and not p["correct"]]
    lines += ["", f"## Misses of the main tree ({results[0][0]})", ""]
    lines += [f"- {p['id']} ({p['fault']}): key {p['answer']}, tree {p['pred']} = {p['pred_action']}" for p in wrong]
    lines += ["", "Files: predictions_v2.csv, tree_rules_v2.txt (depth-4 tree as if/then rules)."]
    (W / "results_v2.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

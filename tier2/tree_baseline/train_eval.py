#!/usr/bin/env python3
"""Non-LLM tier-2 baseline: a decision tree trained on simulator runs, scored on the same 50 FrED
multiple-choice questions the language models take (pick the offered choice the tree rates most likely).

Inputs: train.csv (gen_train.py), questions_features.csv (read_questions.py), the question file for choices/answers.
Outputs: results.md, predictions.csv, tree_rules.txt. Needs numpy and scikit-learn.
"""
import csv, json, math, collections, os
from pathlib import Path
import numpy as np
from sklearn.tree import DecisionTreeClassifier, export_text
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold, cross_val_score

W = Path(__file__).parent
DATA = Path(os.environ.get("FRED_QUESTIONS", "/mnt/models/fred-llm/olmicro/data"))  # the FrED question set (not in the repo)
QFILE = DATA / "fred_actions.jsonl"
SHOTS = DATA / "fred_shots.jsonl"
FEATURES = ["d_ratio", "spread", "zero_frac", "setpoint_c", "set_minus_recipe", "t1_minus_set", "t2_minus_set",
            "duty", "feed_rpm", "spool_set", "spool_err", "fan_pct", "hand_ratio"]
LOG_ONLY = [f for f in FEATURES if f not in ("set_minus_recipe", "hand_ratio")]
SEED = 0


def num(v):
    return float(v) if v not in ("", None) else math.nan


def load_train():
    rows = list(csv.DictReader(open(W / "train.csv")))
    X = np.array([[num(r[f]) for f in FEATURES] for r in rows])
    y = np.array([r["label"] for r in rows])
    groups = np.array([int(r["run"]) for r in rows])
    return X, y, groups


def load_questions():
    feats = {r["id"]: [num(r[f]) for f in FEATURES] for r in csv.DictReader(open(W / "questions_features.csv"))}
    items = [json.loads(l) for l in open(QFILE) if l.strip()]
    shots = [json.loads(l) for l in open(SHOTS) if l.strip()]
    return feats, items, shots


def action(choice):
    return choice.split(" ")[0]


def pick(proba_by_class, choices):
    """Index of the offered choice with the highest predicted probability (first one on ties)."""
    scores = [proba_by_class.get(action(c), 0.0) for c in choices]
    return int(np.argmax(scores)), scores


def rules_tier1(x):
    """sim/fault_sim.py rules(), applied to the question's numbers: thermistors disagree > 4 C -> hold_call;
    camera mostly blind -> hold_call; diameter > 5% off -> spool_up/down; else no action (scored as hold_call)."""
    f = dict(zip(FEATURES, x))
    t1, t2 = f["t1_minus_set"], f["t2_minus_set"]
    if not math.isnan(t1) and not math.isnan(t2) and abs(t1 - t2) > 4:
        return "hold_call"
    if (not math.isnan(f["zero_frac"]) and f["zero_frac"] > 0.5) or math.isnan(f["d_ratio"]):
        return "hold_call"
    r = f["d_ratio"]
    return "spool_up" if r > 1.05 else "spool_down" if r < 0.95 else "hold_call"


def score_model(name, predict_proba, classes, feats, items, cols=None):
    out, right = [], 0
    for it in items:
        x = np.array([feats[it["id"]]])
        if cols is not None:
            x = x[:, cols]
        p = dict(zip(classes, predict_proba(x)[0]))
        i, scores = pick(p, it["choices"])
        ok = "ABCD"[i] == it["answer"]
        right += ok
        out.append(dict(model=name, id=it["id"], fault=it["fault"], answer=it["answer"], pred="ABCD"[i],
                        pred_action=action(it["choices"][i]), correct=int(ok),
                        scores=" ".join(f"{s:.2f}" for s in scores)))
    return right, out


def main():
    X, y, groups = load_train()
    feats, items, shots = load_questions()
    log_cols = [FEATURES.index(f) for f in LOG_ONLY]
    cv = GroupKFold(n_splits=5)

    # Pick tree depth by 5-fold cross-validation on simulator runs (grouped by run, so windows of one run
    # never sit on both sides). The 50 questions are never used for any choice.
    depth_cv = {}
    for d in (3, 4, 5, 6, 8, 10, 12):
        m = DecisionTreeClassifier(max_depth=d, min_samples_leaf=10, random_state=SEED)
        depth_cv[d] = cross_val_score(m, X, y, groups=groups, cv=cv).mean()
    best_depth = max(depth_cv, key=depth_cv.get)

    models = {
        f"Decision tree (depth {best_depth})": (DecisionTreeClassifier(max_depth=best_depth, min_samples_leaf=10,
                                                                      random_state=SEED), None),
        "Decision tree, depth 4 (readable)": (DecisionTreeClassifier(max_depth=4, min_samples_leaf=10,
                                                                     random_state=SEED), None),
        "Random forest (300 trees)": (RandomForestClassifier(n_estimators=300, min_samples_leaf=5, n_jobs=4,
                                                             random_state=SEED), None),
        f"Decision tree, Pi log only (depth {best_depth})": (DecisionTreeClassifier(
            max_depth=best_depth, min_samples_leaf=10, random_state=SEED), log_cols),
    }
    results, preds = [], []
    for name, (m, cols) in models.items():
        Xm = X if cols is None else X[:, cols]
        sim_cv = cross_val_score(m, Xm, y, groups=groups, cv=cv).mean()
        m.fit(Xm, y)
        right, out = score_model(name, m.predict_proba, m.classes_, feats, items, cols)
        shot_right, _ = score_model(name, m.predict_proba, m.classes_, feats, shots, cols)
        results.append((name, right, shot_right, sim_cv))
        preds += out
        if name.startswith("Decision tree, depth 4"):
            names = FEATURES if cols is None else LOG_ONLY
            (W / "tree_rules.txt").write_text(export_text(m, feature_names=names, decimals=3))

    # Tier-1 rule table from the simulator, same scoring (its answer must be one of the offered choices).
    right, out = 0, []
    for it in items:
        a = rules_tier1(feats[it["id"]])
        acts = [action(c) for c in it["choices"]]
        i = acts.index(a) if a in acts else None
        ok = i is not None and "ABCD"[i] == it["answer"]
        right += ok
        out.append(dict(model="Tier-1 rule table (sim rules)", id=it["id"], fault=it["fault"], answer=it["answer"],
                        pred="ABCD"[i] if i is not None else "-", pred_action=a, correct=int(ok), scores=""))
    results.append(("Tier-1 rule table (sim rules)", right, None, None))
    preds += out
    hold = sum(action(it["choices"]["ABCD".index(it["answer"])]) == "hold_call" for it in items)
    results.append(("Always hold_call", hold, None, None))

    with open(W / "predictions.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(preds[0].keys()))
        w.writeheader(); w.writerows(preds)

    n = len(items)
    faults = sorted({it["fault"] for it in items})
    per_fault = collections.defaultdict(dict)
    for p in preds:
        per_fault[p["model"]].setdefault(p["fault"], []).append(p["correct"])
    lines = ["# Non-LLM tier-2 baseline on the FrED fault-to-action set", "",
             f"Simulated training data: {len(y)} windows from {len(set(groups))} simulator runs (train.csv). "
             "**Simulated data; the 50 answers also follow the simulator, so this is not evidence about a real FrED.**", "",
             f"Tree depth chosen by 5-fold grouped cross-validation on simulator runs: "
             + ", ".join(f"depth {d} = {100*v:.1f}%" for d, v in depth_cv.items()), "",
             "| Method | FrED set (50) | 95% interval | 5 worked examples | Simulator cross-validation |",
             "|---|---|---|---|---|"]
    for name, r, s, c in results:
        lo, hi = wilson(r, n)
        lines.append(f"| {name} | {r}/{n} = {100*r/n:.0f}% | {100*lo:.0f}–{100*hi:.0f}% | "
                     f"{'' if s is None else f'{s}/5'} | {'' if c is None else f'{100*c:.1f}%'} |")
    lines += ["", "## Correct per hidden fault", "", "| Method | " + " | ".join(faults) + " |",
              "|---|" + "---|" * len(faults)]
    for name, *_ in results:
        if name == "Always hold_call":
            continue
        cells = [f"{sum(per_fault[name][fl])}/{len(per_fault[name][fl])}" for fl in faults]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "Files: predictions.csv (every answer), tree_rules.txt (the depth-4 tree as if/then rules)."]
    (W / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


if __name__ == "__main__":
    main()

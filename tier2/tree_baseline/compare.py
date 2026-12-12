#!/usr/bin/env python3
"""One table: decision tree vs Olmicro and Qwen3.5 on the FrED fault-to-action set (v1 and v2 keys).
Reads olmicro/results/*.jsonl (LLM letter choices), predictions.csv (tree, v1), predictions_v2.csv (tree, v2).
Writes COMPARISON.md. Standard library only."""
import csv, json, glob, math, os
from pathlib import Path

W = Path(__file__).parent
O = Path(os.environ.get("FRED_OLMICRO", "/mnt/models/fred-llm/olmicro"))  # LLM results
NEW = {"thermistor_out", "thermistor_open", "spool_buildup", "fiber_break", "camera_step"}
SIZE = {"olmicro-275m": "0.28 B", "olmicro-450m": "0.45 B", "olmicro-810m": "0.81 B", "olmicro-1.4b": "1.4 B",
        "olmicro-2.7b": "2.7 B", "qwen3.5-0.8B-q4": "0.8 B, 4-bit", "qwen3.5-2B-q4": "2 B, 4-bit",
        "qwen3.5-4B-q4": "4 B, 4-bit", "qwen3.5-9B-q4": "9 B, 4-bit", "qwen3.5-27B-q4": "27 B, 4-bit"}


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return 100 * (c - h), 100 * (c + h)


def exact_mcnemar(b, c):
    n, k = b + c, min(b, c)
    return 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


items = {v: {json.loads(l)["id"]: json.loads(l) for l in open(O / "data" / f)}
         for v, f in (("v1", "fred_actions.jsonl"), ("v2", "fred_actions_v2.jsonl"))}
right = {}  # name -> {"v1": {id: 0/1}, "v2": {...}, "mmlu": %, "arc": %}
for p in sorted(glob.glob(str(O / "results" / "*.jsonl"))):
    name = Path(p).stem
    rows = [json.loads(l) for l in open(p)]
    d = {"v1": {}, "v2": {}}
    for r in rows:
        if r["set"] == "fred":
            d["v1"][r["id"]] = int(r["correct"])
        elif r["set"] == "fred2":
            d["v2"][r["id"].removeprefix("v2-")] = int(r["correct"])
    for s in ("mmlu", "arc"):
        R = [r for r in rows if r["set"] == s]
        d[s] = 100 * sum(r["correct"] for r in R) / len(R)
    right[name] = d
for v, f in (("v1", "predictions.csv"), ("v2", "predictions_v2.csv")):
    for r in csv.DictReader(open(W / f)):
        right.setdefault("tree: " + r["model"], {"v1": {}, "v2": {}})[v][r["id"]] = int(r["correct"])
for v in ("v1", "v2"):
    for act in ("hold_call", "no_change"):
        name = f"always {act}"
        right.setdefault(name, {"v1": {}, "v2": {}})[v] = {
            i: int(it["choices"]["ABCD".index(it["answer"])].split(" ")[0] == act) for i, it in items[v].items()}

old = [i for i, it in items["v2"].items() if it["fault"] not in NEW]
new = [i for i in items["v2"] if i not in old]
order = sorted(right, key=lambda k: -sum(right[k]["v2"].values()))
L = ["# FrED fault-to-action set: decision tree vs language models (4 Dec 2026)", "",
     "Same 50 multiple-choice questions for everyone. The language models pick the letter they rate most likely "
     "(5 or 6 worked examples in the prompt, run on jarvis). The trees pick the offered action they rate most likely "
     "from the numbers in the question. **v2** is the current key (council + Hung's answers); v1 is kept for the record. "
     "**Every answer key is simulator-and-physics reasoning, not measured on a FrED.** The tree's training rows are "
     "simulated and its label rule was written after reading the key, so it shares the key's logic.", "",
     f"| Method | Size | v2 (50) | 95% interval | v2, {len(old)} simulator-type | v2, 5 new types | v1 (50) | MMLU | ARC |",
     "|---|---|---|---|---|---|---|---|---|"]
for k in order:
    d = right[k]
    if not d["v2"]:
        continue
    r2 = sum(d["v2"].values())
    lo, hi = wilson(r2, 50)
    size = SIZE.get(k, "tiny (KB)" if k.startswith("tree") else "")
    mm = f"{d['mmlu']:.0f}%" if "mmlu" in d else ""
    arc = f"{d['arc']:.0f}%" if "arc" in d else ""
    L.append(f"| {k} | {size} | {r2} = {2*r2}% | {lo:.0f}–{hi:.0f}% | {sum(d['v2'][i] for i in old)}/{len(old)} | "
             f"{sum(d['v2'][i] for i in new)}/5 | {sum(d['v1'].values())} | {mm} | {arc} |")

tree = next(k for k in right if k.startswith("tree: Decision tree (depth"))
L += ["", "## Paired comparison on v2 (same 50 questions)", "",
      "| Tree vs | tree right, model wrong | model right, tree wrong | exact McNemar p |", "|---|---|---|---|"]
for k in ("qwen3.5-27B-q4", "qwen3.5-9B-q4", "qwen3.5-4B-q4", "olmicro-2.7b"):
    b = sum(right[tree]["v2"][i] and not right[k]["v2"][i] for i in items["v2"])
    c = sum(right[k]["v2"][i] and not right[tree]["v2"][i] for i in items["v2"])
    L.append(f"| {k} | {b} | {c} | {exact_mcnemar(b, c):.2f} |")
L += ["", "Speed on the Pis (measured 3 Dec, 4 Pis, distributed-llama): Qwen3.5 9B 1.8 tokens/s, 4B 3.9 tokens/s "
      "answer writing; a long prompt waits 3.4–6.3 min before the first word. The 27B at 4 bits is too big for the "
      "4 Pis (a 3.5-bit version is planned, not measured). A depth-8 tree answers in well under a millisecond on any Pi (estimate: about 8 comparisons).",
      "", "Sources: olmicro/results/*.jsonl and summary.md, tree-baseline/predictions*.csv, results*.md."]
(W / "COMPARISON.md").write_text("\n".join(L) + "\n")
print("\n".join(L))

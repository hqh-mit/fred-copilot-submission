# Tier 2 without a language model: decision-tree baseline

Question: does tier 2 (pick one action for a fault) need a language model, or does a small decision tree on the
log's numbers do as well? Built 4 Dec 2026. **Everything here is simulated** (the training rows come from
`sim/fault_sim.py`, and the 50-question answer key is simulator-and-physics reasoning). It is not evidence about a
real FrED until the runs in [REAL_RUNS.md](REAL_RUNS.md) are done.

## Results so far

- [results_v2.md](results_v2.md): tree on the 50-question FrED set, current (v2) key. Depth-8 tree 46/50; 44/45 on
  the question types the simulator knows, 2/5 on the five new types it has never seen.
- [COMPARISON.md](COMPARISON.md): the same 50 questions for the tree and Olmicro / Qwen3.5 0.8B–27B. Only the 27B
  (too big for the Pis) is close to the tree.
- [closed_loop.md](closed_loop.md): the tree drives the simulated machine. It keeps the fiber about as well as the
  tier-1 rule table, not better, and calls a person about twice as often.
- [results.md](results.md): the first run, on the v1 key (kept for the record).

Caveats that go with every number: the label rule ([FEATURES.md](FEATURES.md)) was written after reading the answer
key, so the tree shares the key's logic; the language models see only 5–6 worked examples; never tune the tree on
the 50 questions.

## Files

| File | What it does |
|---|---|
| `FEATURES.md` | the 13 features (12 in v2) and the label rule |
| `gen_train.py` | 4,000 simulator runs → `train.csv` (stdlib only, deterministic) |
| `read_questions.py [--v2]` | numbers from each question's text → `questions_features[_v2].csv` (reads only id and question) |
| `train_eval.py`, `train_eval_v2.py` | train, cross-validate, score on the 50 questions (v1 key, v2 key) |
| `closed_loop.py` | the tree as the live controller in the simulator, against the rule table and doing nothing |
| `compare.py` | one table, tree vs the language models |
| `replay_real.py` | score the tree and the rule table on a recorded real FrED log, offline |
| `REAL_RUNS.md` | run sheet for the real-machine runs (not done; needs someone at the machine) |

Needs numpy and scikit-learn (1.3 or later; the tree handles missing values itself). The question set and the
language-model results are not in the repo; on jarvis they are under `/mnt/models/fred-llm/olmicro`
(`FRED_QUESTIONS` and `FRED_OLMICRO` point elsewhere).

```
python3 gen_train.py --workers 4
python3 read_questions.py && python3 read_questions.py --v2
python3 train_eval.py && python3 train_eval_v2.py
python3 closed_loop.py --workers 6
python3 compare.py
```

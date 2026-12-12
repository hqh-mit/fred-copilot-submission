# FrED fault-to-action set: decision tree vs language models (4 Dec 2026)

Same 50 multiple-choice questions for everyone. The language models pick the letter they rate most likely (5 or 6 worked examples in the prompt, run on jarvis). The trees pick the offered action they rate most likely from the numbers in the question. **v2** is the current key (council + Hung's answers); v1 is kept for the record. **Every answer key is simulator-and-physics reasoning, not measured on a FrED.** The tree's training rows are simulated and its label rule was written after reading the key, so it shares the key's logic.

| Method | Size | v2 (50) | 95% interval | v2, 45 simulator-type | v2, 5 new types | v1 (50) | MMLU | ARC |
|---|---|---|---|---|---|---|---|---|
| tree: Random forest (300 trees) | tiny (KB) | 47 = 94% | 84–98% | 44/45 | 3/5 | 48 |  |  |
| tree: Decision tree (depth 8) | tiny (KB) | 46 = 92% | 81–97% | 44/45 | 2/5 | 47 |  |  |
| qwen3.5-27B-q4 | 27 B, 4-bit | 45 = 90% | 79–96% | 42/45 | 3/5 | 46 | 87% | 97% |
| tree: Decision tree, depth 4 (readable) | tiny (KB) | 44 = 88% | 76–94% | 42/45 | 2/5 | 45 |  |  |
| tree: Decision tree, Pi log only (depth 8) | tiny (KB) | 43 = 86% | 74–93% | 40/45 | 3/5 | 42 |  |  |
| qwen3.5-0.8B-q4 | 0.8 B, 4-bit | 29 = 58% | 44–71% | 27/45 | 2/5 | 24 | 50% | 59% |
| olmicro-2.7b | 2.7 B | 26 = 52% | 39–65% | 22/45 | 4/5 | 22 | 67% | 81% |
| qwen3.5-2B-q4 | 2 B, 4-bit | 23 = 46% | 33–60% | 19/45 | 4/5 | 18 | 59% | 82% |
| qwen3.5-9B-q4 | 9 B, 4-bit | 23 = 46% | 33–60% | 21/45 | 2/5 | 35 | 66% | 84% |
| olmicro-275m | 0.28 B | 22 = 44% | 31–58% | 19/45 | 3/5 | 20 | 37% | 39% |
| qwen3.5-4B-q4 | 4 B, 4-bit | 21 = 42% | 29–56% | 20/45 | 1/5 | 28 | 69% | 92% |
| always hold_call |  | 20 = 40% | 28–54% | 19/45 | 1/5 | 22 |  |  |
| olmicro-1.4b | 1.4 B | 19 = 38% | 26–52% | 16/45 | 3/5 | 10 | 56% | 70% |
| olmicro-810m | 0.81 B | 16 = 32% | 21–46% | 15/45 | 1/5 | 8 | 52% | 60% |
| olmicro-450m | 0.45 B | 11 = 22% | 13–35% | 10/45 | 1/5 | 11 | 42% | 46% |
| always no_change |  | 7 = 14% | 7–26% | 7/45 | 0/5 | 0 |  |  |

## Paired comparison on v2 (same 50 questions)

| Tree vs | tree right, model wrong | model right, tree wrong | exact McNemar p |
|---|---|---|---|
| qwen3.5-27B-q4 | 4 | 3 | 1.00 |
| qwen3.5-9B-q4 | 24 | 1 | 0.00 |
| qwen3.5-4B-q4 | 26 | 1 | 0.00 |
| olmicro-2.7b | 22 | 2 | 0.00 |

Speed on the Pis (measured 3 Dec, 4 Pis, distributed-llama): Qwen3.5 9B 1.8 tokens/s, 4B 3.9 tokens/s answer writing; a long prompt waits 3.4–6.3 min before the first word. The 27B at 4 bits is too big for the 4 Pis (a 3.5-bit version is planned, not measured). A depth-8 tree answers in well under a millisecond on any Pi (estimate: about 8 comparisons).

Sources: olmicro/results/*.jsonl and summary.md, tree-baseline/predictions*.csv, results*.md.

# Failure analysis (FMEA)

**The live copy is the shared Sheet:** https://claude.ai/artifact/W31MBX9PpGp323JYiZwztF. Edit there. These CSVs are a snapshot from 2026-12-02 for code to read.

| File | What it is |
|---|---|
| `failure_modes.csv` | 154 failure modes: cause, how each shows up, lookalikes, effect, score, fix, who acts, matching simulator fault |
| `symptoms.csv` | Start from what you see: possible causes and the check that separates them |
| `chains.csv` | How one failure leads to a worse one, and where to break the chain |

Simulator faults marked `new:` are not in `sim/fault_sim.py` yet.

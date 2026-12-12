# Real-machine runs for tier 2 (run sheet, not yet done)

Status: **proposed**. Nothing here has been run. Every run powers the heater and motors, so **someone must be at the
machine** for all of it, with the 12 V switch in reach as the e-stop. Do the bring-up in `docs/WIRING.md` sections 1–3
first. No model or tree sends commands during these runs: the team makes every change by hand and writes it down.

Why: every tier-2 score so far (trees and language models) is on simulated data or on an answer key written from the
simulator. These runs give (a) the numbers that replace the simulator's guesses and (b) real logs to score the tree
and the language models on.

## What to record for every run

- The log from the **stock FrED app** (recommended 4 Dec, Hung to confirm: stock app, not fred-core, for these runs). It keeps everything in
  memory: **press "Download CSV" in its window before closing it**, or the run is lost. Its CSV has temperature,
  setpoint, heater duty and the PID gains, feed rpm, camera diameter and target, spool rpm and setpoint, and fan duty.
  **Open item:** the converter from that CSV to the flat 2-rows-per-second format `replay_real.py` reads is not built.
- An events sheet, `events.csv`: `t_s,event,expected` — the time of every change you make, what you did, and what
  the team says tier 2 should do from then on (`no_change`, `hold_call`, `stop` or an action like `spool_down`).
- A caliper reading of the fiber at the end of every segment (time and value). The lab has a caliper (Hung, 4 Dec).
  The heater PID gains (Hung's open question 7) are in the stock CSV, so no photo is needed.

## Part A: calibration runs (from sim/README.md, replace the simulator's guesses)

| # | Run | What you do | Replaces |
|---|---|---|---|
| A1 | Steady, 10 min | Default recipe (heater 95 °C, feed 0.12 rpm, spool 31 rpm, fan 30%), change nothing | natural wander, camera noise, dropped frames, the ±10% band |
| A2 | Spool step | 5 min at 31 rpm, then 37 rpm for 5 min | camera delay, volume balance |
| A3 | Feed step | 5 min at 0.12 rpm, then 0.15 rpm for 5 min | melt lag (`melt_tau`) |
| A4 | Fan blocked | 5 min normal, then cover the fan intake (cardboard) for 5 min | `fan_mps`, `neck_share` |
| A5 | Heater step | 10 min at 95 °C, then 80 °C until the diameter settles | `activation_j_mol`, `slip_start`, `slip_gain` |

## Part B: staged faults to score tier 2 (keep separate from Part A, never used for tuning)

Each run: 5 min healthy, then the change, then at least 5 min. The `expected` column follows the v2 answer key.

| # | Staged fault | What you do at 5 min | expected |
|---|---|---|---|
| B1 | Healthy | nothing | no_change |
| B2 | Fiber too thick | lower the spool 31 → 25 rpm by hand | spool_up |
| B3 | Fiber too thin | raise the spool 31 → 37 rpm by hand | spool_down |
| B4 | Fan blocked | cover the fan intake | fan_up (hold_call if fan already at 100%) |
| B5 | Setpoint moved by itself | change the heater setpoint 95 → 85 °C without telling the scorer | hold_call |
| B6 | Camera blind | cover the camera lens | hold_call |
| B7 | Camera misreads | move the camera closer to the fiber (scale error); take caliper readings | hold_call |
| B8 | Thin stick | load a thinner feed stick, if one can be got (no thicker one exists, Hung 4 Dec) | spool_down |

Scoring, after the run, on jarvis (offline, nothing is sent to a machine):

    /mnt/models/fred-llm/tree-venv/bin/python replay_real.py LOG.csv events.csv --recipe 95 --out B2.md

It reports, every 5 s, what the tree and the tier-1 rule table would have done against `expected`. The same windows can
be turned into multiple-choice questions for the language models. A recorded log cannot respond to an action, so this
measures detection and choice; whether a fix works still needs a live run with tier 2 in control, later, with someone
at the machine.

## Known blind spots to watch for (from the simulator, 4 Dec)

- A blocked fan at 30% fan barely moves the numbers, so the tree stays quiet (closed-loop test). A4/B4 show whether
  that is true on a real FrED.
- Without a caliper reading the tree cannot tell a camera scale error from real thick fiber (B7).

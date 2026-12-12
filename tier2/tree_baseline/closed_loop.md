# Closed-loop test of the tier-2 tree in the fault simulator (SIMULATED)

v2 decision tree (depth 8) vs the tier-1 rule table vs doing nothing. 15-minute runs, fault at 200 s, policy asked once per second, every answer checked by the simulator's gate. 2400 runs in 5.0 min. **Simulated: the tree is tested on the simulator it was trained on.**

Policies: **none** never acts; **rules** = tier-1 rule table (sim/fault_sim.py); **tree** = v2 tree, and a hold_call freezes every setting until the person comes; **tree+rules** = the tree decides, and after it calls a person the rule table keeps correcting the diameter.

Bad fiber = metres wound after the fault started whose true diameter is more than 10% off target (lower is better). Calls = runs where the policy called a person (hold_call or stop) after onset. Early = runs where it called or changed a setting before the fault started (with random settings the starting diameter can already be off target, so not every early action is a false alarm).

## Standard faults (default size and settings, 20 seeds each)

| Fault | runs | bad fiber, m: none / rules / tree / tree+rules | calls: rules / tree | stops: tree | early: rules / tree |
|---|---|---|---|---|---|---|
| none | 20 | 0.00 / 0.00 / 0.00 / 0.00 | 0 / 0 | 0 | 0 / 0 |
| fan_blocked | 20 | 2.51 / 0.36 / 5.33 / 1.50 | 0 / 7 | 0 | 0 / 0 |
| heater_offset | 20 | 0.00 / 0.00 / 0.00 / 0.00 | 0 / 20 | 0 | 0 / 0 |
| feedstock | 20 | 1.43 / 0.36 / 0.57 / 0.57 | 0 / 0 | 0 | 0 / 0 |
| feed_slip | 20 | 16.26 / 0.08 / 0.31 / 0.31 | 0 / 0 | 0 | 0 / 0 |
| spool_slip | 20 | 12.86 / 0.79 / 0.79 / 0.79 | 0 / 0 | 0 | 0 / 0 |
| thermistor_bias | 20 | 0.00 / 0.00 / 0.00 / 0.00 | 20 / 20 | 0 | 1 / 1 |
| camera_scale | 20 | 0.00 / 21.35 / 21.35 / 21.35 | 0 / 0 | 0 | 0 / 0 |
| camera_dropout | 20 | 0.00 / 0.00 / 0.00 / 0.00 | 20 / 20 | 0 | 0 / 0 |
| ambient_shift | 20 | 0.00 / 0.00 / 0.00 / 0.00 | 0 / 11 | 0 | 0 / 0 |
| **all** | 200 | 3.31 / 2.29 / 2.84 / 2.45 | 40 / 78 | 0 | 1 / 1 |

tree vs rules, run by run (same machine, same noise): better in 0, worse in 27, within 5 cm in 173 of 200.

tree+rules vs rules, run by run (same machine, same noise): better in 1, worse in 26, within 5 cm in 173 of 200.

## Random faults (400 draws like the training runs, different seeds)

| Fault | runs | bad fiber, m: none / rules / tree / tree+rules | calls: rules / tree | stops: tree | early: rules / tree |
|---|---|---|---|---|---|---|
| none | 40 | 1.13 / 0.37 / 0.01 / 0.01 | 0 / 1 | 0 | 4 / 4 |
| fan_blocked | 40 | 2.17 / 0.91 / 1.19 / 0.79 | 0 / 3 | 0 | 4 / 4 |
| heater_offset | 40 | 0.51 / 0.22 / 0.92 / 0.21 | 0 / 39 | 17 | 3 / 3 |
| feedstock | 40 | 1.28 / 0.19 / 0.28 / 0.23 | 0 / 6 | 0 | 1 / 1 |
| feed_slip | 40 | 9.87 / 0.67 / 0.88 / 0.67 | 0 / 7 | 0 | 2 / 2 |
| spool_slip | 40 | 9.57 / 4.83 / 1.87 / 1.87 | 0 / 5 | 0 | 1 / 1 |
| thermistor_bias | 40 | 3.18 / 3.50 / 3.04 / 3.04 | 40 / 40 | 1 | 5 / 5 |
| camera_scale | 40 | 0.65 / 10.36 / 10.49 / 12.68 | 0 / 16 | 0 | 1 / 2 |
| camera_dropout | 40 | 0.54 / 0.01 / 0.01 / 0.01 | 40 / 40 | 0 | 2 / 2 |
| ambient_shift | 40 | 0.91 / 0.05 / 0.07 / 0.05 | 0 / 17 | 0 | 3 / 3 |
| **all** | 400 | 2.98 / 2.11 / 1.88 / 1.96 | 80 / 174 | 18 | 26 / 27 |

tree vs rules, run by run (same machine, same noise): better in 32, worse in 32, within 5 cm in 336 of 400.

tree+rules vs rules, run by run (same machine, same noise): better in 30, worse in 21, within 5 cm in 349 of 400.

Files: closed_loop_runs.csv (every run, with the first 12 actions; (x) = rejected by the gate).

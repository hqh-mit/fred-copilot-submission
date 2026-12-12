# Tree baseline on the v2 FrED answer key (council + Hung, 4 Dec 2026)

**Simulated training data (15543 windows, train.csv relabelled by Hung's v2 choices). The answer key is simulator-and-physics reasoning, not measured on a FrED.**

Depth by 5-fold grouped cross-validation on simulator runs: 3 = 70.5%, 4 = 76.1%, 5 = 79.3%, 6 = 80.7%, 8 = 82.5%, 10 = 82.4%, 12 = 82.0%

| Method | v2 set (50) | 95% interval | 45 simulator-type questions | 5 new types | 6 worked examples | Sim cross-val |
|---|---|---|---|---|---|---|
| Decision tree (depth 8) | 46/50 = 92% | 81–97% | 44/45 | 2/5 | 5/6 | 82.5% |
| Decision tree, depth 4 (readable) | 44/50 = 88% | 76–94% | 42/45 | 2/5 | 5/6 | 76.1% |
| Random forest (300 trees) | 47/50 = 94% | 84–98% | 44/45 | 3/5 | 5/6 | 83.9% |
| Decision tree, Pi log only (depth 8) | 43/50 = 86% | 74–93% | 40/45 | 3/5 | 4/6 | 79.5% |
| Tier-1 rule table (sim rules) | 25/50 = 50% | 37–63% | 24/45 | 1/5 |  |  |
| Always hold_call | 20/50 = 40% | 28–54% | 19/45 | 1/5 |  |  |
| Always no_change | 7/50 = 14% | 7–26% | 7/45 | 0/5 |  |  |

## Correct per hidden fault

| Method | ambient_shift | camera_dropout | camera_scale | camera_step | fan_blocked | feed_slip | feedstock | fiber_break | heater_offset | none | spool_buildup | spool_slip | thermistor_open | thermistor_out |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Decision tree (depth 8) | 4/4 | 4/4 | 4/4 | 0/1 | 5/6 | 6/6 | 6/6 | 0/1 | 6/6 | 3/3 | 1/1 | 6/6 | 0/1 | 1/1 |
| Decision tree, depth 4 (readable) | 4/4 | 4/4 | 4/4 | 0/1 | 6/6 | 5/6 | 5/6 | 0/1 | 6/6 | 3/3 | 1/1 | 5/6 | 0/1 | 1/1 |
| Random forest (300 trees) | 4/4 | 4/4 | 4/4 | 0/1 | 5/6 | 6/6 | 6/6 | 0/1 | 6/6 | 3/3 | 1/1 | 6/6 | 1/1 | 1/1 |
| Decision tree, Pi log only (depth 8) | 4/4 | 4/4 | 0/4 | 1/1 | 5/6 | 6/6 | 6/6 | 0/1 | 6/6 | 3/3 | 1/1 | 6/6 | 0/1 | 1/1 |
| Tier-1 rule table (sim rules) | 4/4 | 4/4 | 0/4 | 0/1 | 1/6 | 2/6 | 5/6 | 0/1 | 1/6 | 3/3 | 1/1 | 4/6 | 0/1 | 0/1 |

## Misses of the main tree (Decision tree (depth 8))

- fred-006 (fan_blocked): key B, tree A = fan_up
- fred-052 (thermistor_open): key D, tree B = hold_call
- fred-054 (fiber_break): key B, tree A = spool_up
- fred-055 (camera_step): key C, tree A = spool_up

Files: predictions_v2.csv, tree_rules_v2.txt (depth-4 tree as if/then rules).

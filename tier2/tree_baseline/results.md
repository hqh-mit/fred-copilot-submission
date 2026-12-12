# Non-LLM tier-2 baseline on the FrED fault-to-action set

Simulated training data: 15543 windows from 3954 simulator runs (train.csv). **Simulated data; the 50 answers also follow the simulator, so this is not evidence about a real FrED.**

Tree depth chosen by 5-fold grouped cross-validation on simulator runs: depth 3 = 77.8%, depth 4 = 82.9%, depth 5 = 85.4%, depth 6 = 87.6%, depth 8 = 87.9%, depth 10 = 87.7%, depth 12 = 87.2%

| Method | FrED set (50) | 95% interval | 5 worked examples | Simulator cross-validation |
|---|---|---|---|---|
| Decision tree (depth 8) | 47/50 = 94% | 84–98% | 4/5 | 87.9% |
| Decision tree, depth 4 (readable) | 45/50 = 90% | 79–96% | 4/5 | 82.9% |
| Random forest (300 trees) | 48/50 = 96% | 87–99% | 5/5 | 89.1% |
| Decision tree, Pi log only (depth 8) | 42/50 = 84% | 71–92% | 3/5 | 84.5% |
| Tier-1 rule table (sim rules) | 28/50 = 56% | 42–69% |  |  |
| Always hold_call | 22/50 = 44% | 31–58% |  |  |

## Correct per hidden fault

| Method | ambient_shift | camera_dropout | camera_scale | fan_blocked | feed_slip | feedstock | heater_offset | none | spool_slip | thermistor_bias |
|---|---|---|---|---|---|---|---|---|---|---|
| Decision tree (depth 8) | 4/4 | 4/4 | 4/4 | 6/6 | 5/6 | 6/6 | 4/6 | 3/3 | 6/6 | 5/5 |
| Decision tree, depth 4 (readable) | 4/4 | 4/4 | 4/4 | 6/6 | 5/6 | 5/6 | 3/6 | 3/3 | 6/6 | 5/5 |
| Random forest (300 trees) | 4/4 | 4/4 | 4/4 | 6/6 | 4/6 | 6/6 | 6/6 | 3/3 | 6/6 | 5/5 |
| Decision tree, Pi log only (depth 8) | 4/4 | 4/4 | 0/4 | 6/6 | 5/6 | 6/6 | 3/6 | 3/3 | 6/6 | 5/5 |
| Tier-1 rule table (sim rules) | 4/4 | 4/4 | 0/4 | 1/6 | 3/6 | 5/6 | 0/6 | 3/3 | 4/6 | 4/5 |

Files: predictions.csv (every answer), tree_rules.txt (the depth-4 tree as if/then rules).

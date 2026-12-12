# Shared feature definition: non-LLM tier-2 baseline

Goal: a decision tree that picks one action for a FrED fault from numbers only, scored on the same 50 multiple-choice
questions the language models take (`/mnt/models/fred-llm/olmicro/data/fred_actions.jsonl`). Two producers make rows
with exactly these columns; `train_eval.py` (lead) joins them.

Every feature is a float. Unknown = empty / NaN. Never guess a value that the source does not give, except the
defaults written below.

| Feature | Meaning | Simulator (window = last 40 log rows, 20 s) | Question text |
|---|---|---|---|
| `d_ratio` | camera diameter / target | median of nonzero `diameter_mm` / `target_mm`; NaN if fewer than 4 nonzero | the camera/measured diameter (stated mean, settled value, or midpoint of a stated range) / target |
| `spread` | diameter wander, (max−min)/target | (95th pct − 5th pct of nonzero `diameter_mm`) / target; NaN if fewer than 4 nonzero | stated range (lo to hi) → (hi−lo)/target; "wanders N%" → 2·N/100; "wanders by X mm" → 2·X/target; NaN if not stated |
| `zero_frac` | share of camera frames reading 0 | share of window rows with `diameter_mm` ≤ 0.05 | "36 of 40 were 0" → 0.9; "about one in ten gives a number" → 0.9; "80% read zero" → 0.8; "nearly every row 0" → 0.95; "one in a hundred reads 0" → 0.01; "all frames valid" / "no zero frames" / "every frame gives a reading" → 0; else NaN |
| `setpoint_c` | logged heater setpoint, °C | last `heater_set_c` | the logged/heater setpoint; if none stated, NaN |
| `set_minus_recipe` | logged setpoint − recipe setpoint | last `heater_set_c` − the run's recipe (the start setpoint) | recipe from "run sheet says", "recipe", "meant to run at", "operator entered", "changed from X to Y" (X is recipe); if no recipe is stated → 0 |
| `t1_minus_set` | control thermistor − setpoint | median `temp_c` − setpoint | thermistor 1 / control thermistor / first of "Thermistors a and b" / "both read a"; minus setpoint (if setpoint missing use recipe, else 95) |
| `t2_minus_set` | second thermistor − setpoint | median `temp2_c` − setpoint | second value of "a and b", "thermistor 2", "the second/other thermistor"; "both read a" → same as t1 |
| `duty` | heater duty, % | median `heater_duty` | latest stated duty ("fell from 15% to 11%" → 11); else NaN |
| `feed_rpm` | feed setting | last `feed_rpm` | stated feed rpm; else NaN |
| `spool_set` | spool setting, rpm | last `spool_set_rpm` | stated spool setting ("spool 31 rpm" with no set/read split counts as setting); else NaN |
| `spool_err` | encoder − setting, rpm | median `spool_rpm` − setting | stated reading − setting; else NaN |
| `fan_pct` | fan setting, % | last `fan_pct` | stated fan %; else NaN |
| `hand_ratio` | hand/caliper/micrometer diameter / target | true diameter (`truth.true_diameter_mm`, last row) × (1 + N(0, 0.01)) / target, present in 50% of samples, else NaN | caliper / micrometer / hand measurement value / target; else NaN |

Not features (text-only clues the tree cannot use): "fiber stays soft further down", "new stick loaded", "looks loosely
wound", trends like "still rising". This is deliberate: the baseline uses what a Pi log plus a recipe and an
occasional caliper check would give.

## Actions (labels), limits from `sim/fault_sim.py` ACTIONS

spool_up / spool_down (±2 rpm, range 15–50), feed_up / feed_down (±0.01 rpm, range 0.08–0.20), fan_up / fan_down
(±10 %, 0–100), heater_up / heater_down (±5 °C, 80–115), hold_call, stop. "Allowed" = the step stays inside the range.

## Label rule for simulator samples (lead's decision, mirrors the answer logic of the 50-question set)

Band = |d_ratio − 1| ≤ 0.05. Use the true fault name and sign of its severity (hidden from the tree).
- none, ambient_shift: hold_call if in band, else drop the sample.
- fan_blocked: fan_up if allowed, else hold_call.
- heater_offset: setpoint > 115 → stop; offset < 0 → heater_up if allowed else hold_call; offset > 0 → heater_down if
  allowed else hold_call.
- thermistor_bias: if true temperature > 115 → stop; else hold_call.
- camera_scale, camera_dropout: hold_call.
- feedstock, feed_slip, spool_slip: thick (d_ratio > 1.05) → spool_up if allowed, else feed_down if allowed, else
  hold_call; thin (d_ratio < 0.95) → spool_down if allowed, else feed_up if allowed, else hold_call; in band →
  hold_call.
- If d_ratio is NaN for a diameter fault (camera blind), drop the sample.

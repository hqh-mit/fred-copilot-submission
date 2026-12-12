# Failure Analysis Follow-Up — Round F1 (neon)

Tags: **O** observed (`file:line`/sim), **Q** quoted (brief/docs), **A** assumed. Checked against `docs/fmea/failure_modes.csv` (154 rows), `symptoms.csv`, `chains.csv`, and Round 1/SYNTHESIS's 12 additions.

## F1. Nine New Failure Modes (Not in CSV or Round 1)

|Domain / Mode|Mechanism & Manifestation (Tag)|Fix|Cheapest Confirming Test|
|---|---|---|---|
|**Mid-run hot restart** *(restarts)*|Restarting `main.py` at 95 °C resets `integral=0`; weak PID (`ki=0.001`) drops duty to 0%, cooling block to **85.6 °C in 4.7 min** (**O**, `sim/fault_sim.py:175,209-210`). Stick, wound-m, and 3-step counters zero (**A**).|Pre-load `integral` from steady-duty curve; persist counters.|Restart loop with `integral=0` at 95 °C (feed off); log 5 min.|
|**Traverse flange pile-up** *(takeoff, healthy parts)*|Spool rotates/translates on acrylic bar (**Q**, `FrED_2025_User_Manual_rev20261011.txt:84-86,293-295`). Flange dwell/stiction piles a ridge that sloughs → slack, diameter spike, uneven buildup (**A**).|Check bar slide; stop below flange.|Wind 15 min on marked spool; watch reversals, caliper OD left/mid/right.|
|**Spool blocking & creep** *(storage)*|Warm EVA coils bond overnight or creep under tension → unwind breaks or shifted caliper OD hours later, breaking X5 (**A**).|Caliper fresh at run end; leave 1 m loose tail.|Caliper 5 marked spots fresh vs. 2 h & 24 h; unwind 2 m next day.|
|**Shutdown melt-back plug** *(startup/shutdown)*|Cooling with stick seated lets melt wick and freeze in cold throat; next heat hits 95 °C while throat stays frozen → jam/snap (**A**).|Unload stick or purge 2 min before cool-down.|Heat 15 min, cool 1 h with stick in, reheat 95 °C, feed 0.12 RPM.|
|**1 Hz heater → 12 V ripple** *(healthy parts)*|1 Hz heater PWM (**O**, `WIRING.md:82`) pulses full current every 1 s on shared 12 V rail, pulsing DC spool speed/ADC on healthy PSU (**A**).|Block-average 1 s windows; verify rail ripple.|Meter 12 V and log 10 Hz `spool_rpm`: heater 0% vs. 50% 1 Hz PWM.|
|**Lens haze & clamp creep** *(slow ageing)*|EVA fumes coat lens/card, shrinking Canny edges (`100,250`); printed feed-clamp creeps `<60 °C` (below R1 melt), lowering pinch force (**A**).|Wipe lens daily; check wire px width & pull force.|After 2 h hot draw, compare wire px width before vs. after wiping lens.|
|**Hot shift handover** *(handover)*|Person B inherits warm FrED mid-stick, half-wound spool, and active Tier 2 trim → surprise runout or skewed baseline (**A**).|Run-header screen: stick left, wound m, active trim.|Unbriefed Teammate B reads warm FrED state from GUI alone (`<30 s`).|
|**Human–copilot conflict** *(copilot effect)*|Operator tweaks GUI against Tier 2 across 20 s lag (oscillation), or trusts green LED while Tier 2 masks drift (**A**).|Lock manual/copilot mode; 30-min caliper prompt.|2 pilots with unbriefed operator + 15% camera offset; time detection.|
|**4-machine queue** *(fleet contention)*|Four FrEDs on 27-min sticks (**Q**, `BRIEF.md:59`) average 1 reload every **6.8 min** (**O**). Overlapping breaks/reloads leave a hot FrED idling or dry (**A**).|Stagger starts ~7 min; alert 5 min pre-empty.|Time 1 reload+rethread; check if 2× service time exceeds safe hot-idle window.|

## F2. Production Problems That Are Not Failures

Nothing is broken, yet output, quality, cost, or time suffers.

|Problem (Tag)|How It Shows|Revealing Number|Columns Needed|Pi Detection Rule|
|---|---|---|---|---|
|**Warm-up & changeover** (**O/A**)|17.3 min to 2 °C, 30.1 min to 1 °C (**O**, `fault_sim.py`); reloads/purges eat time.|Availability `t_draw_in_spec/t_powered`; `t_warmup_s`, `t_changeover_s`.|`t_s, run_state, temp_c, heater_set_c, feed_rpm, diameter_mm`|Auto-tag states; flag `t_warmup_s>900 s` or availability `<60%`.|
|**Spool-buildup drift** (**Q/O/A**)|15.2 mm core (**Q**) + 40 m at 20–30 mm width (**A**) thins fiber **15–28%** (**O**, calc).|Slope (`mm/m`), rolling `Cpk`.|`t_s, diameter_mm, spool_rpm, wound_m, target_mm`|5-min slope `<-0.0005 mm/m` (`R²>0.6`) or EWMA drift `>3%` at fixed RPM.|
|**Throughput vs. quality** (**Q/O/A**)|31 RPM (89 m/h) uses half the 60 RPM cap (**Q**); 55–60 RPM raises pressure/spread (**O/A**).|Good `m/h` vs. `σ_d/target`.|`t_s, spool_rpm, feed_rpm, diameter_mm, target_mm`|Under-speed (`Cpk>1.5`, `rpm<40`); over-driven (`σ_d` `+30%` post step-up).|
|**Yield & scrap** (**A**)|Purge (2 min), splices, and stubs consume glue without usable fiber.|Yield `L_in_spec/L_drawn`; `m_good/m_stick`.|`t_s, feed_rpm, spool_rpm, diameter_mm, target_mm, stick_id`|Flag per-stick yield `<85%` or purge `>180 s`.|
|**Machine variation** (**Q/A**)|Heater gain spans 87–110% (**Q**, `sim/README.md:31`); motor slope & friction differ.|`|mean_i - fleet_mean|`; duty spread `%`.|`machine_id, recipe_id, t_s, heater_duty, spool_duty, diameter_mm, ambient_c`|Hub: flag 10-min mean `>2×` within-run SD or `>15%` duty offset.|
|**Operator bunching** (**Q/A**)|Synced starts empty 4 sticks together; machines wait idle.|Wait share `t_wait_op/t_session`; overlaps.|`machine_id, t_s, stick_rem_mm, run_state, op_ack_t`|Hub: warn if 2 empties fall `<5 min` apart or `t_wait_op>60 s`.|
|**PM timing** (**A**)|Gear dust, char, or haze raises duty/noise across sessions.|`σ_d`, `spool_duty`, `drop_rate` vs. `cum_draw_h`.|`machine_id, run_id, cum_draw_h, spool_duty, diameter_mm, drop_rate`|Flag PM if `σ_d` or `spool_duty` climbs `>15%` over ≥5 runs or `drop_rate>3%`.|

## F3. Diagnosis: Failure vs. Production Loss vs. Normal Variation

- **Normal variation:** stationary noise within baseline limits, healthy physics residuals → **do nothing** (tampering doubles variance).
- **Production loss:** healthy physics (sensors agree, actuators track), poor centering/speed/parity/availability → **tune, stagger, or PM**.
- **Failure:** abrupt step/dropout, safety breach, or broken physics residual → **act now, 3-step cap, or cut off**.

|Tier|Statistical Tools|Data Needed|Small-Sample Trap (12–18 Runs)|
|---|---|---|---|
|**Tier 1** *(Pi, live)*|Block-averaged `I-MR`, **EWMA** (`λ=0.1`), physics residuals (`temp/duty`, `d/rpm`).|1 steady 10-min baseline (~60 10-s blocks, **A**).|**Autocorrelation** (8 s wander + lag, **O**, `fault_sim.py:228-237`): raw 2 Hz rows shrink `σ` → false alarms. 1-run limits miss day/stick shift (`X3`).|
|**Tier 2** *(Pi, triggered)*|Bounded action map + act-and-check + 3-step cap (**Q**, `SYNTHESIS.md:30`).|20–50 sim/pilot cases; 0 training for cap.|Small pilots overfit one machine (`X7`); cannot split camera scale (`V4`) from slip without calipers.|
|**Tier 3 / Hub** *(between runs)*|**OEE accounting**, **`Cp/Cpk`**, **one-way ANOVA**, wear regression.|OEE: **Run 1**. `Cpk`: ≥30 blocks (≥5 runs). ANOVA: ≥3×3 runs. PM: ≥10 h.|3-run `Cpk` 95% CI spans ±40–60% (**A**). 2×2 ANOVA confounds machine with stick batch. 2-day PM trends are noise.|

## F4. Smallest Useful Simulation Before Dec 8

**Extend `sim/fault_sim.py` first (~40 lines), not a full fleet sim.**
- **Question:** *"How much good fiber does spool buildup lose over a 25–30 min stick, and how much does a geometric/EWMA spool-down recover without false fault trips?"* Add `spool_buildup`, `start_cold=True` warm-up, and OEE `loss_report()`.
- **Measured inputs (Dec 4, ~30 min):** traverse width `W_mm` and packed OD after 15–30 m (packing `η`); real 23→95 °C warm-up/purge time; stick length and reload/rethread time.
- **Validation:** One 25-min fault-free draw at 31 RPM with start/mid/end calipers; match thinning slope (`mm/m`, ±20%) and final OD (±15%).
- **Dec 7 bonus (only after real runs):** ~100-line `sim/fleet_sim.py` using *measured* service times comparing synced vs. 7-min staggered 4-FrED schedules, labeled simulated (**Q**, `Z5`).

## F5. Verdict and Scope (6 Days Left)

- **Verdict: Good with changes.** Add production-problem detection as an **analysis layer on the same CSV logs**—strengthens `3.3 data-FrED`, `3.4 multi-FrED`, and 45 pts of Evidence + Data Usefulness (**Q**, `2.sFrED_Project_Description_v1.md:39-40,78-80`) at near-zero cost. **Bad** if it delays Gate 1 (safety) or Gate 2 (cameras + logger) by half a day.
- **Two production problems with real data:** (1) **Spool-buildup drift** — appears in one 15–25 min stick, validates `sim/fault_sim.py`, gives clean before/after on 1–2 machines; (2) **Machine-to-machine variation** — delivers primary category `3.4 multi-FrED` (**Q**, `FrED_Copilot_Proposal_v2.md:10`) from the same ≥2-machine baselines (duty, mean/SD, post-calibration alignment). *(Logging `run_state` gives warm-up/changeover OEE for free.)*
- **Do NOT start:** PM ML (too few hours), pushing toward 60 RPM (breaks + `P11` >65 RPM bug), live 4-machine dispatch, re-tuning stock PID gains (overshoot risk; anti-windup + hot-restart pre-load only), new sensors, or FMEA rounds past F2.

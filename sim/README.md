# Fault simulator

Makes labelled FrED logs with a fault injected, and lets a policy act during the run. Standard library only.

```
python3 sim/fault_sim.py compare --seeds 10                                   # every fault, no action vs. rules
python3 sim/fault_sim.py run --fault spool_slip --policy rules --out runs     # one run
python3 sim/fault_sim.py dataset --runs 200 --out dataset                     # random faults for detector tests
python3 sim/fault_sim.py overlay real.csv --fault feed_slip --out faulted.csv # add a fault to a real healthy log
python3 sim/fit_heater.py DATA_DIR                                            # refit the heater
python3 sim/safety_rules.py --seeds 20                                        # fixed stop rules vs every fault
python3 -m unittest discover sim
```

**Simulated runs are not evidence for the report's metric.** Use them to debug the logger, the detector and the model before machine time. Label any simulated plot as simulated.

## Testing a model
A policy is any function that takes the log rows so far and returns one name from `ACTIONS`, or `None`. See `rules`. It is called once per simulated second. The gate (`_apply`) checks the name, limits and wait times, so an invalid answer is logged and does nothing. Answers are in a separate `truth/` folder: never put that folder in a prompt.

Use `run`-style simulation to test whether an action helps. `overlay` is for detectors only, because a recorded log cannot respond to an action. It needs one flat row per sample with `t_s` and the `LOG_COLUMNS` names, not the stock multi-table CSV.

## Stop rules
`safety_rules.py` holds the fixed rules that stop the machine before any model gets a say; a model can't undo them, and a stop always calls a person. Three watch the one thermistor (a reading that jumps, is out of range, or sits far below what the heater power implies: the stock PID then overheats the block, and there is no cutoff). Three more came from the novel-faults council: a heater stuck on (reading climbing with duty 0), a stalled spool, and a frozen log. Pass them as `simulate(..., guard=stop_guard())` so they keep watching after a call to a person. A stuck heater switch ignores a software stop, so there the stop's value is the fast call to whoever turns off the 12 V supply. On the log alone a reading drifting up with the heater off looks like a stuck heater, so `thermistor_bias` sometimes stops (the safe side). The thresholds are first guesses: set them from real logs (runs 1 and 5 below).

## Physics
- **Heater:** lumped heat balance with nonlinear loss, driven by the stock PID.
- **Melt:** viscosity rises as it cools (Arrhenius). Output lags feed, and high pressure makes the feed slip.
- **Diameter:** volume balance on the thinning neck. Settled diameter is `preform * sqrt(feed speed / pull speed)`.
- **Cooling:** Kase-Matsuo heat transfer sets the distance to freeze. The fan acts as cross-flow.
- **Camera:** sees the fiber after it travels from the neck, with noise and frames that read 0.

## What to trust
| Part | Source |
|---|---|
| Heater and thermistor noise | Fitted to real FrED logs from the 2.854 digital twin lab (github.com/harrykslee/DFM2_DigitalTwinLab, MIT). The extruder was off and the fan was almost always off. With one gain per log (87–110% of nominal) the open-loop error is 1–3.5 °C RMS. With a single gain, logs outside the fit are off by 3–10 °C. |
| Preform, gear, spool, motor line, PID gains | Stock `fred-device` code |
| Melt, cooling, camera distance and noise, natural variation | **Guesses**, marked `GUESS` in `Plant`. Each seed varies most of them by 15–40%. |
| Action limits and the ±10% tolerance | Placeholders |

## Runs that replace the guesses
1. 10 min steady run: natural variation, camera noise, dropped frames, tolerance band.
2. Spool step, 31 to 37 rpm: camera delay and the volume balance.
3. Feed step, 0.12 to 0.15 rpm: `melt_tau`.
4. Fan blocked 5 min: `fan_mps`, `neck_share`.
5. Heater setpoint 95 to 80 °C: `activation_j_mol`, `slip_start`, `slip_gain`.

Keep the runs used for tuning separate from the runs used for scoring.

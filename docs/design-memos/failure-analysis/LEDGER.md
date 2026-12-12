# Ledger: failure analysis council

**Seats:** Fable and Neon. **Luna: out from round 1** (Codex usage limit until 16 Dec, no memo).

## Lead's checks (done 2 Dec, read-only)
- **C1. H2, shorted thermistor: both designers are wrong about our Pis.** The installed library (mcp3xxx 1.4.22, also the pinned version) computes `(raw << 6) | (raw >> 4)`, so raw 1023 gives exactly 3.3 V and the stock code returns **0**, which means full heat. Raw 1022 reads 347 C and 1021 reads 287 C (heater off). A real short can flicker between the two. H2 stays a hazard and is erratic.
- **C2. First-sample windup (Fable): confirmed in our fitted heater model.** Closed loop pressed 5 min after app start on a 95 C setting peaks at 105 C, 10 min 119, 20 min 148, 60 min 255. Above 150 C the model is stretched past its data. Real logs show first dt of 23 to 49 s.
- **C3. Heater pin with no app (both): not floating high.** `pinctrl` shows GPIO 6 as input with pull-up but reading **low** on hung, isaac and baran Pis, so the board pulls it down. Not checked: yoon-pi, client-pi, and the pin during boot itself.
- **C4. 60 s at 100% duty from 95 C reaches about 134 C** in the model (Neon said about +40 C: agrees).
- **C5. Reference stripe in view breaks the stock width function.** Same formula, fiber edges at 300 and 443 px give 143 px. Adding a stripe at 500 to 560 px gives 260 px. So a stripe needs its own crop, or a wire that is in view only at the start and end.
- **C6. Encoder sign (Neon): open.** Closed loop negates (`spooler.py:133`), `calibrate()` and open loop do not. The clone has one commit ("Fixed based on working fred"), so history cannot say. It depends on the motor wiring. Test: turn the spool by hand with 12 V off and read the encoder.
- **C7. Shared chip select (Neon): open.** `spooler.py:50` uses spidev0.0, whose chip select is GPIO 8, the ADC's select line. The encoder uses GPIO 1. So the ADC may be selected while the encoder is read. The stock machine is said to work, so treat it as a suspect if readings look odd, not as a fault.
- **C8. Person's context:** lights, speech-to-text and voice mode already work (Q, 2 Dec). Dropping them costs more goodwill than it saves time.

## Points
| ID | Point | Fable | Neon | State |
|---|---|---|---|---|
| P1 | Verdict: good with changes. Keep the 154 rows as an appendix and work from a short, owned action board in gates (before heat, evidence, AI) | yes | yes | agreed |
| P2 | Rank by gate and severity, not one score | yes | yes (RPN misleads) | agreed |
| P3 | Add: first-sample windup and forward clock jump | yes | forward jump only | settled by C2: add both |
| P4 | Add: camera missing at launch crashes the app | yes | yes (V2 worse) | agreed |
| P5 | Add: stepper keeps feeding after heater stop | yes | yes | agreed |
| P6 | Add: plot drawing from the control thread; diameter only logged if "Start Camera Feed" was pressed; outputs dead after a loop error; uncropped camera calibration; line spread from the card edge; encoder sign; shared chip select; 12 V may feed the Pi | some | most | agreed to add |
| P7 | Cutoff: a second process must not share the pin or SPI. In-app limits, then a watchdog that kills the app and drives the pin low, then a thermal cutoff in series with the heater and a switched 12 V strip | yes | yes | agreed |
| P8 | Heartbeat time-out | 10 s | 5 s | settled by the lead: 10 s. Measured loop gaps reach 1.2 s, and 10 s of full heat is about 7 C |
| P9 | Exit wrapper in `start_fred.sh` as well as the watchdog | yes | watchdog does both | open |
| P10 | Thermal part: auto-reset 135 C bimetal switch, or one-shot fuse | either | 135 C NC switch, or 152 to 172 C fuse | open. Our setpoint cap is 115 C, the GUI allows 150 |
| P11 | Real run faults | feed loss (hidden software cut), spool sleeve, camera scale as trap | feedstock switch, spool sleeve (or fan clip if strong), camera scale | open |
| P12 | Drop the heater-offset fault | yes | yes | agreed |
| P13 | Separating V4 from P1 and F3 | wire of known size at start and end of every run, ruler on the stick, weigh fiber | stripe inside the camera view, live | open, see C5 |
| P14 | Number of runs and machines | 1 or 2 machines | 12 to 18 runs, 2 machines | open |
| P15 | Tier 3 | drop | 3 h test on 4 Dec, then 3B or drop | open |
| P16 | Voice, LEDs, accelerometer | drop | drop voice and accelerometer | open, see C8 |
| P17 | Safety flags: S5, S9, S10, S13, N3, Y1, R1 to Yes | S9 turns the heater off, S10 unreachable | yes to all | open |
| P18 | First ten rows | windup, S1+S7, S3, H1, S4, O5, U1, S2, H3, pin (now cleared) | S1, S3, S4, H1, H3, H7, V2, D1, V4, X1 | open |
| P19 | Order before any heat: cold checks, patched app, thermal part, then 65 C attended, then 95 C | yes | yes | agreed |
| P20 | Add to simulator: `thermistor_open`, `spool_buildup` | plus `long_step` | plus `combined`, 3-step cap in rules | open (which extras) |

## After round 2 (final)
Both accept C1, C2, C4, C5, C7, C8. Fable withdrew its H2 and S9 claims.
- **C3, narrowed (Neon is right):** a low reading on three idle Pis does not clear yoon-pi, the boot seconds, or the pin after a crash. Meter the heater terminals with the heater disconnected before any heat.
- **C6, accepted (Neon is right):** the closed loop negates the encoder and `calibrate()` does not, so both cannot be right on one machine. Do not run the stock motor calibration until the signs agree.

| ID | Final |
|---|---|
| P9 | Agreed: exit trap in `start_fred.sh` and a heartbeat watchdog. The stock script has `set -e`, so a plain last line would be skipped after a crash |
| P10 | Settled by the lead: either part, whichever can be in hand by 4 Dec. Cap the setpoint at 115 C either way |
| P11 | Settled by the lead: pilot spool sleeve, feedstock switch, fan clip and camera scale. A disclosed software feed cut is the backup. Keep the two that move diameter over twice the noise, plus camera scale as the trap |
| P13 | Agreed: known wire in view 10 s at start and end of each run, ruler on the stick, calipers on wound fiber. No live stripe |
| P14 | **The person's choice**, see SYNTHESIS |
| P15 | Settled by the lead: one cold 3 h test on 4 Dec, only if cameras, patch and logger are staffed. Never live |
| P16 | Agreed: keep lights and voice as they work today. Voice is status and notes only. Drop the accelerometer |
| P17 | S5, S9, S13, Y1, R1 agreed as Yes. S10 and N3 settled by the lead as Yes, because a wrong No costs more |
| P18 | Nearly the same list. Merged in SYNTHESIS |
| P20 | Agreed: `thermistor_open`, `long_step`, `spool_buildup`, 3-step cap. `combined` only if tier 2 runs |

# Follow-up ledger (F rounds, 2 to 3 Dec)
## Lead's checks
- **C9. Traverse: the spool does translate** (Q, manual lines 80-86: "rotation and single-axis translation"). Fable's row 3 (no traverse) is wrong as written. Neon's flange pile-up can still happen.
- **C10. Warm-up, checked on real logs.** The stock loop's warm-up depends on how long the app was open first (the first time step).
  - Real, 95 C, first step 49 s: settled within 2 C after 7.5 min. Model: 7.8 (this log was used in the fit).
  - Real, 75 C, first step 15 s: 8.1 min. Model: 8.4 (this log was not used in the fit).
  - So Neon's 17.3 min holds only when the first step is near zero, which is also what **capping the time step in the safety patch would cause**: model 17.4 min to within 2 C and 30 min to within 1 C. The patch needs an integral preload, or warm-up more than doubles.
- **C11. Hot restart (Neon): confirmed in the model.** Restart at 95 C with an empty integral drops to 85.6 C at 4.7 min. After 60 min it is still 0.5 C low.
- **C12. Heater switching does not explain the thermistor spikes** (both designers' hypothesis, Fable's test). Share of samples over 4 C from the local median: 11.7% at 0% duty, 12.6% at 10 to 20%, 3.9% above 40%. Spikes stay when the heater is off. Other 12 V ripple effects (spool speed) are still untested.
- **C13. Spool buildup reaches our tolerance inside one fault run.** Core 15.2 mm, 78% packed (A). Fiber after 22 m (one 15 min run) is 8% thinner with a 40 mm winding, 10% at 30 mm, 13% at 20 mm, 20% at 10 mm. After 40 m (one stick): 12, 15, 19, 28%. Neon's "20 to 30 mm gives 15 to 28%" should read 15 to 19%. With a 10% tolerance, **every fault run would be confounded** unless buildup is corrected or each run is short and starts on an empty spool. Winding width is not measured yet.

## Points
| ID | Point | Fable | Neon | State |
|---|---|---|---|---|
| Q1 | Verdict: good with changes, as an analysis layer on the planned logger and runs | yes | yes | agreed |
| Q2 | Show spool-buildup drift with real data | yes | yes | agreed |
| Q3 | Second production problem | start-up and stick-change loss | machine-to-machine variation, with loss tags free | open |
| Q4 | Decide in order: limit, marked window, chart signal, else hands off | yes | same three classes, plus physics residuals | agreed: Fable's order, with Neon's residuals at step 3 |
| Q5 | Charts on block averages, never raw rows | 30 s means | 10 s blocks | open: block length |
| Q6 | Report Cpk? | no | with 30 or more blocks | open |
| Q7 | Simulator: `spool_buildup` plus cold start and loss report first | buildup only | all three, about 40 lines | open |
| Q8 | Fleet simulator | optional, 100 lines | optional, 7 Dec | agreed: optional, after real runs, from measured times |
| Q9 | Do not start: predictive maintenance, speed sweep or 60 RPM, new sensors, live dispatch, dashboard | yes | yes | agreed |
| Q10 | Merged new modes: Fable 12, Neon 9, with overlap (12 V ripple, blocking, restart, four machines) | - | - | open: which survive, see F2 |

## Lead's re-check of C12 (Fable's challenge was right about the method)
- **C12b.** The first count mixed duty with temperature. Redone in volts inside 10 C bands from 75 to 115 C: samples over 26 mV from the local median are 5 to 11% at every duty level, including 0% (8.1, 8.7, 7.2, 5.9%). Overall noise is 14 to 22 mV RMS with no trend against duty. **The conclusion stands:** heater switching does not explain the spikes. They behave like constant voltage noise, which is worth more degrees when hot. Old C12 percentages should not be quoted.

## After round F2 (final)
- **C14. Warm-up fix, tested in the model by the lead.** Cold start to 95 C at heater gain 87, 100, 110%:
  - Time-step cap alone: settled within 2 C in 20.6, 17.4, 15.2 min.
  - Full preload from the start: 24.6, 26.4, 27.2 min, peak +3.7, +4.5, +5.1 C.
  - Fable (integral at zero until within 10 C, then preload): **never settles in 60 min, stalls 10 to 12 C low**, because the stock proportional gain cannot reach the band.
  - Neon (steady-duty feed-forward, integral only within 5 C, limited): **8.8, 5.9, 4.8 min, peak at most +1.1 C**. Also fixes the hot restart (lowest 93.6 C).
- **C13** is unchanged. Looser winding is worse (Neon: 16.6% at 55% packing, not rechecked by the lead).
- **Neon's deadband mode:** 2.538 x output - 51.3 acts on the controller output, not on the RPM, so the closed loop may compensate. Kept as a hypothesis.

| ID | Final |
|---|---|
| Q3 | The designers swapped sides. **Settled by the lead:** start-up and stick-change loss second, because it needs one working machine and no camera-scale match. Machine difference is a bonus, compared first on signals that do not use the camera. The person may overrule |
| Q5 | Settled: 30 s means for limits, 10 to 20 s medians for live triggers, shorten only if neighbouring means correlate under 0.3 |
| Q6 | Agreed: no Cpk. Report share of length in band |
| Q7 | Agreed: `spool_buildup`, cold start and hot restart with the patched controller. The lead settles the loss summary as one script on the log format |
| Q10 | 22 merged modes, K1 to K22, one parked. 2 supported in the model, the rest are hypotheses |
- **C14, other setpoints (Neon's fix, gain 87, 100, 110%):** 75 C: 7.4, 5.5, 4.6 min. 115 C: 10.6, 6.3, 5.1 min. Peak at most +1.3 C. The 115 C case at 87% gain misses Fable's 9 min limit.

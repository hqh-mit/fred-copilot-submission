# Synthesis: council on the failure analysis (2 Dec 2026)
Seats: Fable and Neon, two rounds. Luna was out (Codex usage limit). Tags and proof are in LEDGER.md.

## 1. Verdict
| The person's idea | Verdict |
|---|---|
| A failure analysis of every mode, all domains | **Good with changes.** The code hazards mostly hold up. 154 rows under one score is the wrong working tool for 6 days: use it as an appendix and work from the action board |
| Council on it | Found 12 missing modes and several wrong rows. The lead's checks also overturned two claims the designers made |
| Fault injection engine | **Good with changes.** Add three faults and a 3-correction cap |

## 2. Agreed, in build order
**Gate 1, before any heat**
1. Switched 12 V strip in reach. Nobody leaves a hot FrED. First check whether the PCB also powers the Pi.
2. With the heater disconnected, meter the heater output: Pi booting, idle, and after the app is killed. All four machines.
3. Check each thermistor at room temperature with a wiggle test. baran-pi first.
4. Safety patch to the stock app, safety only: stop buttons write 0, a heater-off button, feed and spool to 0 on stop, closing turns outputs off, outputs off before any pop-up, `time.monotonic()`, time step capped at 1 s, integral limited, setpoint maximum 115 C, no crash on a missed camera frame.
5. Cutoff inside the app: three readings in a row under 5 C or over 130 C, or duty over 50% for 60 s with under 2 C rise. It latches off.
6. Exit trap in `start_fred.sh` that drives GPIO 6 low, and a watchdog that kills the app after 10 s without a heartbeat and then drives the pin low. It never shares the pin or SPI with a live app.
7. Thermal cutoff in series with the heater wire, crimped, not soldered.
8. Cold test: unplug and short the thermistor, unplug the camera, kill the app. Then 65 C attended, then 95 C.

**Gate 2, evidence**
9. Continuous logger, running from the first heat. Diameter always logged.
10. Find working cameras. One owner for the camera. Fix the calibration crop and the zero frames.
11. Known wire in view for 10 s at the start and end of each run, ruler on the stick, calipers on wound fiber.
12. Do not run the stock motor calibration until the encoder signs agree. Turn the spool by hand with 12 V off first.
13. Copy all Pi scripts into the repo. Pilot the faults on 4 Dec.

**Gate 3, AI and demo**
14. One action gate on each FrED. Stop after 3 corrections in one direction and call a person.
15. Keep lights and voice as they are. Voice gives status and takes notes only.
16. Simulator: `thermistor_open`, `long_step`, `spool_buildup`, 3-step cap in `rules`.
17. Tier 3: one 3 h cold test on 4 Dec if people are free. Never during a draw.

**Parked:** accelerometer, second thermistor (unless CH1 to CH7 turn out to be reachable), wired addresses unless tier 3 goes ahead, live tier 3, heater-offset and room-change faults.

## 3. Remaining options (superseded by "Full agreement" below)
| Point | Fable | Neon | Lead's recommendation |
|---|---|---|---|
| Number of scored runs | 12 (2 repeats), plus 2 baselines | 12 to 18, at least 3 repeats | **18: 3 faults x 2 conditions x 3 repeats, two machines.** Two repeats cannot show spread. The proposal promised at least 5 repeats, so the report must say why it changed |
| Thermal part | 135 C switch, reusable and testable, but resets | 152 C one-shot fuse, latches, but cannot be tested | Whichever arrives by 4 Dec |

## 4. Top risks, merged
1. First-sample windup, with the clock jump. 2. Stop buttons that do not stop the heater. 3. Closing the window does not stop it. 4. Crash with the heater on. 5. Open or shorted thermistor. 6. Bad thermistor contact. 7. Heater MOSFET shorted. 8. No working camera. 9. No logger. 10. Wrong camera scale.

Schedule risk: cameras and the safety patch can use up 3 and 4 Dec.

## 5. What the lead got wrong in the analysis
- The first-sample windup was missing.
- H2 is erratic (0 or about 350 C), not a steady 0.
- H1 duty climbs to 100% within a minute, it does not stay at 95%.
- S9 called itself a nuisance, but the pop-up comes before the outputs are turned off.
- "Wait 60 s" when the temperature is over setpoint is unsafe. Cut the 12 V first.
- The second-process cutoff would have fought the app for the pin.
- "Calibrate each motor" would have used a routine whose sign disagrees with the closed loop.

## 6. The person's choices
(open)

# Follow-up synthesis (3 Dec 2026): more failure modes, and production problems
Seats: Fable and Neon, rounds F1 and F2. Luna still out.

## 1. Verdict
- **More failure modes: good.** 22 merged (K1 to K22). Most are guesses with a cheap test. K1 and K19 are supported by the heater model only.
- **Production problems: good with changes.** Do them as analysis on the logger's data, with no new hardware and no extra hot hours. Bad if they delay gate 1 or gate 2.

## 2. Agreed
1. Show spool-buildup drift with real data. It also validates the simulator, which the rubric asks for.
2. Order of diagnosis: limit value is a failure; marked window is a production loss; chart signal or broken physics outside a window is a special cause; otherwise hands off.
3. The logger needs seven event marks (heater_on, threaded, run_start, stick_loaded, spool_swapped, touch, run_end), feed and spool turn counters, and wall time beside monotonic time.
4. Report the share of length in band. No Cpk.
5. Simulator additions: `spool_buildup`, cold start, hot restart. Fleet simulator only after the real runs, from stopwatch times.
6. Do not start: predictive maintenance, a speed sweep or 60 RPM, new sensors, live dispatch of four machines, a dashboard for these numbers.

## 3. What changes in the earlier plan
- **Safety patch:** the time-step cap must come with feed-forward and a gated integral (C14), or warm-up gets much slower. Model only; test on one machine.
- **Fault runs:** measure the winding width first. Start every run on an empty spool, inject at the same wound length in both arms, score a fixed 5 min window after the fault. Use the same spool-speed correction in both arms if the baseline still drifts over 3%.
- Any app restart voids a run.

## 4. Remaining option (superseded by "Full agreement" below)
| Point | Fable | Neon | Lead's recommendation |
|---|---|---|---|
| Second production problem | machine difference (was start-up loss) | start-up and stick-change loss (was machine difference) | start-up and stick-change loss |

## 5. The person's choices
(open)

# Full agreement (3 Dec 2026)
Seats: Fable and Neon, rounds A1 to A4 in AGREEMENT.md. Luna still out. Both signed the same 15 texts. This replaces both "Remaining options" tables above. Two models agreeing is not proof: the numbers below are from the model or from arithmetic unless marked otherwise. No fiber has been drawn.

| ID | Agreed | Why both agree |
|---|---|---|
| A1 | Second production problem: start-up and changeover loss (warm-up, threading, spool swap, stick change). Stick change only with 3 or more marked changes. Machine difference is a small extra table | Works on one machine, needs no matching cameras, and 20 empty-spool starts give the data anyway. None of the four cameras worked on 2 Dec |
| A2 | 20 scored runs: 2 faults x with and without copilot x 5 paired repeats, plus 3 unscored camera-scale demonstrations. If time runs out, cut the second fault, never the repeats | 3 pairs all one way can still be luck 1 time in 8, 5 pairs 1 in 32. The proposal promised at least 5. Replaces the lead's earlier 18 |
| A3 | Runs of 8 min (3 healthy, 5 fault) on an empty spool, random order in pairs. Out of band in the last healthy minute, or any restart, voids the run. Voids are counted | Less buildup, half the hot time, and no credit for fixing an error that was there before the fault |
| A4 | The same buildup trim in both arms, in its own log column, after the GUI read. Test K20 cold first. One trimmed healthy run must drift under 3% | Buildup alone gives 2.8 to 8% in the 5 min window. A trim in the setting column gave 0 copilot actions in the model (C18). Trim plus 3 corrections can reach the motor's weak range (C21) |
| A5 | Warm-up fix: feed-forward, integral within 5 C, term limited to 8% duty, 1 s cap. One attended test: peak under setpoint + 3 C, within 2 C in 12 min at 95 C | The only version that neither stalls nor overshoots in the model (C14). Fable withdrew its own |
| A6 | 135 C switch or 152 C fuse, whichever is in hand first. No unattended heat either way | It is the last layer, so having one by 4 Dec matters more than which |
| A7 | Heartbeat 10 s | Full heat for 10 s adds about 7 C. Measured loop gaps reach 1.2 s |
| A8 | Pilot order: fan clip, software feed cut, software spool offset, feedstock splice. Software faults sized at 1.1 to 1.5 times the band. Keep two that start on time, show clearly, and can be fixed in 3 corrections, physical first. Call a person only if still out of band. RPM scaled and spool duty hidden from the copilot for the offset; truth kept and disclosed | Weak faults show nothing and strong ones cannot be fixed (C19, C22). The order guarantees some faults qualify. Without hiding duty, the answer is readable in the log (C23) |
| A9 | Tier 3: one cold 3 h test on 4 Dec, only if cameras, patch and logger have owners. Otherwise report it as designed, not built | Protects the 25-point evidence work |
| A10 | 30 s means for limits, 20 s medians for live triggers | Neighbouring means correlate 0.40 at 10 s, 0.22 at 20 s, 0.13 at 30 s in the model. The limit was 0.3 |
| A11 | Heater switching ruled out for thermistor spikes on the 2.854 logs only. One minute at 0% and 50% on our Pis | Those logs had the extruder and fan off |
| A12 | One loss script on the logger format, for real and simulated logs | One code path cannot disagree with itself |
| A13 | K1 to K22 as in `k-modes.csv`. K1, K18, K19 supported in the model, K22 parked, the rest hypotheses | Both read the full list. C17 supports K18 |
| A14 | S5, S9, S10, S13, N3, Y1, R1 are safety rows | The flag records the consequence, not how likely it is |
| A15 | Order: winding width, then gate 1 safety with logger and camera beside it (cold work), no heat before gate 1, then pilots, then paired runs, then the rest | Safety first without wasting people, and the first heat is recorded |

**Weakest part, in their words:** fault sizes, trim and warm-up rest on a model with guessed melt, cooling and camera values. The 4 Dec pilots may overturn A8, the sizes and the 8 min design.

**Lead's note:** the steps are the designers' agreement. The safety patch, the trim, the new simulator faults and the main Sheet tabs are still not written or changed.

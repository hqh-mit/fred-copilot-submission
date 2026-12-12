# Agreement rounds (opened 3 Dec 2026)

The person said: "Keep going until they reach agreement and why." So every point needs both designers' own yes, and a reason that can be checked. A lead's ruling does not count as agreement.

## How to vote
- Each point below has one **fixed text**. Vote on that text, not on the other designer's last position. This stops you swapping sides.
- Vote **ACCEPT**, or **AMEND** with the exact replacement text. Do not write "I accept if".
- For each point give: your vote; the one reason that decides it (tag O observed, Q quoted, A assumed); the strongest argument against your own vote; and what result would change your mind.
- **Do not accept to be polite or to finish.** If you think a text is wrong, AMEND it. A weak reason sends the point back.
- Where a number decides it, recompute it and say whether you get the same.
- You may reopen anything in SYNTHESIS.md that you no longer believe. Name it under "Reopened". No new failure modes.

## Lead's new checks
- **C15. Drift inside an 8 min run** (3 min healthy, 5 min fault, 30 RPM, 15.2 mm core, 0.36 mm fiber, calculated). Fiber thinning from minute 3 to minute 8, at 78% packing: 8.0, 4.9, 3.6, 2.8% for winding widths of 10, 20, 30, 40 mm. At 55% packing: 9.8, 6.3, 4.7, 3.7%. A 15 min run gives 20.8, 13.3, 9.9, 7.8% at 78%, and 16.9% for 20 mm at 55% (agrees with Neon's 16.6). So 8 min alone meets Fable's 3% limit only at about 40 mm.
- **C16. What repeats can show** (one-sided sign test, all pairs in the same direction): 2 pairs p = 0.25, 3 pairs 0.125, 5 pairs 0.031, 6 pooled pairs 0.016, 9 pooled pairs 0.002. The proposal promised "at least five runs per fault and condition, in randomized order, first on one machine and then on the others" (Q, `docs/proposal/FrED_Copilot_Proposal_v2.md:61`). The course text allows the plan to change as the project evolves (Q, project description 5.1).
- **C17. Buildup against the 3-correction cap**, run in a scratch copy of the simulator: healthy machine, no fault, `rules` policy, 30 seeds each, 78% packing.

| Winding width | Average spool-down corrections, 8 min | Runs with 3 or more, 8 min | Average, 15 min | Runs with 3 or more, 15 min |
|---|---|---|---|---|
| none (no buildup) | 0 | 0 of 30 | 0 | 0 of 30 |
| 10 mm | 3.2 | 30 of 30 | 5.1 | 30 of 30 |
| 20 mm | 1.8 | 1 of 30 | 3.1 | 30 of 30 |
| 30 mm | 1.1 | 0 of 30 | 2.2 | 5 of 30 |
| 40 mm | 0.8 | 0 of 30 | 1.8 | 1 of 30 |

  Model only. "Corrections" counts all done actions. It supports K18.

## The points
| ID | Fixed text to vote on |
|---|---|
| A1 | The second production problem shown with real data is **start-up and stick-change loss**. Machine-to-machine difference goes in as a small extra table only if two machines work |
| A2 | Scored runs: **two faults, 5 paired repeats each, with and without the copilot: 20 runs**, plus the camera-scale trap as 3 unscored demonstrations. If time runs out, cut the second fault, never the repeats. *(The earlier lead recommendation was 3 faults x 2 conditions x 3 repeats = 18.)* |
| A3 | Each scored run is **8 min: 3 healthy, then 5 with the fault**, on an empty spool, fault at the same wound length in both arms, order randomised in pairs. Any restart voids the run |
| A4 | The **same calculated spool-speed trim for buildup runs in both arms**, whenever the measured winding width predicts more than 3% drift in the 5 min window. It does not count toward the 3 corrections |
| A5 | Warm-up fix in the safety patch: keep the gains and the 1 s time-step cap; add steady-duty feed-forward; integrate only within 5 C; limit the integral term to 8% duty. Accept on one attended machine if the peak stays under setpoint + 3 C and it is within 2 C in **12 min at 95 C** |
| A6 | Thermal part: **a 135 C normally closed switch or a 152 C one-shot fuse, whichever is in hand first**, in series with the heater. Either is acceptable because it is the last layer, behind the in-app cutoff and the watchdog. No hot run unattended, with or without it |
| A7 | Heartbeat time-out is **10 s** |
| A8 | Pilot four faults on 4 Dec: spool sleeve, feedstock switch, fan clip, software feed cut. **Keep the two that move diameter by more than twice the healthy run-to-run spread.** Camera scale stays as the trap |
| A9 | Tier 3: **one cold 3 h test on 4 Dec, only if cameras, patch and logger already have an owner.** If it fails or is skipped, tier 3 is reported as designed, not built |
| A10 | Charts use 30 s means for limits. Live triggers use 20 s medians (what the `rules` policy already does). Shorten only if neighbouring means correlate under 0.3 |
| A11 | Thermistor spikes: **heater switching is ruled out as the main cause on the 2.854 logs only.** On our Pis it stays open until one minute of logging with the heater at 0% and at 50% |
| A12 | The loss summary is **one script that reads the logger's format**, and runs on real and simulated logs. Nothing about losses is calculated inside the simulator |
| A13 | K1 to K22 in the Sheet stand as written: K1, K19 and now K18 (C17) supported in the model, K22 (lens haze) parked, the rest hypotheses. K20 (buildup trim reaching the weak range of the spool motor) stays a hypothesis, tested with no fiber |
| A14 | Safety flags: S5, S9, S10, S13, N3, Y1 and R1 are all Yes |
| A15 | **Order for the rest of the week:** (1) measure winding width, cold; (2) gate 1 safety checks and patch; (3) logger and one working camera; (4) pilot faults; (5) paired runs; (6) everything else. Work on tier 3, voice or the fleet simulator never delays 1 to 5 |

## Round A1
At most 900 words, `roundA1-<name>.md`. Vote on A1 to A15. Read BRIEF.md, LEDGER.md (C1 to C14), SYNTHESIS.md and both roundF2 memos first. Do not read the other's roundA1 memo.

# After round A1
**Closed, both accepted the fixed text with a checked reason:** A2, A5, A6, A7, A9, A10, A11, A12, A14.

## Lead's checks after A1
- **C18. The trim can silence the copilot (model, 8 seeds per case, 8 min, 30 mm winding, fault at 3 min, corrections capped at 3 then call).** `rules` refuses to act if `spool_set_rpm` changed in the last 20 s (`sim/fault_sim.py`, `rules`). A continuous trim changes it all the time. With the trim inside that column: 0 actions in every fault case. With the trim in its own column: it acts. Out-of-band metres, no copilot against copilot: spool slip 25% 5.5 against 0.8, feed loss 25% 6.4 against 0.1. A healthy trimmed run drifts 0.0% and has no false action (the trim used the true width and packing, so this is the best case).
- **C19. A fault can be too strong or too weak to show anything (same runs).** Three 2 RPM steps move diameter about 9 to 11%. Feed loss of 35% still ends 9.5% thin with 2.2 m out of band and a call in 8 of 8. Feedstock change (-8% stick diameter) shifts 7.7% and blocked fan 1.2%: both stay mostly inside a 10% band. So in the model only the two large ones show a clear benefit. The fan and feedstock sizes are guesses until piloted.
- Fable's A13 request is done: `k-modes.csv` in this folder is the K1 to K22 list as imported to the Sheet.

## Joint texts for round A2
Each text merges both A1 memos. Only these six are open.

| ID | Joint text |
|---|---|
| A1 | The second production problem shown with real data is **start-up and changeover loss: warm-up, threading, spool swap and stick change**, from event marks. Stick change is reported only if at least 3 marked changes are logged. Machine-to-machine difference is a small extra table only if two machines work *(Fable's amendment; Neon accepted the narrower text)* |
| A3 | Each scored run is 8 min: 3 healthy, then 5 with the fault, on an empty spool, order randomised in pairs. **A run whose last healthy minute is outside the band is void and repeated. Any restart voids it.** Voided runs are counted and reported *(Fable's amendment plus the count)* |
| A4 | **Every scored run, in both arms, uses the same open-loop spool trim for buildup**, calculated from measured winding width and the wound diameter after one baseline (55% packing before that). **The trim is logged in its own column and never in the spool-setting column the copilot reads**, and it does not count toward the 3 corrections. If the trim would take the spool under 22 RPM, fix the traverse first. Two untrimmed 15 min baselines are kept to show the buildup problem. Before any scored run, one trimmed healthy run must drift under 3% from minute 3 to 8 |
| A8 | Pilot in this order: feedstock splice, fan clip, software feed cut, software spool-speed offset (stands in for the sleeve, which cannot be fitted mid-run). A fault qualifies if, in two pilots, it (a) starts within 30 s of minute 3 without anyone touching the fiber path, (b) moves the 30 s mean by more than twice the spread of healthy 30 s means **and** out of the tolerance band, and (c) can be brought back inside the band with at most 3 corrections. **Keep two, physical before software, then the larger shift.** Software faults are disclosed in the report and hidden from the log the copilot reads. Camera scale stays as the trap |
| A13 | K1 to K22 in `k-modes.csv` stand as written, except that **K18 becomes "Supported in the model"**, for windings up to 20 mm in 15 min and 10 mm in 8 min. K1 and K19 stay supported in the model, K22 parked, the rest hypotheses |
| A15 | Order: (1) measure winding width, cold; (2) gate 1 safety checks and patch, **and beside it the logger and one working camera, which are cold work**; no heat before gate 1 is done, and the logger records the first heat; (3) pilot faults; (4) paired runs; (5) everything else. Tier 3, voice and the fleet simulator never delay 1 to 4. If only one person is free, safety first |

## Round A2
At most 600 words, `roundA2-<name>.md`. Read the other's roundA1 memo, C18, C19 and `k-modes.csv`. For each of the six: ACCEPT, or AMEND with the exact replacement text. Give the deciding reason and the strongest argument against. Under "Reopened", say whether C18 or C19 changes any closed point. New topics are not allowed, but you may attack C18 and C19. The scripts are `~/.cache/fred-copilot-build/agree/fsim2.py` and `a8.py`.

# After round A2
**Closed, both accepted:** A1, A3, A13, A15. **Open:** A4 (Neon amended, Fable accepted the older text) and A8 (Fable amended, Neon accepted the older text).

## Lead's checks after A2
- **C20. Fable's point on A4 is right:** the stock loop reads the setpoint from the GUI widget every cycle (`spooler.py:142`), so the trim goes after that read.
- **C21. Neon's point on A4 is right on speed.** Starting at 31 RPM, after 8 min of trim, then after 3 spool-down steps: 10 mm at 78% 22.8 then 18.4 RPM; 20 mm at 55% 24.5 then 19.7; 30 mm at 78% 27.4 then 22.1; 40 mm at 78% 28.1 then 22.7. Whether the motor really stalls there is K20, still untested, because the calibration line acts on the controller output.
- **C22. Fault size sweep** (model, trimmed, 30 mm, 8 seeds, 3 corrections in total then call):

| Fault | Uncorrected shift | Out-of-band m, none | Out-of-band m, copilot | Calls |
|---|---|---|---|---|
| feed cut 20% | -10.1% | 3.26 | 0.02 | 0 of 8 |
| feed cut 22% | -11.2% | 5.48 | 0.03 | 0 of 8 |
| feed cut 25% | -12.9% | 6.44 | 0.10 | 3 of 8 |
| feed cut 30% | -15.8% | 6.71 | 0.53 | 8 of 8 |
| spool offset 20% | +11.8% | 5.34 | 0.39 | 3 of 8 |
| spool offset 25% | +15.5% | 5.47 | 0.77 | 8 of 8 |
| spool offset 30% | +19.5% | 5.11 | 2.81 | 8 of 8 |

  Many of those calls come when the fiber is back inside the 10% band, because `rules` acts at 5% (Neon's point). So the call rule must use the band. The scripts also cap 3 moves in total, while the agreed rule is 3 in one direction.

## Final texts for round A3
| ID | Text |
|---|---|
| A4 | **Every scored run, in both arms, uses the same open-loop spool trim for buildup**, calculated from measured winding width and the wound diameter after one baseline (55% packing before that). It is applied after the GUI setpoint read (`spooler.py:142`), logged in its own column, never in the spool-setting column the copilot reads, and does not count toward the 3 corrections. **Test K20 cold first (22 to 18 RPM, no fiber). If trim plus 3 spool-down steps would fall below the tested smooth-running speed (22 RPM before testing), fix the traverse, or raise the starting feed and spool together, before any baseline is recorded.** Two untrimmed 15 min baselines are kept to show the buildup problem. Before any scored run, one trimmed healthy run must drift under 3% from minute 3 to 8 |
| A8 | Pilot in this order: **fan clip, software feed cut, software spool-speed offset, feedstock splice.** Software faults are sized in the pilot for an uncorrected shift of **11 to 15%** (if the tolerance band is still 10%; otherwise 1.1 to 1.5 times the band). A fault qualifies if, in two pilots, it (a) starts within 30 s of minute 3 without anyone touching the fiber path, (b) moves the 30 s mean by more than twice the spread of healthy 30 s means and out of the tolerance band, and (c) can be brought back inside the band with at most 3 corrections. **Keep two, physical before software, then the larger shift.** After 3 corrections in one direction the copilot calls a person **only if the fiber is still outside the tolerance band**; otherwise it stops correcting and logs it. Software faults are disclosed in the report and hidden from the log the copilot reads. For the spool offset, the RPM column the copilot reads is scaled so it shows the set speed, as a real sleeve would; the true RPM is kept in the truth file and the report says so. Camera scale stays as the trap |

## Round A3
At most 350 words, `roundA3-<name>.md`. Vote on A4 and A8. Then sign off the whole package: "I agree with A1 to A15 as they now stand" or name the ID that stops you and the exact text you need. Last, one sentence on why this package is better than your own original plan, and one on the weakest part of it.

# After round A3
**Closed, both accepted:** A4. **Neon signed the whole package.** Fable signs it if one sentence is added to A8.

- **C23. Fable's leak is real.** A 25% offset at 31 RPM moves spool duty about 20 points (2.538 per RPM, `sim/fault_sim.py:43`), and `spool_duty` is in `LOG_COLUMNS` (`sim/fault_sim.py:128-129`), which a policy reads. A real sleeve would leave spool duty about normal.

## Final text of A8 for round A4
Same as in "Final texts for round A3", with this sentence in place of the RPM-column one:

"For the spool offset, the RPM column the copilot reads is scaled so it shows the set speed, as a real sleeve would, **and the spool-duty column is withheld from the copilot in every scored run, in both arms**. The true RPM and duty are kept in the truth file and the report says so."

## Round A4 (Neon only; Fable wrote the sentence)
At most 150 words, `roundA4-neon.md`: ACCEPT or AMEND, the deciding reason, the strongest argument against, and whether your sign-off on A1 to A15 stands with it.

# Closed (3 Dec 2026)
Neon accepted the A8 sentence and its sign-off stands. Fable wrote the sentence and signs with it. **Both designers agree on A1 to A15.** The final list with reasons is in SYNTHESIS.md, "Full agreement".

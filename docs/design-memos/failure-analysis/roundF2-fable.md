# Round F2: fable

## (a) The merged list
| Neon's mode | Verdict | Reason |
|---|---|---|
| Hot restart | **Keep**, as one restart family with my "settings reset" and "latch cleared" | C11 confirms it. One fix: state file on disk |
| Traverse flange pile-up | **Keep.** Replaces my "no traverse" row, wrong per C9 | One marked spool tests it |
| Blocking and creep | **Merge** with my wound-fiber row | Keep Neon's "caliper fresh" fix |
| Melt-back plug | **Merge** into M7 and F2 | New part is the fix: purge before cool-down |
| 1 Hz ripple | **Merge** with mine | Free to test once the logger runs. See (d) |
| Lens haze | **Kill** this week | Needs hours of fumes; the wire check catches it |
| Clamp creep | **Merge** into R1 and F3 | Same check |
| Hot handover | **Merge** into restart family | Same state file |
| Human against copilot | **Keep** the mode lock. **Kill** the two-pilot test | Two hot runs we cannot spare |
| Four-machine queue | **Merge** with my rule-1 row | Set hot machines per person |

**New (all hypotheses):**
1. **Buildup against the 3-correction cap.** Steady thinning (C13) makes tier 1 step the spool down repeatedly, so the cap calls a person every run. Test: run `rules` with `spool_buildup` in the simulator.
2. **Restart sag blamed on the fault.** A watchdog kill at 95 C gives a 9 C dip for minutes (C11) inside a scored run. Rule: any restart voids the run.
3. **Traverse period as a lookalike.** Reversals could put a wave in diameter that looks like P4 or M6. Test: time one stroke, look for that period in the baseline.
4. **Sleeve fault drifts.** A sleeve changes the core, so also the buildup rate; the fault's size moves during the run. Test: simulator, two core sizes.

## (b) Final answers
**Q3.** I change my answer: machine-to-machine variation, because the proposal's primary category is 3.4 multi-FrED (O: `FrED_Copilot_Proposal_v2.md:10`), and C10 shows warm-up time is partly a code artefact. Condition: compare on signals that do not pass through the camera first (holding duty at 95 C, warm-up time, spool duty per RPM). Compare diameter only after the same wire check on both. Start-up and stick-change loss go in a table from the event marks.

**Q5.** Blocks must outlast the time samples stay linked. Camera travel alone is about 6 s (A), so 10 s blocks will still be linked. Start at 30 s. On the first baseline, compute the correlation between neighbouring block means at 10, 20 and 30 s and use the shortest under 0.3.

**Q6.** Do not report Cpk. The process trends inside every run (C13), which breaks its assumption, and the tolerance is a placeholder. Report share of length in band instead.

**Q7.** I change my answer in part. Add `spool_buildup` plus cold start and hot restart with a preload option, because the patch must be tried in the model before metal (C10, C11). No loss report inside the simulator: one script against the logger's format, run on real and simulated logs.

## (c) C10 and C13
**C10.** Keep the time-step cap and integral limit. A slow warm-up would push people to open loop, the S1 route, so add:
- **Hold the integral at zero while the block is more than 10 C from setpoint.**
- **On entering that band, and on any restart inside it, set the integral to the holding duty** for that setpoint: the last steady duty saved on disk for that machine, else a table from the fit (about 11% at 95 C, A).

Limit the integral term to 30% duty. Leave the gains. Accept only if the model shows a peak under setpoint plus 3 C and within 2 C in 9 min, at 75, 95 and 115 C, with heater gain at 87% and 110% (Q: `sim/README.md`). The same rule fixes C11.

**C13.**
1. Measure the traverse stroke with a ruler, cold, first.
2. Every scored run starts on an empty spool, injects the fault at the same wound length in both arms, and scores a fixed 5 min window after onset. Buildup is then equal in both arms.
3. If the baseline still drifts more than 3% inside that window, add a fixed spool-speed correction from wound turns. It runs in both arms and does not count toward the 3-correction cap.
4. Report buildup from baselines only (Q2).

## (d) Challenges
**C12 is not conclusive.** The duty bins are also temperature bins. From the stock constants (O: extruder.py:89-93), a 4 C spike needs about 151 mV of noise at 20 C but only 26 mV at 95 C and 14 mV at 115 C (O: my calculation). High duty happens when the block is cold, where the same electrical noise makes much smaller temperature spikes. Redo the count in volts, or within one temperature band. Side fact: one ADC step is 0.5 C at 95 C and 0.9 C at 115 C.

**C9, C10, C11, C13:** no challenge. I rechecked C13 at 30 mm, 22 m: 9.6%.

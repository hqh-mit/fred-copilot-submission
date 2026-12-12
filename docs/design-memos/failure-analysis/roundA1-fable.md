# Round A1: fable

Tags: **O**, **Q**, **A**. Recomputed: C15 (ran `c15.py`; 20 mm by hand gives 4.9%, same) and C16 (same; one reversed pair in five gives p = 0.19).

**A1. AMEND.** Replacement: "The second production problem shown with real data is **start-up and changeover loss: warm-up, threading, spool swap and stick change**, from event marks. Stick change is reported only if at least 3 marked changes are logged. Machine-to-machine difference goes in as a small extra table only if two machines work."
- Reason: A2 and A3 give 20 empty-spool starts but only 3 to 6 stick changes (A: 160 min of feed), and those fall between runs.
- Against: I voted for machine variation in F2; but this needs only one machine.
- Change my mind: a plan that puts 3 stick changes inside logged runs.

**A2. ACCEPT.**
- Reason: 3 pairs cannot beat p = 0.125; 5 reach 0.031 (O: C16).
- Against: one reversed pair gives 0.19; show every pair.
- Change my mind: a pilot cycle (run, swap, rethread) over 30 min.

**A3. AMEND.** Add one sentence: "A run whose last healthy minute is outside the band is void and repeated."
- Reason: otherwise the copilot arm is credited for fixing an error present before the fault (A).
- Against: more voided runs.
- Change my mind: pilots always in band by minute 2.

**A4. ACCEPT.**
- Reason: untrimmed drift is 4.9 to 8.0% at 20 to 10 mm (O: C15). A trim with the wrong packing still leaves under 2% (O: 9.8 minus 8.0).
- Against: it hides buildup; Q2 needs untrimmed baselines.
- Change my mind: a trimmed healthy run drifting over 3%.

**A5. ACCEPT.** I withdraw my F2 design.
- Reason: with gain 1, holding 11 to 13% duty needs an 11 to 13 C error, outside my 10 C band, so mine stalls (O: arithmetic, agrees with C14). Feed-forward removes that.
- Against: the model was fitted with the extruder off.
- Change my mind: the attended test failing its limits.

**A6. ACCEPT.**
- Reason: third layer, no run unattended; arrival date matters more than type (A).
- Against: a fuse cannot be tested; a switch lets a stuck heater cycle at 135 C.
- Change my mind: both in hand the same day; then the switch.

**A7. ACCEPT.**
- Reason: 10 s at full duty is about 7 C (O: C4), and gaps reach 1.2 s (Q: P8).
- Against: 7 C more on a hung app at 115 C.
- Change my mind: gaps over 5 s on the patched app.

**A8. AMEND.** Replacement: "Pilot four faults on 4 Dec: spool-speed offset in software (standing in for a sleeve), feedstock switch, fan clip, software feed cut. **Keep the two that can be switched on at minute 3 without touching the fiber path, and that move the 30 s mean diameter by more than twice the spread of healthy 30 s means, in two pilots each.** Camera scale stays as the trap."
- Reason: a physical sleeve must be fitted before the run, so it cannot follow A3's healthy-then-fault order (A). Run-to-run spread cannot be known from one or two healthy runs.
- Against: software faults look less physical.
- Change my mind: a sleeve that clips on while turning, or a splice whose arrival repeats within 30 s.

**A9. ACCEPT.**
- Reason: its own condition protects 4 Dec (Q).
- Against: three hours on the busiest day.
- Change my mind: pilots unfinished that evening; then skip.

**A10. ACCEPT.**
- Reason: camera travel is about 6 s (A); shorter blocks stay linked.
- Against: 3 healthy minutes give 6 means; limits must come from baselines, which trend with buildup.
- Change my mind: measured correlation under 0.3 at 10 s.

**A11. ACCEPT.**
- Reason: duty bins are temperature bins; a 4 C spike needs 151 mV at 20 C, 26 mV at 95 C (O: from extruder.py:89-93).
- Against: one minute may miss rare spikes.
- Change my mind: the count redone in volts.

**A12. ACCEPT.**
- Reason: one code path cannot disagree with itself (A).
- Against: the simulator must first write the logger's columns.
- Change my mind: logger format not fixed by 5 Dec.

**A13. AMEND.** Add: "A snapshot of K1 to K22 is saved in `docs/fmea/` before this point closes."
- Reason: I cannot read the Sheet under section 6, and no K row exists in the repo (O: `grep K18 docs/fmea` finds nothing). I will not accept text I have not seen. I do accept the statuses; C17 supports K18 only at 10 mm for 8 min and up to 20 mm for 15 min.
- Against: snapshots go stale.
- Change my mind: reading the list.

**A14. ACCEPT.** I drop my objection on S10 and N3.
- Reason: the flag records consequence; likelihood has its own column (O: CSV).
- Against: S10 cannot be triggered today (O: user_interface.py:29) and N3's part is parked.
- Change my mind: flags used as a must-fix-before-heat list.

**A15. AMEND.** Replace item (3) with: "(3) logger and one working camera: cold work that starts at once beside (2); no heat before (2) is done".
- Reason: no camera was found on 2 Dec (Q: V2) and camera work needs no heat.
- Against: splits attention from the patch.
- Change my mind: only one person free on 3 Dec.

## Reopened
- My F2 warm-up design: wrong, see A5.
- SYNTHESIS section 3, "18 runs": replaced by A2.

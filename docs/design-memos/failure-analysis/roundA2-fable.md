# Round A2: fable

**A1. ACCEPT.**
- Reason: 20 empty-spool starts give start-up and swap data on one machine with no camera match (A).
- Against: the proposal's primary category is multi-FrED (O: `FrED_Copilot_Proposal_v2.md:10`), which gets only a small table.

**A3. ACCEPT.**
- Reason: the void rule stops the copilot arm being credited for an error present before the fault; the count keeps it honest (A).
- Against: buildup is steepest on an empty core (O: `c15.py`, 8.0% for minutes 3 to 8 against 5.5% for 10 to 15, at 10 mm). A4 must carry that.

**A4. ACCEPT.**
- Reason: a trim in the spool-setting column gives 0 copilot actions (Q: C18), so the separate column is required. The under-3% test on a real run is the only check that is not circular.
- Against: new code in the spool loop before scored runs. The stock loop reads its setpoint from a GUI widget every cycle (O: spooler.py:142), so the trim must be applied after that read or it silently does nothing.

**A8. AMEND.** Two changes: pilot order, and a size for the software faults. Replacement:

"Pilot in this order: fan clip, software feed cut, software spool-speed offset (stands in for the sleeve, which cannot be fitted mid-run), feedstock splice. Software faults are sized for an uncorrected shift of 12 to 18%. A fault qualifies if, in two pilots, it (a) starts within 30 s of minute 3 without anyone touching the fiber path, (b) moves the 30 s mean by more than twice the spread of healthy 30 s means **and** out of the tolerance band, and (c) can be brought back inside the band with at most 3 corrections. **Keep two, physical before software, then the larger shift.** Software faults are disclosed in the report and hidden from the log the copilot reads. Camera scale stays as the trap"

- Reason, order: in the model feedstock shifts 7.7% and the fan 1.2%, both inside the band (Q: C19). If 4 Dec runs short after the two physical pilots, nothing qualifies and there are no scored runs. The fan clip takes minutes, so it stays first. The splice must arrive within 30 s, which is 1.9 mm of stick travel (O: 0.062 mm/s), so it goes last.
- Reason, size: three 2 RPM steps correct about 9 to 12% (O: sqrt(30/36) = 0.913, sqrt(30/24) = 1.118; agrees with C19). So passing both (b) and (c) needs a shift of 10 to about 20%. A 25% feed cut gives 13.4%, a 25% spool offset 15.5% (O).
- Against: the model's fan and feedstock sizes are guesses, and an all-software result looks weaker.
- Change my mind: time for all four pilots; then the joint text is fine.

**A13. ACCEPT.**
- Reason: I have read `k-modes.csv`; K18's limits match C17 and K5 matches C13 (O).
- Against: under A4, K18 should not occur in scored runs (Q: C18); "supported" describes untrimmed runs.

**A15. ACCEPT.**
- Reason: camera and logger need no heat, and the first-heat log is the only record of the A5 test (A).
- Against: the patch gets less attention on 3 Dec.

## Reopened
None. C18 and C19 change no closed point; A2's "cut the second fault" becomes more likely to be used.

On C18: the 0.0% healthy drift proves nothing, because the model's trim uses the model's own width and packing. Only A4's real run tests it.

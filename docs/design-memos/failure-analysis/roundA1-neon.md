# Agreement Round A1: neon

Tags: **O** observed/recomputed, **Q** quoted, **A** assumed.

**A1 ACCEPT.** Why (O): works on one FrED from 7 marks without cross-machine camera matching (`V4`, `failure_modes.csv:48`), needed when 0/4 cameras worked Dec 2 (`:46`). Against: proposal puts `3.4 multi-FrED` primary (`FrED_Copilot_Proposal_v2.md:10`); warm-up reflects C10. Flip: two calibrated cameras working Dec 4 evening.

**A2 ACCEPT.** Why (O): recomputed C16 sign test matches—5 pairs give p=0.03125 (<0.05/fault; 10 pooled 0.0010) vs 3 pairs 0.125, keeping the 5-repeat floor (`FrED_Copilot_Proposal_v2.md:61`). Against: two faults narrow scope; 20+3 runs take ~4–5 h. Flip: turnaround >25 min/run on one FrED, or one fault passing pilot.

**A3 ACCEPT.** Why (O): recomputed C15 matches (`c15.py`: 8.0/4.9/3.6/2.8% for 10–40 mm, 78%; `fault_sim.py` Q: 7.8/4.8/3.5/2.7%), halving hot time while 8-min `fault_sim.py` (onset 180 s) separates `spool_slip` and `feed_slip` (both 10/10). Against: empty 15.2 mm core maximizes buildup; 5 min is tight for splices. Flip: pilot splice >2 min or unmountable sleeve.

**A4 AMEND.** Text: "The **same calculated spool-speed trim for buildup runs in both arms** whenever measured winding width and one baseline OD (or 55% packing before baseline) predict >3% total drift across the 8 min run, with spool RPM floored above the motor deadband (K20). It does not count toward the 3 corrections" Why (O): recomputed C17 (`run.py`, `fsim.py`) shows W=40 mm (78%) has 2.8% 3→8 min drift (trim off under A4) yet 4.6% 0→8 min thinning and 0.77 false `spool_down`/run (1.13 at 55%, 3→8 min 3.7%) since `rules` checks minute-0 `target_mm` (`fault_sim.py:303-304`); width omits packing, and W=10 mm (55%) trims to 21.2 RPM near the 20.2 RPM intercept (`:43-44`). Against: re-centering `target_mm` at 3 min avoids W=40 trim. Flip: baseline <3% 0→8 min thinning, zero false `spool_down`.

**A5 ACCEPT.** Why (O): recomputed C14 (`fault_sim.py:201-212`) matches—95 C (87/100/110% gain): 8.69/5.85/4.82 min (peak ≤+1.07 C); 115 C: 10.53/6.18/4.98 min (≤+1.34 C); hot restart dips −1.36 C. Against: fan-off 2.854 fit (`sim/README.md:31`); 87% gain at 18 C takes 12.8 min. Flip: attended 95 C test >+3 C or >12 min.

**A6 ACCEPT.** Why (A): both sit between 115 C cap (`fault_sim.py:121`) and runaway; in-hand Dec 4 beats delay (`LEDGER.md:47`). Against: 135 C switch cycles on shorted MOSFET `H7` (`failure_modes.csv:8`); 152 C fuse is untestable. Flip: both in hand Dec 4 (pick 152 C fuse), or unattended heat.

**A7 ACCEPT.** Why (O): recomputed 10 s at 100% duty adds +6.84 C (+7.63 C at 110%) from 95 C, reaching 121.5–122.3 C from 115 C (matches `LEDGER.md:25` "about 7 C"), under 130 C, clearing 1.2 s gaps. Against: 5 s halves rise (~3.5 C). Flip: post-patch 1 h log max gap <0.5 s (use 5 s) or stalls >10 s.

**A8 AMEND.** Text: "Pilot four faults on 4 Dec: spool sleeve, feedstock switch, fan clip, and disclosed software feed cut (backup). **Keep the two physical faults with the largest diameter shift exceeding both twice healthy spread and the baseline tolerance band**; use software feed cut only if fewer than two physical faults pass. Camera scale stays as the trap" Why (O): 8-min `fault_sim.py` (10 seeds) gives 0.36% run-to-run SD; `fan_blocked` shifts −1.0% (2.9× SD, passing A8) yet `rules` beats `none` 1/10 runs, and all four pass 2× SD without preferring physical faults over backup (`LEDGER.md:48`). Against: a ~5% band makes 2× spread enough. Flip: Dec 4 baselines showing run-to-run SD >5%.

**A9 ACCEPT.** Why (Q): caps Tier 3 at one cold 3 h check, protecting Gate 1–2 and rubric honesty (`2.sFrED_Project_Description_v1.md:29`). Against: 3 h Dec 4 competes with dead cameras (`failure_modes.csv:46`) and missing IPs (`:113,130`). Flip: cameras, patch, or logger unbuilt Dec 4 noon.

**A10 ACCEPT.** Why (O): recomputed healthy lag-1 autocorrelation (`fault_sim.py`, 20 seeds): 0.404 at 10 s (fails <0.3), 0.219 at 20 s, 0.127 at 30 s; `rules` uses 20 s medians (`:292,303`). Against: 20 s adds ~10 s lag; 30 s leaves 6 blocks in 8 min. Flip: baseline with 10 s correlation <0.3 and zero false triggers.

**A11 ACCEPT.** Why (O): C12b clears heater PWM on 2.854 logs (`LEDGER.md:83`), taken extruder/fan off (`sim/README.md:31`), leaving loaded Pis untested. Against: 0.5 s LPF (`extruder.py:167`) and 3-sample cutoff mask single spikes. Flip: 1-min 0%/50% Pi log showing equal mV RMS or higher 50% spikes.

**A12 ACCEPT.** Why (A): one script on logger CSV keeps real and simulated loss math identical without bloating `fault_sim.py`. Against: `fault_sim.py:128` lacks 7 marks (`SYNTHESIS.md:70`). Flip: schema diverging so adapting `fault_sim.py` delays runs.

**A13 ACCEPT.** Why (O): recomputed C17 (`run.py`) matches (10 mm: 3.23, 30/30 at 8 m; 20 mm: 1.77, 1/30 at 8 m; 3.13, 30/30 at 15 m), supporting K18; `spooler.py:155-159` confirms `rpm_to_duty_cycle(output)` acts on PID output, keeping K20 hypothesis. Against: K1–K22 live in external Sheet. Flip: unloaded 22→18 RPM stall (confirms K20), or Sheet differing from `LEDGER.md`.

**A14 ACCEPT.** Why (O): code confirms heat/remote-motion paths on all seven (`main.py:55,63-67`, `extruder.py:188,219`, `failure_modes.csv:58,83,87,88,91,131,135`). Against: `S10` unwired; `N3` moot if CH1–CH7 unrouted (`:59`). Flip: deleting `calibrate()` (`S10`) and dropping second thermistor (`N3`).

**A15 ACCEPT.** Why (Q): protects safety before heat and 25-point evidence (`2.sFrED_Project_Description_v1.md:78`). Against: Gate 1 warm-ups in (2) before logger (3) miss logging A5/A11 unless paired. Flip: logger <1 h to embed in (2), or cameras dead past Dec 4.

Reopened: none.

A1, ACCEPT
A2, ACCEPT
A3, ACCEPT
A4, AMEND
A5, ACCEPT
A6, ACCEPT
A7, ACCEPT
A8, AMEND
A9, ACCEPT
A10, ACCEPT
A11, ACCEPT
A12, ACCEPT
A13, ACCEPT
A14, ACCEPT
A15, ACCEPT

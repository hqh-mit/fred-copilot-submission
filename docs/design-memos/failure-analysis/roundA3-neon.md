# Agreement Round A3: neon

**A4: ACCEPT.**
- **Reason (O):** `spooler.py:142` reads the GUI setpoint each cycle (matches C20), so trim must sit after that read and stay out of `spool_set_rpm` to prevent C18's zero-action freeze. Recomputing C21 in `fsim2.py` (31 RPM, 8 min trim, then 3 down steps) gives 23.1→18.7 (10 mm/78%), 24.8→20.0 (20 mm/55%), 27.6→22.2 (30 mm/78%), and 28.3→22.9 RPM (40 mm/78%)—same split as C21 (~0.3 RPM higher from 0.35 vs 0.36 mm fiber). Cold K20 testing and the real <3% trimmed check guard against stall and model error.
- **Against:** Adds loop code before scored runs; flange pile-up (K4) can break open-loop trim.
- **Flip:** Trimmed real run drifting >3% after fixing traverse, or K20 stalling at 22 RPM with no faster clean melt.

**A8: ACCEPT.**
- **Reason (O):** Recomputed C22 in `sweep.py` (exact match). Under the band-based rule (3 same-direction steps, call only outside ±10%), `feed_slip` 0.22–0.28 (−11.2% to −14.6%) and `spool_slip` 0.20–0.25 (+11.8% to +15.5%) cut bad fiber from 5.34–6.63 m to 0.03–0.77 m with 0/8 calls, while `spool_slip` 0.30 (+19.5%) still calls 5/8. Pilot order protects the schedule if splice timing (±30 s = 1.9 mm) misses; physical faults still win if they pass; RPM scaling plugs the encoder leak.
- **Against:** Running short before the splice could leave two software faults, and unmasked `spool_duty` could hint at the offset to Tier 2.
- **Flip:** `spool_duty` leaking to Tier 2, or real noise making a 15% shift unrecoverable in 3 steps.

**Sign-off:** I agree with A1 to A15 as they now stand.

**Better than my original plan:** This package fixes first-sample windup, spool-buildup confounding, and my broken live-stripe idea before heat, while trading a risky two-machine split for 5 paired repeats per fault on one working machine.

**Weakest part:** Trim, warm-up, and fault sizing still rest on the simulator while zero of four cameras worked on 2 Dec, so one hardware surprise on 4 Dec could shrink us to software faults or a single fault.

A4: ACCEPT
A8: ACCEPT
Sign-off: yes

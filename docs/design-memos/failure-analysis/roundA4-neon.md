# Agreement Round A4: neon

**A8: ACCEPT.**

- **Reason (O):** Recomputed C23 (`sim/fault_sim.py:43,152,258`): a 25% offset at 31 RPM shifts `spool_duty` by 19.7 points (15.7 at 20%), and `LOG_COLUMNS` (`:128-129`) exposes it to Tier 2. That leaks the fault (K15) when a real sleeve leaves duty normal. Hiding `spool_duty` from the copilot in every scored run and both arms stops column-absence leaks without faking motor duty. Checked A1 to A15: nothing breaks. `rules` (`:290-305`) does not read `spool_duty`; safety and stall cutoffs run inside the app; true duty stays in truth files and baselines for A1 machine comparison, A4/K20 checks, and A12 logs.
- **Against:** Hides a real motor-load signal from Tier 2, even if physical faults win the pilots.
- **Sign-off:** Stands. I agree with A1 to A15 as they now stand.

A8: ACCEPT
Sign-off stands: yes

# Agreement Round A2: neon

Tags: **O** observed/recomputed, **Q** quoted, **A** assumed. Recomputed C18/C19 (`a8.py`, `fsim2.py`): exact match (`spool_slip` 5.47→0.77 m, `feed_slip 0.25` 6.44→0.10 m, 0 actions with trim in `spool_set_rpm`; `feed_slip 0.35` −9.5%, 2.22 m, 8/8 calls; `feedstock` −7.7%; `fan_blocked` −1.2%).

**A1 ACCEPT.** Why (O): stock feed is 3.70 mm/min (`sim/fault_sim.py:41,152`), using 592 mm over 20×8 min (3.0×200 mm or 5.9×100 mm sticks, `BRIEF.md:59`, `roundA1-fable.md:6`), while empty spools give ≥20 swaps/threadings from the 7 marks (`SYNTHESIS.md:70`); n≥3 avoids a 1-sample claim. Against: swaps reflect our A3 protocol; proposal lists `3.4 multi-FrED` primary (`FrED_Copilot_Proposal_v2.md:10`). Flip: two calibrated cameras Dec 4.

**A3 ACCEPT.** Why (O): minute-3 check blocks crediting pre-fault fixes and void counts prevent cherry-picking; in `fsim2.py` (30 seeds, 30 mm trimmed), 0/30 healthy runs fail minute-3 non-zero 30 s/60 s means (A10 + `V1`, `failure_modes.csv:45`). Against: raw frames (`sim/fault_sim.py:58,320`) fail 22/30 on 0-mm drops, and a pre-fault copilot (`:264`) can rescue a bad start whose control twin voids. Flip: >20% voids or frequent pre-fault actions.

**A4 AMEND.** Replacement: "Every scored run, in both arms, uses the same open-loop spool trim for buildup, calculated from measured winding width and the wound diameter after one baseline (55% packing before that). The trim is logged in its own column and never in the spool-setting column the copilot reads, and it does not count toward the 3 corrections. Test K20 cold (22 to 18 RPM); if trim plus 3 spool-down steps would fall below the tested smooth-running RPM (22 RPM before testing), fix the traverse or raise starting feed and spool together first. Two untrimmed 15 min baselines are kept to show the buildup problem. Before any scored run, one trimmed healthy run must drift under 3% from minute 3 to 8."
Why (O): C18 matches; 55% vs 78% packing error stays ≤2.91% (3→8 min). Healthy-only trim misses 3 `spool_down` steps (−6 RPM): in `fsim2.py` (`feed_slip 0.25`, 8 seeds), 10 mm/78% and 20 mm/55% clear 22 RPM healthy (22.9, 24.5) yet hit 18.3 and 19.7 RPM with 0% duty in 8/8 (`sim/fault_sim.py:43-44`, 20.2 RPM intercept). Against: `spooler.py:155-159` maps PID output, so closed loop may hold 18 RPM. Flip: cold K20 holding 17 RPM and winding ≥30 mm.

**A8 ACCEPT.** Why (O): fixes A1 flaws and C19 bounds. In `fsim2.py`, healthy 30 s SD is 0.96% (2×=1.92%); 3×2 RPM steps (`sim/fault_sim.py:115-116`) shift +11.4%/−8.5%, recovering −19.2% to +20.2% into ±10%. Physical-first, out-of-band, recoverable, hidden from copilot-read columns (`k-modes.csv:16`) works. Against: software spool offset must mask encoder/duty leaks; splices may miss ±30 s. Flip: clip-on sleeve or band >±15%.

**A13 ACCEPT.** Why (O): `k-modes.csv:1-23` verified; K18 (`:19`) matches C17 (`AGREEMENT.md:21-22`, 30/30 at 10 mm/8 min, 20 mm/15 min), and K1/K19/K20/K22 match `LEDGER.md`. Against: K14 (`:15`) omits A11's 2.854-only caveat. Flip: cold K20 stalling at 20 RPM.

**A15 ACCEPT.** Why (Q): lets 4 students (`BRIEF.md:27`) fix cameras (`failure_modes.csv:46`) and logger beside Gate 1 while blocking heat until Gate 1 passes and logging first heat (`SYNTHESIS.md:23`). Against: splits effort if short-handed (covered by one-person rule). Flip: Gate 1 needing all four.

## Reopened
None of the nine closed points (A2, A5–A7, A9–A12, A14) change under C18 or C19. A4's separate column solves C18 without altering A10's 20 s window. C19 reinforces A2, with two script caveats: `a8.py:3-10` caps 3 *total* moves, not 3 *same-direction* (`SYNTHESIS.md:30`), making `feedstock −0.08` call 8/8 at −4.6% instead of −1.2% (0/8); `sim/fault_sim.py:304,310` mixes ±5% triggers with a ±10% band, so `spool_slip 0.25` (+5.7%) calls 8/8 inside band.

A1, ACCEPT
A3, ACCEPT
A4, AMEND
A8, ACCEPT
A13, ACCEPT
A15, ACCEPT

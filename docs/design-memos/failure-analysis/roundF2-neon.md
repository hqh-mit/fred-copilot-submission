# Round F2: neon

Tags: **O** observed (`file:line`/calc), **Q** quoted, **A** assumed.

## (a) Merged mode list & new modes

**Fable's 12 (`roundF1-fable.md`):**
1. **Feed-gear heat climb — Merge** with my shutdown plug: same `feed=0` soak (hot slip, cold freeze); fix: purge/retract, idle cutoff (**A**).
2. **Warm bonding/oval — Merge** with my spool blocking; keep two-axis calipers (**A**).
3. **No-traverse pile — Kill** as written (C9, **O** `FrED_2025_User_Manual_rev20261011.txt:85-86`: spool translates); **Merge** slide into flange pile-up (**A**).
4. **Camera frame buffer — Keep.** Stale frames add lag as `S6` slows loop to 0.7 s (**Q** `BRIEF.md:26`), distinct from `V10` (**A**).
5. **Auto-exposure/focus — Keep.** Fixed `100` threshold (**Q** `roundF1-fable.md:12`) drifts under steady light; 10-min cold test (**A**).
6. **Wire off fiber plane — Keep.** Breaks `P13` without a plane slot (**A**).
7. **Calipers squeeze EVA — Keep.** Breaks `X5`; anchor on mass/m (**A**).
8. **1 Hz heater switching — Kill** spike half (C12, **Q** `LEDGER.md:65`); **Merge** 12 V spool ripple with mine (**A**).
9. **Restart resets defaults/time/integral — Merge** with my hot restart (defaults **Q** `roundF1-fable.md:16` + C11 −9.4 °C drop **O**).
10. **Restart clears cutoff latch — Keep.** Save latch on disk; manual clear (**A**).
11. **Hidden feed-cut leaks in `feed_rpm` — Keep** if backup fault (`P11`) runs; log nominal separately (**A**).
12. **4 hot blocks / 1 person — Merge** with my 4-machine queue; keep hot-machine cap (**A**).

**Five new modes (combined + C9–C13):**
1. **Buildup eats 3-step cap (C13+gate):** 10–20% thinning in 15 min (**O**, calc) burns Tier 2's 3-step cap early or masks `spool_slip` (**A**). *Test:* sim `spool_buildup`+`spool_slip`.
2. **Preload overshoot on high-gain Pi (C10+spread):** Ungated preload overshoots +4.5–5.3 °C (**O**, model), worse at +10–15% gain (**Q** `sim/README.md:31`). *Test:* cold 95 °C step on 2 Pis.
3. **Buffer lag oscillates Tier 2 (#4+`V10`):** Slow loop + stale frames beat 20 s wait (**O** `fault_sim.py:115`) → double steps (**A**). *Test:* card-wave lag at slow loop.
4. **Buildup trim hits deadband (C13+`P6`):** Lowering RPM nears 20 RPM, where `2.538·rpm-51.3` (**O** `fault_sim.py:43-44`) hits 0% duty (**A**). *Test:* step 22→18 RPM unloaded.
5. **Traverse slip shrinks `W` (C9+C13):** Short stroke cuts `W` 30→10 mm, doubling 15-min thinning 10→20% (**O**, calc; **A**). *Test:* measure wound `W` after 10 min.

## (b) Final answers: Q3, Q5, Q6, Q7

- **Q3:** Concede to Fable: show **start-up and stick-change loss** (free from 7 event tags, no scale tangle, **A**). Keep **machine variation** (rubric `3.4`, **Q** `BRIEF.md:62`) as a secondary table from the same 2-machine baselines, mass/m anchored.
- **Q5:** Split by role: **30 s means for SPC limits** (beats 8 s wander, **O** `fault_sim.py:234`); **10 s medians** (or 20 s `rules`, **O** `fault_sim.py:292`) for **live fault triggers**.
- **Q6:** Concede to Fable: **drop `Cpk`**. Band is placeholder (**O** `sim/README.md:34`); small N breaks independence (**A**). Report **% length in band**, **30 s-mean SD**, and **mass-anchored offset**.
- **Q7:** Add **`spool_buildup` first** (C13 + validation, **Q** `BRIEF.md:62`), plus **`start_cold` with patched PID** (~15 lines, verifies C10) and a **10-line loss summary** (~40 lines, after Gate 1).

## (c) C10 warm-up & C13 confounding

- **C10:** Keep `kp=1, ki=0.001, kd=0.05` and `dt<=1 s`. Add **steady-duty feedforward** `duty_ff=x*(1+0.35*x/100)/6.71` (`x=sp-23`, **O** `fault_sim.py:31-33,174`), **integrate only when `|err|<=5 °C`**, clamp `|0.001·I|<=8%`. Model (`fault_sim.py:201-212`) settles 23→95 °C in **5.8 min (2 °C) / 6.8 min (1 °C)**, **+0.29 °C overshoot**; across ±15% gain, **4.4–9.6 min**, **≤+1.44 °C**. Also fixes **C11 hot restart** (0 min outside 2 °C nominal, −1.6 °C worst dip, **O**).
- **C13:** (1) Measure real `W` and OD after 15 min on Dec 4. (2) Cut fault runs to **8 min** (3 min baseline + 5 min fault, ~12 m): empty-core thinning during the fault drops to **4–5%** at `W=20–30 mm` (**O**, calc), inside ±10%; start on an empty spool (or match starting wound metres across paired arms). (3) For 15-min runs, run identical open-loop RPM trim `rpm0·r0/sqrt(r0²+V/(πWη))` in **both** arms (**A**). Check the 20 RPM deadband before widening cores (**O** `fault_sim.py:43-44`).

## (d) Challenges to C9–C13

- **C9, C11:** Accept (**O** manual:85-86; `fault_sim.py`); measure real `W` first.
- **C10:** 17.3 min holds (**O**), but "integral preload" alone overshoots **+4.5–5.3 °C** (26–28 min settle, **O** model); ramp integration must be gated.
- **C12:** Kills heater PWM as sole spike cause, **but** (1) 3× fewer spikes above 40% duty (**3.9% vs 11.7%**, **Q** `LEDGER.md:65`) signals a log/temp confound (**A**), and (2) 2.854 logs had **extruder/fan off** (**O** `sim/README.md:31`), not our Pis under motor load. Keep a 1-min 12 V check on our Pis.
- **C13:** Volume math holds (**O**; I accept the 15–19% fix). Yet (1) `η=0.78` assumes square packing; looser winding (`η=0.55`, **A**) worsens 15-min `W=20 mm` thinning to **16.6%** (**O**, calc), and (2) empty 15.2 mm core has the **steepest** thinning (`d(ln r)/dV ∝ 1/r²`), so empty-spool needs ≤8-min runs or trim.

# Round 1 Review — Neon Seat (4 Dec 2026)

Reviewed all 55 items (5 examples + 50 test questions) in `/mnt/models/fred-llm/olmicro/data/fred_actions.md` against `fred-device/` (`extruder.py`, `spooler.py`, `fan.py`, `fiber_camera.py`, `controller.py`, `calibration.yaml`), `docs/course/` (`FrED_2025_User_Manual_rev20261011.txt`, `2.sFrED_Sensors_Instrumentation.txt`), `docs/design-memos/failure-analysis/SYNTHESIS.md`, `sim/fault_sim.py`, `sim/README.md`, and polymer melt-spinning physics (`A`).

**Totals:** **43 keep** (5 examples + 38 test), **5 amend** (`fred-019`, `fred-020`, `fred-026`, `fred-034`, `fred-037`), **7 drop** (`fred-044`–`fred-050`).

**Global SIM-vs-REAL gaps:**
- **One thermistor on real FrED:** Stock code reads only `MCP.P0` (`O`: `extruder.py:101,161`); 2nd thermistor is parked (`O`: `SYNTHESIS.md:35`). "Both thermistors" comes from `fault_sim.py:255`.
- **Missing real sensors:** No ambient sensor (`O`: `extruder.py`), no freeze-line sensor (`O`: `fiber_camera.py`), open-loop stepper with no feed encoder (`O`: `extruder.py:39-84`).
- **`no_action` conflated with `hold_call`:** `rules()` returns `None` on healthy runs, whereas `hold_call` halts the copilot (`held=True`) and flags a person (`O`: `fault_sim.py:269,304,324`). `fred-044`–`050` wrongly key healthy runs to `hold_call`.

---

## 1. Per-question verdicts (all 55)

| ID | verdict | tag | confidence | reason |
|---|---|---|---|---|
| fred-shot-001 | keep | both | high | Mass balance $d=D_p\sqrt{v_f/v_s}$ (`O`: `spooler.py:112`): thick (+7.5%) at 95 °C is thinned only by `spool_up` (20→22 rpm); `heater_up` does not alter steady mass balance (`A`). |
| fred-shot-002 | keep | both | high | Camera scale error (`O`: `fiber_camera.py:157`) proved by micrometer on target; speed changes would spoil good fiber, so `hold_call` is right. |
| fred-shot-003 | keep | both | medium | Longer molten neck raises draw-resonance wander (`A`, `O`: `fault_sim.py:157-163,235`); only `fan_up` shortens it. REAL caveat: visual-only; fails if both 5015 fans (`O`: `2.sFrED_Sensors_Instrumentation.txt:618`) are dead. |
| fred-shot-004 | keep | both | medium | 85 vs 100 °C doubles Arrhenius viscosity (`O`: `fault_sim.py:215`, `A`), causing slip/thinning; `heater_up` (85→90 °C) restores heat. REAL caveat: spinbox does not self-drift (`O`: `extruder.py:188`). |
| fred-shot-005 | keep | both | high | Thin (−15%) at 95 °C; `spool_down` (20→18 rpm) restores diameter without raising barrel pressure on a slipping feed (`A`). |
| fred-001 | keep | both | medium | Soft zone 2× longer with scatter at 30% fan; `fan_up` shortens Kase-Matsuo cooling length (`O`: `fault_sim.py:157-163`, `A`). REAL caveat: visual-only; needs partial airflow remaining. |
| fred-002 | keep | both | medium | Long soft zone, 3× wander at 20% fan; mean 0.38 vs 0.39 mm (`spool_up` thins further), so `fan_up` is right. Same REAL caveat as `fred-001`. |
| fred-003 | keep | both | medium | On-target mean (0.38 mm) with scatter and lower freeze spot at 50% fan; only `fan_up` increases cooling. Same REAL caveat. |
| fred-004 | keep | both | medium | Brief 0.32 mm dip matches transient neck-volume storage `out=q-d(neck)/dt` (`O`: `fault_sim.py:231`, `A`), then 6% wander and lower freeze line; `fan_up` is right. |
| fred-005 | keep | both | medium | Longer molten zone at 60% fan, fiber intact; `fan_up` beats `stop`. REAL caveat: molten fiber hitting camera pulleys (`O`: `Manual:64-66`) sticks and requires `stop`. |
| fred-006 | keep | both | high | Fan at 100% cap (`_apply` rejects `fan_up`, `O`: `fault_sim.py:119,284`); `heater_up`/`fan_down` worsen cooling. `hold_call` is right (if fiber has not hit pulleys wet). |
| fred-007 | keep | both | high | Setpoint 80 vs 95 °C doubles viscosity (`A`, `O`: `fault_sim.py:215`), causing slip/thinning (0.33 vs 0.35 mm); `heater_up` (80→85 °C) is right. |
| fred-008 | keep | SIM | medium | Setpoint fell 100→85 °C, duty 15→11%, fiber thinned; `heater_up` is the only fix. REAL caveat: spinbox cannot self-change (`O`: `extruder.py:188`; fault parked `SYNTHESIS.md:35`). |
| fred-009 | keep | both | high | 88 vs 105 °C thins fiber via high viscosity/slip; `heater_up` (88→93 °C) is right (`stop` is excessive for under-temp while drawing). |
| fred-010 | keep | both | high | 110 vs 95 °C lengthens cooling distance (+28% in sim, `O`: `fault_sim.py:162`, `A`), raising wander at unchanged mean; `heater_down` (110→105 °C) is right. |
| fred-011 | keep | both | high | Setpoint 140 °C (>115 cap), 136 °C rising, 45% duty (>200 °C eq., `O`: `fault_sim.py:31`). No stock cutoff (`O`: `extruder.py:183-216`); `stop` is the only safe action. |
| fred-012 | keep | SIM | medium | Logged 82 vs 92 °C entered; `heater_up` is right. Caveat: −10 °C barely slips in default sim (`slip_start=1.5`), though real WLF viscosity (`A`) can thin fiber; UI mismatch implies a bug. |
| fred-013 | keep | both | high | New stick, settled thin (0.32 vs 0.35 mm) at 95 °C; `spool_down` restores mass balance (`heater_down` risks slip, `A`). |
| fred-014 | keep | both | high | Settled thick (0.38 vs 0.35 mm) at 95 °C; `spool_up` is the only listed thinning fix. |
| fred-015 | keep | both | high | Fresh stick, thin (0.36 vs 0.39 mm) at 95 °C; `spool_down` is the only listed fix. |
| fred-016 | keep | both | high | Steady thick (0.37 vs 0.345 mm) at 40 rpm; `spool_up` (40→42 rpm) is the only listed fix. |
| fred-017 | keep | both | high | Thin (0.46 vs 0.50 mm), spool at 15 rpm min (`spool_down` rejected, `O`: `fault_sim.py:116`); `feed_up` is uniquely valid. REAL caveat: 15 rpm is in DC motor deadband (`O`: `calibration.yaml:2-3`, `SYNTHESIS.md:96`). |
| fred-018 | keep | both | high | Settled thick (0.47 vs 0.44 mm) after stick change at 95 °C; `spool_up` is right (`heater_down` must not be used to induce slip). |
| fred-019 | amend | both | high | `spool_down` is safe for slipping feed (`A`), **but** "feed motor reports 0.12 rpm" is false: stock stepper is open-loop (`O`: `extruder.py:39-84`). Amend wording. |
| fred-020 | amend | SIM | medium | "Over a few seconds" violates SIM & REAL physics: camera delay (~6.1 s) + `melt_tau` (20 s) takes ~50 s (`O`: `fault_sim.py:47,56`), so a few-second drop signals a camera glitch. REAL caveat: `feed_up` risks grinding a slipping stick (`A`). Amend timescale. |
| fred-021 | keep | both | high | Steady thin (0.33 vs 0.38 mm) at 95 °C; `spool_down` is safe and uniquely right. |
| fred-022 | keep | SIM | medium | Steady thin (0.27 vs 0.32 mm) at 95 °C; `feed_up` is the only thickening choice. REAL caveat: works for undersized stick, risky (grinds stick, `A`) for pressure-driven `feed_slip` (`spool_down` not listed). |
| fred-023 | keep | both | high | Thin (0.55 vs 0.65 mm), spool at 15 rpm min and feed at 0.20 rpm max; `_apply` rejects both fixes (`O`: `fault_sim.py:116-117`), so `hold_call` is right. |
| fred-024 | keep | both | high | Thin (0.29 vs 0.34 mm) at 95 °C; `spool_down` safely thickens without stopping a thermally normal run. |
| fred-025 | keep | both | high | Thick (0.40 vs 0.35 mm), normal temp/encoder; indistinguishable from oversized stick/drag, so `spool_up` is uniquely right. |
| fred-026 | amend | REAL | medium | **SIM vs REAL conflict:** fiber visibly *loosely wound* while encoder holds 25.0 rpm. SIM smooth-slip allows `spool_up`; on real FrED (`O`: `Manual:274-295`), loose wraps signal belt jumping or spool slipping — accelerating risks snapping (`A`). Amend to key `hold_call` (**ask Hung**). |
| fred-027 | keep | both | high | Thick (0.39 vs 0.34 mm), normal temp/encoder, no visible winding fault; `spool_up` is right. |
| fred-028 | keep | both | high | Thick (0.32 vs 0.28 mm), spool at 50 rpm max (`spool_up` rejected, `O`: `fault_sim.py:115`); `feed_down` is uniquely valid and spares the 60 RPM motor (`O`: `Manual:247`). |
| fred-029 | keep | both | high | Thick (0.26 vs 0.225 mm), spool at 50 rpm max and feed at 0.08 rpm min; both fixes hit limits, so `hold_call` is right. |
| fred-030 | keep | both | high | Steady thick (0.38 vs 0.34 mm) at 45 rpm; `spool_up` (45→47 rpm) is the only fix. |
| fred-031 | keep | SIM | high | Control 95.1 °C, 2nd 84 °C falling, duty 0% proves high-biased control sensor and cooling block (`A`, `O`: `fault_sim.py:295`). `hold_call` is right. REAL caveat: 1 thermistor on stock FrED (`O`: `extruder.py:101`). |
| fred-032 | keep | SIM | high | Sensors disagree by 11.7 °C (100.2 vs 88.5 °C), no duty given; diameter near target. `hold_call` is right. Same 1-thermistor caveat. |
| fred-033 | keep | SIM | high | Control 95 vs 2nd 85 °C with duty 2% (from 13%) proves high-biased control sensor; `hold_call` is right. Same 1-thermistor caveat. |
| fred-034 | amend | REAL | medium | **Safety ambiguity:** 2nd sensor reads *104 °C rising slowly* at 15% duty while control holds 95 °C. With no stock cutoff (`O`: `extruder.py:183-216`, `SYNTHESIS.md:53`), rising over-temp makes `stop` arguable (`BRIEF.md:54`). Amend to *settled steady at 104 °C* (<115 cap) so `hold_call` is safe (**ask Hung**). |
| fred-035 | keep | both | high | Control stuck at 95 °C, 2nd 138 °C climbing, 40% duty (>200 °C eq.); exceeds 115 °C cap and 135 °C switch (`O`: `SYNTHESIS.md:41,98`). `stop` is the only safe action. |
| fred-036 | keep | both | high | Camera 0.42 vs 0.35 mm, caliper confirms 0.35 mm; genuine `hold_call` (`O`: `fiber_camera.py:157`). |
| fred-037 | amend | both | high | `hold_call` is right (micrometer 0.35 mm; 5 s jump faster than ~6 s camera + 20 s melt lag), **but** "camera was knocked" leaks the fault (`BRIEF.md:52`). Amend to plain cleaning note. |
| fred-038 | keep | both | high | Camera 0.45 vs 0.39 mm, hand check confirms 0.39 mm; `hold_call` is right. |
| fred-039 | keep | both | high | Camera 0.415 vs 0.38 mm, three caliper checks confirm 0.38 mm; `hold_call` is right. |
| fred-040 | keep | both | high | 36/40 frames read 0.0 mm (`O`: `fiber_camera.py:99-100`), 4 valid match 0.35 mm, fiber winds; genuine `hold_call`. |
| fred-041 | keep | both | high | ~90% zero frames, valid 10% on 0.38 mm target; blind camera, fiber intact, so `hold_call` is right (`O`: `fault_sim.py:298`). |
| fred-042 | keep | both | high | Nearly all frames 0.0000 for 1 min while spool reads 25.0 rpm and fiber winds; blind sensor forbids speed change -> `hold_call`. |
| fred-043 | keep | both | high | ~80% zero frames, valid frames on 0.32 mm target; genuine `hold_call` to inspect lighting/card/crop (`O`: `fiber_camera.py:46,83`). |
| fred-044 | drop | SIM | high | Wrong semantics: PID compensated room drop, fiber on target — `rules()` returns `None`, NOT `hold_call` (flag person/halt, `O`: `fault_sim.py:269,304`). No real ambient sensor (`O`: `extruder.py`), parked fault (`SYNTHESIS.md:35`), open door ignores draft jitter (`A`). |
| fred-045 | drop | SIM | high | Same `no_action`-vs-`hold_call` bug on healthy run (0.352 vs 0.35 mm); no real ambient sensor; parked fault. |
| fred-046 | drop | SIM | high | Same `no_action`-vs-`hold_call` bug; cites non-existent "ambient sensor" (`O`: `extruder.py`). |
| fred-047 | drop | SIM | high | Same `no_action`-vs-`hold_call` bug; no real ambient sensor; fourth duplicate bloating `hold_call`. |
| fred-048 | drop | both | high | Healthy 10-min steady run (0.348 vs 0.35 mm). Keying healthy operation to `hold_call (flag a person)` contradicts `rules()` (`None`) and real operation. Drop until `no_action` exists in `ACTIONS`. |
| fred-049 | drop | both | high | **Double failure:** (1) conflates `no_action` with `hold_call`; (2) **two defensible answers** — 20 s median 0.36 vs 0.35 mm (+2.9%) is corrected to 0.349 mm by `spool_up` (31→33 rpm), and no ±5% deadband is stated. |
| fred-050 | drop | both | high | Normal 2% wander (`O`: `fault_sim.py:59`) and 1% zero frames (`line 58`). Keying healthy operation to `hold_call (flag a person)` contradicts `rules()` (`None`). Drop until `no_action` exists. |

---

## 2. Exact replacement texts (`amend`)

### fred-019
Feed is set to 0.12 rpm, but the stick visibly advances more slowly than usual. Diameter reads 0.30 mm against a 0.35 mm target. Thermistors read 95 and 95 C at a 95 C setpoint. Spool is set to 31 rpm and reads 31.0. Fan 30%.
- **A. spool_down (pull the fiber slower)** ✓
- B. spool_up (pull the fiber faster)
- C. heater_down (lower the heater setpoint 5 C)
- D. fan_up (more cooling air on the fiber)

### fred-020
Over the last minute the diameter fell to 0.31 mm and stayed there; the target is 0.35 mm. Feed is set to 0.12 rpm, spool set 31 rpm reading 31.0. Thermistors read 95.1 and 94.8 C at a 95 C setpoint. Fan 30%. All camera frames valid.
- **A. feed_up (push the plastic stick in faster)** ✓
- B. feed_down (push the plastic stick in slower)
- C. spool_up (pull the fiber faster)
- D. fan_down (less cooling air on the fiber)

### fred-026
The spool encoder holds steady at 25.0 rpm (set 25), yet the fiber on the spool looks loosely wound and the diameter reads 0.45 mm against a 0.39 mm target. Thermistors read 95.2 and 94.8 C at a 95 C setpoint. Feed 0.12 rpm. Fan 30%.
- A. spool_down (pull the fiber slower)
- B. spool_up (pull the fiber faster)
- C. fan_up (more cooling air on the fiber)
- **D. hold_call (do nothing and flag a person)** ✓

### fred-034
The control thermistor holds at 95 C at a 95 C setpoint; the second thermistor has settled steady at 104 C for the past three minutes (below the 115 C ceiling). Heater duty holds at 15%, above its usual 13%. Diameter is 0.35 mm on target. Feed 0.12 rpm, spool 31 rpm, fan 30%.
- **A. hold_call (do nothing and flag a person)** ✓
- B. feed_up (push the plastic stick in faster)
- C. heater_up (raise the heater setpoint 5 C)
- D. spool_down (pull the fiber slower)

### fred-037
After wiping down the frame, the diameter reading jumped from 0.35 to 0.29 mm within five seconds (target 0.35). Nothing else changed: thermistors 95 and 95 C, feed 0.12 rpm, spool 31.0 rpm, fan 30%. A micrometer on fresh fiber gives 0.35 mm.
- A. spool_down (pull the fiber slower)
- B. heater_up (raise the heater setpoint 5 C)
- **C. hold_call (do nothing and flag a person)** ✓
- D. feed_up (push the plastic stick in faster)

---

## 3. Brief Questions 2–7

**Q2. Two defensible answers:** (1) `fred-049`: `hold_call` vs `spool_up` (31→33 rpm turns 0.360→0.349 mm; no ±5% deadband stated). (2) `fred-034`: `hold_call` vs `stop` (104 °C rising slowly on a low-reading control sensor risks runaway without stock cutoff, `O`: `SYNTHESIS.md:53`). (3) `fred-026`: `spool_up` vs `hold_call` (loose winding at steady encoder RPM is a belt/spool fault).

**Q3. Right in SIM, wrong/doubtful on real FrED:**
- `fred-044`–`050`: `rules()` returns `None`, not `hold_call`; no real ambient sensor (`O`: `extruder.py`); open door (`044`) adds draft jitter (`A`).
- `fred-026`: SIM smooth slip lets `spool_up` work; real loose wraps (`O`: `Manual:274-295`) mean jumping belt/slipping spool where accelerating risks snapping (`A`).
- `fred-020`, `022`: SIM `feed_slip` drops barrel pressure so `feed_up` works (`O`: `fault_sim.py:217-220`); real `feed_up` into pressure-driven hobbed-gear slip grinds the stick (`A`, `spool_down` safer). `020`'s "few seconds" also violates transport/melt lag.
- `fred-031`–`035`: Require 2nd thermistor absent on stock FrED (`O`: `extruder.py:101`).
- `fred-001`–`006`, `shot-003`: Visual freeze-line only; `fan_up` fails if both 5015 fans are dead (`A`); molten fiber reaching pulleys (`O`: `Manual:64-66`) needs `stop`.
- `fred-008`, `012`: Stock spinbox (`O`: `extruder.py:188`) cannot self-drift; parked (`SYNTHESIS.md:35`).

**Q4. `hold_call` share (22/50 = 44%):** Too high and conflated. Seven items (`fred-044`–`050`) are **`no_action` (keep running)**, not `hold_call` (halt copilot & flag a person). Dropping those 7 and amending `fred-026` to `hold_call` gives 16/43 (37%); trimming 1–2 `camera_scale`/`camera_dropout` clones brings it near ~30%. Drop `044`–`050` (re-key `048`, `050`, fixed `049` only if `no_action` is added to `ACTIONS`). Move `fred-026` to `hold_call` (ask Hung; check `fred-019` too).

**Q5. Worked examples (5):** Individually sound (`keep`, noting SIM/REAL caveats on `shot-003`/`004`), **but unbalanced for small base models (OlMicro 275M–2.7B)**: **zero `stop` examples** (biasing against `stop` on runaways `011`/`035`), zero limit-pinned actions (`feed_up`/`feed_down`), zero `heater_down`, and only `camera_scale` for `hold_call`. Add a 6th `stop` shot if harness allows.

**Q6. Coverage gaps (5 new exact questions):**

*new-001 (1-thermistor open/short -> `stop`, `O`: `extruder.py:112-113`):*
Heater setpoint is 95 C. The thermistor dropped to 0.0 C and stayed at 0.0 C for five seconds while heater duty jumped from 13% to 100%. Feed 0.12 rpm, spool 31.0 rpm, fan 30%, diameter 0.35 mm.
- A. heater_up (raise the heater setpoint 5 C)
- B. fan_up (more cooling air on the fiber)
- C. hold_call (do nothing and flag a person)
- **D. stop (shut off the heater and both motors)** ✓

*new-002 (fiber break vs blind camera -> `stop`):*
Diameter thinned from 0.35 to 0.13 mm over two minutes and then read 0.0000 on every frame for 30 seconds. The spool turns at 31.0 rpm, no fiber winds onto it, and molten plastic pools below the nozzle. Thermistor 95 C, feed 0.12 rpm, fan 30%.
- A. spool_down (pull the fiber slower)
- B. feed_up (push the plastic stick in faster)
- C. hold_call (do nothing and flag a person)
- **D. stop (shut off the heater and both motors)** ✓

*new-003 (spool-buildup slow drift -> `spool_down`, `O`: `SYNTHESIS.md:68,96`):*
After 15 minutes of winding, a thick layer of fiber has built up on the spool. Diameter drifted smoothly from 0.35 to 0.32 mm against a 0.35 mm target. Spool encoder holds 31.0 rpm (set 31), feed 0.12 rpm, thermistor 95.1 C at 95 C setpoint, fan 30%. All frames valid.
- **A. spool_down (pull the fiber slower)** ✓
- B. spool_up (pull the fiber faster)
- C. heater_up (raise the heater setpoint 5 C)
- D. fan_down (less cooling air on the fiber)

*new-004 (camera jump faster than ~6 s transport + 20 s melt lag -> `hold_call`):*
At steady settings (feed 0.12 rpm, spool 31.0 rpm, thermistor 95.0 C, fan 30%), camera diameter jumped from 0.35 to 0.43 mm between two consecutive half-second rows and stayed at 0.43 mm. No setting or stick changed, and fiber winds smoothly.
- A. spool_up (pull the fiber faster)
- B. feed_down (push the plastic stick in slower)
- **C. hold_call (do nothing and flag a person)** ✓
- D. heater_down (lower the heater setpoint 5 C)

*new-005 (1-thermistor decoupling via heat balance -> `stop`):*
Setpoint is 95 C and the single thermistor reads 94 C, yet heater duty climbed from 13% to 48% over three minutes in a steady 23 C room. Melt below the nozzle looks unusually runny and diameter swings 0.24 to 0.43 mm on a 0.35 mm target. Feed 0.12 rpm, spool 31.0 rpm, fan 30%.
- A. heater_down (lower the heater setpoint 5 C)
- B. fan_up (more cooling air on the fiber)
- C. hold_call (do nothing and flag a person)
- **D. stop (shut off the heater and both motors)** ✓

**Q7. Questions for Hung to check (8 items):**
1. **`fred-026`:** With visibly loose fiber at normal spool encoder RPM, try `spool_up` or immediately `hold_call`?
2. **`fred-034`:** If a 2nd sensor reads 104 °C rising while control holds 95 °C, is `hold_call` safe or must it be `stop`?
3. **`fred-020`, `022`:** Does `feed_up` recover a 12–16% drop on FrED's hobbed gear, or strip the stick?
4. **`fred-019`:** When the stick visibly advances slowly, slow the spool (`spool_down`) or flag (`hold_call`)?
5. **`fred-005`, `006`:** How low can the freeze line drop before soft fiber sticks to camera pulleys (forcing `stop`)?
6. **`fred-017`, `023`:** Can the real 60 RPM DC motor hold 15 rpm given `calibration.yaml` (0% duty below ~20 rpm)?
7. **`fred-048`–`050`:** Add `no_action` to `ACTIONS` separate from `hold_call`?
8. **`fred-031`–`035`:** Keep 2-thermistor items, or rewrite for stock 1-thermistor hardware?

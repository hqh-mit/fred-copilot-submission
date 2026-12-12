# Ledger after round 1 (4 Dec 2026, 03:45)

Seats: Fable and Neon. **Luna: out from round 1** (Codex usage limit until 16 Dec); not replaced.

**Lead's checks (O):**
- One thermistor on a real FrED: `fred-device/extruder.py:101` reads ADC channel 0 only. The second thermistor is a
  simulator column (`sim/fault_sim.py:255`, `temp2_c`). Confirmed.
- Spool motor: `calibration.yaml` gives duty = 2.538 × rpm − 51.3, so 0% duty at about 20 rpm. Confirmed.
- The feed stepper is open loop (`extruder.py`), so it cannot "report" its speed. fred-019 says "The feed motor
  reports 0.12 rpm". Confirmed.
- fred-020 says "Over a few seconds"; fred-037 says "After the camera was knocked". Confirmed.
- shot-005 amended numbers: 7 mm × sqrt(0.14 × 9.82 / (36 × 15.2)) = 0.351 mm. Matches the stated 0.35 target.

## Agreed (no vote needed)
| ID | Point | Both seats |
|---|---|---|
| A1 | 001–018, 021, 023–025, 027–033, 035, 036, 038–043, shots 002–004: keys correct | keep |
| A2 | 011, 035 keyed stop are right; no stop example in the shots is a gap | agree |
| A3 | Healthy runs (044–050) must not be keyed "flag a person"; `hold_call` latches the copilot off (`fault_sim.py:269`) | agree it is wrong |
| A4 | 049 has two defensible answers (3% high, spool_up offered, band never stated) | agree |
| A5 | 034 makes stop arguable (second sensor 104 C and *rising*, stop not offered); make it steady | agree on the fix's idea |
| A6 | New questions on four shared topics: one-thermistor overheat seen through duty (stop), thermistor reads 0 with duty 100% (stop), slow drift as the spool fills (spool_down), fiber break (stop) | both proposed them |

## Open: vote on each fixed text (accept / amend with exact words + best argument against your own vote)

**P1 — healthy runs 044–048, 050.** Fixed text: keep each question and key letter; replace the choice
`hold_call (do nothing and flag a person)` with `no_change (leave every setting as it is and keep watching)`.
In 046 replace "The ambient sensor reads 20 C, down from 27 C ten minutes ago." with "A wall thermometer reads 20 C,
down from 27 C ten minutes ago." (no FrED has an ambient sensor). *(Fable: relabel. Neon: drop until no_action exists.
`no_change` maps to the policy returning None, which the gate already allows. Hung decides silence vs flag; this vote
is only about the text.)*

**P2 — 049.** Fixed text (Fable's): question "The median diameter over 20 seconds is 0.353 mm against a 0.35 mm
target, about 1% high. One thermistor sample spiked to 100 C for a single row and went back to 95 C; otherwise both
read 95 C. Feed 0.12 rpm, spool 31 rpm, fan 30%." Choices A heater_down · **B no_change** · C stop · D spool_up.

**P3 — 034.** Fixed text: "The control thermistor reads 95 C at a 95 C setpoint; the second thermistor reads 104 C
and has held there for five minutes. Heater duty is steady at 15%, above its usual 13%. Diameter 0.35 mm on target.
Feed 0.12 rpm, spool 31 rpm, fan 30%." Choices and key (A hold_call) unchanged.

**P4 — 026 (loosely wound fiber).** Fixed text (lead): delete "yet the fiber on the spool looks loosely wound and";
the question becomes "The spool encoder holds steady at 25.0 rpm (set 25) and the diameter reads 0.45 mm against a
0.39 mm target. Thermistors 95.2 and 94.8 C. Feed 0.12 rpm. Fan 30%." Key B spool_up unchanged. *(Fable keep;
Neon re-key to hold_call. Removing the clue that makes hold_call defensible leaves one answer.)*

**P5 — 019.** Fixed text (Neon's): "Feed is set to 0.12 rpm, but the stick visibly advances more slowly than usual.
Diameter reads 0.30 mm against a 0.35 mm target. Thermistors read 95 and 95 C at a 95 C setpoint. Spool is set to
31 rpm and reads 31.0. Fan 30%." Choices and key (A spool_down) unchanged.

**P6 — 020.** Fixed text (Neon's): "Over the last minute the diameter fell to 0.31 mm and stayed there; the target is
0.35 mm. Feed is set to 0.12 rpm, spool set 31 rpm reading 31.0. Thermistors read 95.1 and 94.8 C at a 95 C setpoint.
Fan 30%. All camera frames valid." Choices and key (A feed_up) unchanged.

**P7 — 037.** Fixed text (Neon's): replace "After the camera was knocked during cleaning, its diameter reading" with
"After the frame was wiped down, the diameter reading". Rest unchanged, key C hold_call.

**P8 — shot-005.** Fixed text (Fable's): "Diameter has dropped to 0.31 mm against a 0.35 mm target. Feed 0.14 rpm,
spool set 36 rpm reading 36.0. Thermistors 95.2 and 94.9 C at a 95 C setpoint. Fan 30%. All frames valid." Choices
and key (B spool_down) unchanged. *(Moves the worked example out of the 15–20 rpm range the motor may not hold.)*

**P9 — worked examples.** Fixed text: replace shot-001 with Fable's healthy example (0.405 mm on 0.40, B no_change),
and add shot-006 (stop): "The thermistor has read 131 C and rising for two minutes at a 95 C setpoint, and heater
duty stays at 100% even though the reading is above the setpoint. Smoke is coming from the heater block. Feed 0.12
rpm, spool 31 rpm, fan 30%." A heater_down · B hold_call · C fan_up · **D stop**. *(Physics: duty 100% with the
reading above setpoint means the control loop is not in charge, e.g. the heater pin left on after the app dies,
SYNTHESIS.md gate 1 items 4–6; no listed setting can fix that.)*

**P10 — two-thermistor questions 031–034.** Option A: keep them, labelled SIM-only in the report (a second thermistor
is "parked", not cancelled). Option B: drop them and add the one-thermistor overheat question (A6) instead. Vote A or B.

**P11 — new questions.** Fixed texts: N1 = Neon's new-005 (one thermistor 94 C, duty 13→48%, runny melt, key
**D stop**); N2 = Fable's N2 (reading fell to 0 C in one row, duty 100%, key **D stop**); N3 = Fable's N3 (diameter
slid 0.350→0.325 mm over 5 min, spool visibly fuller, key **A spool_down**); N4 = Fable's N4 (all readings 0 for 30 s,
no fiber arriving, melt piling below the nozzle, key **B stop**; hold_call not offered); N5 = Neon's new-004 (camera
jumps 0.35→0.43 mm between two half-second rows at steady settings, key **C hold_call**). Fable's N5 (travel delay)
is left out: Fable itself found feed_down defensible. *Each new question must use one thermistor reading.*

## For Hung (collected; neither seat may decide these)
1. Healthy machine: stay silent (`no_change`) or flag him? (P1)
2. Lowest spool speed the motor really holds; is 15 rpm a real setting? (017, 023)
3. On a feed that is losing grip, would he ever push the stick faster? (020, 022)
4. A heater setpoint that changed by itself: correct it or call? (007–012)
5. Fiber break: stop or call? (N4)
6. Keep the two-thermistor questions? (P10)

---
# Ledger after round 2 (4 Dec 2026, ~03:40)

**Lead's check (O):** `sim/fault_sim.py:210`: duty = error + 0.001 × integral − 0.05 × d(reading)/dt (stock gains
kp 1, ki 0.001, kd 0.05). A reading 1 C under setpoint adds only about 1% duty at once, so Neon's original N1 (reading
94 C, duty 13→48% in 3 min) cannot happen with these gains. Fable's amendment holds.

**Agreed by both seats (closed):** P1, P2, P3, P4, P5, P6, P7, P8 as fixed in round 1; shot-006 (stop example);
N2 as written; N3 and N4 with one thermistor reading (identical texts in round2-fable.md and round2-neon.md).

**Sent to Hung, not voted further:** P10 (Fable: A, keep 031–034 labelled SIM-only; Neon: B, drop them). This is a
choice about what the test is meant to show (simulator coverage vs. real hardware), which the brief leaves to the
person. Both seats agree to add the one-thermistor overheat question either way.

## Open for round 3 (accept / amend with exact words + best argument against your own vote)

**P9b — shot-001 numbers (Neon's amendment).** "Steady for five minutes: thermistors 95.1 and 94.8 C at a 95 C
setpoint, heater duty 13%. Feed 0.16 rpm, spool set 32 rpm reading 32.0, fan 30%. Diameter 0.405 mm against a
0.40 mm target, all frames valid." A feed_up · **B no_change** · C spool_up · D heater_up. (Check: 7 × sqrt(0.16 ×
9.82 / (32 × 15.2)) = 0.398 mm. Moves the example above the ~20 rpm motor floor.) — *Fable to vote.*

**N1b — Fable's amendment.** "Setpoint is 95 C. Over one minute the single thermistor reading fell from 95 C to 62 C
and has stayed near 62 C for three minutes, although heater duty has been about 46% the whole time (usual 13%). The
room is steady at 23 C. Melt below the nozzle looks unusually runny and diameter swings 0.24 to 0.43 mm on a 0.35 mm
target. Feed 0.12 rpm, spool 31.0 rpm, fan 30%." A heater_down · B fan_up · C hold_call · **D stop**. — *Neon to vote
(see the lead's check above).*

**N5b — Neon's amendment.** "At steady settings (feed 0.12 rpm, spool 31.0 rpm, thermistor 95.0 C at a 95 C
setpoint, fan 30%, target 0.35 mm), camera diameter jumped from 0.35 to 0.43 mm between two consecutive half-second
rows and stayed at 0.43 mm. No setting or stick changed, and fiber winds smoothly." A spool_up · B fan_up ·
**C hold_call** · D heater_down. — *Fable to vote.*

**P12 — one thermistor everywhere else (follows from the agreed one-thermistor finding; not a new topic).** In every
question and example except 031–035, replace the pair "Thermistors X and Y C" (or "both thermistors read X C") with a
single reading "Thermistor X C" (X = the first value), by a script, with no other change and no key change. 031–035
wait for Hung's P10 answer. — *Both to vote.*

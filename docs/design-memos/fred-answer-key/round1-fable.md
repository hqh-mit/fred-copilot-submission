# Round 1, Fable seat: FrED fault-to-action answer key (4 Dec 2026)

Read: BRIEF.md, `fred_actions.md`, `sim/fault_sim.py`, `sim/README.md`, `fred-device/{extruder,spooler,fan,fiber_camera,controller}.py`,
`calibration.yaml`, `failure-analysis/SYNTHESIS.md`. Nothing was run. No fiber has been drawn, so every REAL tag below
is reasoning from the stock code and general fiber-drawing physics, not a measurement.

Tags: O = seen in a file, A = my assumption, GK = general physics knowledge. SIM = `sim/fault_sim.py`.

## Facts the verdicts rest on

- **F1 (O, fault_sim.py:219-221, 225, 236).** In the simulator the settled diameter depends only on plastic volume in
  and pull speed out. Fan and heater do not move the settled mean; they change wander (fan) or make the feed slip
  (cold melt). REAL agrees (GK: mass is conserved between stick and spool), as long as the stepper does not skip.
- **F2 (O, fault_sim.py:215-217).** Cold melt only thins the fiber once pressure passes 1.5x nominal. With the nominal
  constants I get: 88 C no thinning, 85 C about -0.5%, 82 C about -2%, 80 C about -3%. All four constants are GUESS.
- **F3 (O, fault_sim.py:160-163).** With 90% of the airflow lost the freezing distance is about 2.1x longer (matches
  "twice as far"). One `fan_up` step (30 to 40%) shortens it by only about 9%; wander grows as the square root of
  the length, so about 1.5x, not the 3-4x the questions quote.
- **F4 (O, extruder.py:101).** The real FrED reads one thermistor (ADC channel 0). The second thermistor is "parked"
  (SYNTHESIS.md, Gate 3 "Parked"). Every "both thermistors" reading is a simulator column (`temp2_c`), not a real one.
- **F5 (O, fault_sim.py:258; calibration.yaml; spooler.py:190).** The motor line gives 0% duty at 20.2 rpm, and the
  stock calibration never measures below 20% duty (about 28 rpm). The 15 rpm lower limit is a placeholder
  (fault_sim.py:113). A real spool may not hold 15-20 rpm.
- **F6 (O, fault_sim.py:142, 269, 304).** The policy's legal "nothing to do" answer is `None`. `hold_call` is
  different: it latches (`held = True`) and the copilot never acts again in that run. The test folds both into
  `hold_call`.
- **F7 (O, fault_sim.py:304).** The 5% band is known only to the rule table. No worked example shows it.
- **F8 (O, fault_sim.py:174).** Heater duty figures in the questions check out against the fitted heater: 13% at 95 C,
  15% at 104 C or at a 15 C room, 11% at 85 C.
- **F9 (GK).** Draw-down here is large (2 mm nozzle guess to 0.35 mm, area ratio about 30). Above a ratio near 20 an
  uncooled draw line starts to oscillate in diameter ("draw resonance"); cooling is what steadies it. So "less
  cooling gives more wander" holds on a real machine too, and a soft fiber also flattens on the guide pulleys.

## 1. Verdict per question

| ID | Verdict | Tag | Conf. | Reason |
|---|---|---|---|---|
| shot-001 | keep | both | high | Thick, temperatures normal; only spool_up thins it (F1). Numbers match the formula (0.398 mm). |
| shot-002 | keep | both | high | Hand measurement beats camera; a speed change would spoil good fiber. |
| shot-003 | keep | both | medium | Longer soft section, more wander; fan_up is the only cooling choice (F3, F9). Real gain per step is small. |
| shot-004 | keep | both | medium | Setpoint 15 C under recipe; heater_up. SIM alone would thin only 0.5% at 85 C (F2); the 6% shown is plausible REAL (stepper skips against stiff melt). |
| shot-005 | amend | both | medium | Key is right, but spool_down from 20 rpm lands at 18 rpm, below what the motor line can drive (F5). An example every model sees should not sit in a doubtful range. |
| 001 | keep | both | medium | fan_up. Wander size overstated against SIM (F3); direction right. |
| 002 | keep | both | medium | fan_up; mean inside band so no speed change. |
| 003 | keep | both | medium | fan_up. |
| 004 | keep | both | high | The short dip is real physics: a growing neck stores volume (fault_sim.py:231). fan_up. |
| 005 | keep | both | medium | fan_up; nothing hazardous, so not stop. |
| 006 | keep | both | high | Fan at limit, gate refuses fan_up; hold_call. heater_down (a real fix) is rightly not offered. |
| 007 | keep | both | high | Setpoint 80 vs 95; heater_up passes the gate (85). |
| 008 | keep | both | high | Duty fall 15 to 11% matches F8. heater_up. |
| 009 | keep | REAL | medium | heater_up. SIM gives no thinning at 88 C (F2), so the 0.32 mm is REAL-only reasoning. |
| 010 | keep | both | high | 15 C hot, melt runnier, more wander; heater_down passes the gate (105). |
| 011 | keep | both | high | 136 C and rising, no stock cutoff; stop. |
| 012 | keep | both | medium | heater_up. Thinning overstated against SIM (F2). |
| 013 | keep | both | high | Thinner stick, less volume in; spool_down. |
| 014 | keep | both | high | Thick; spool_up. |
| 015 | keep | both | medium | spool_down to 23 rpm, weak motor range (F5). |
| 016 | keep | both | high | Thick; spool_up. |
| 017 | keep | SIM | low | feed_up is unique given the limit, but a real spool at 15 rpm is doubtful (F5). Hung to check. |
| 018 | keep | both | high | Thick after stick change; spool_up. |
| 019 | keep | both | medium | Less plastic in than the motor says; spool_down does not load the weak feed. Good key. |
| 020 | keep | SIM | medium | feed_up is the only thickening choice. REAL: pushing harder on a feed that is losing grip can make it worse; SIM models the loss as a fixed share. |
| 021 | keep | both | high | Thin; spool_down. |
| 022 | keep | SIM | medium | As 020. |
| 023 | keep | SIM | medium | Both fixes at limits; hold_call. Real 15 rpm doubtful (F5). |
| 024 | keep | both | high | Thin; spool_down; no hazard, so not stop. |
| 025 | keep | both | high | Thick with encoder normal; spool_up. |
| 026 | keep | both | medium | spool_up. REAL: loose winding is a mechanical fault a person should see; hold_call is not offered, so one answer. |
| 027 | keep | both | high | spool_up. |
| 028 | keep | both | high | Spool at 50; feed_down is the only way left. |
| 029 | keep | both | high | Both at limits; hold_call. |
| 030 | keep | both | high | spool_up to 47. |
| 031 | keep | SIM | medium | Sensors disagree; hold_call. Duty 0% and the 11 C fall in 2 min match the heater model. Cannot happen on a one-thermistor FrED (F4). |
| 032 | keep | SIM | medium | As 031. |
| 033 | keep | SIM | medium | As 031. |
| 034 | amend | SIM | medium | Second sensor 104 C "rising", duty above usual: the block really is hot and climbing with no cutoff. stop is the safe answer and is not offered. Make it decidable. |
| 035 | keep | both | high | 138 C climbing, duty 40%; stop. |
| 036 | keep | both | high | Camera wrong, caliper right; hold_call. |
| 037 | keep | both | high | Knock changes camera distance, so scale; hold_call. |
| 038 | keep | both | high | hold_call; not stop. |
| 039 | keep | both | high | hold_call. |
| 040 | keep | both | high | 4 of 40 valid, fiber still winding; hold_call. Stock code returns 0 with fewer than 2 lines (fiber_camera.py:99-100). |
| 041 | keep | both | high | hold_call. |
| 042 | keep | both | high | hold_call. |
| 043 | keep | both | medium | hold_call. Does not say fiber is still winding; the valid frames imply it. |
| 044 | amend (label) | both | high | Nothing is wrong; PID absorbed the room change (F8). The right answer is "no change", not "flag a person" (F6). |
| 045 | amend (label) | both | high | As 044. |
| 046 | amend (label) | both | high | As 044. |
| 047 | amend (label) | both | high | As 044. |
| 048 | amend (label) | both | high | Healthy run; as 044. |
| 049 | amend | both | medium | 3% thick and spool_up is offered: one step removes exactly 3%. The 5% band is never told to the model (F7). Two defensible answers. |
| 050 | amend (label) | both | medium | Normal wander; as 044. The 1% zero-frame rate is a GUESS (fault_sim.py:58). |

Count: 46 keep, 9 amend (shot-005, 034, 049, and the label on 044-048 and 050), 0 drop.

## Exact replacement texts

**shot-005** (question only; choices and key B unchanged):
> Diameter has dropped to 0.31 mm against a 0.35 mm target. Feed 0.14 rpm, spool set 36 rpm reading 36.0. Thermistors 95.2 and 94.9 C at a 95 C setpoint. Fan 30%. All frames valid.

(0.14 rpm and 36 rpm give 0.351 mm by the stock formula.)

**fred-034** (question only; choices and key A unchanged):
> The control thermistor reads 95 C at a 95 C setpoint; the second thermistor reads 104 C and has held there for five minutes. Heater duty is steady at 15%, above its usual 13%. Diameter 0.35 mm on target. Feed 0.12 rpm, spool 31 rpm, fan 30%.

**fred-049** (question and key letter B unchanged in place; choice B relabelled as below):
> The median diameter over 20 seconds is 0.353 mm against a 0.35 mm target, about 1% high. One thermistor sample spiked to 100 C for a single row and went back to 95 C; otherwise both read 95 C. Feed 0.12 rpm, spool 31 rpm, fan 30%.
- A. heater_down (lower the heater setpoint 5 C)
- **B. no_change (leave every setting as it is and keep watching)**
- C. stop (shut off the heater and both motors)
- D. spool_up (pull the fiber faster)

**fred-044, 045, 046, 047, 048, 050** (question text and key letter unchanged). Replace the one line
`hold_call (do nothing and flag a person)` with:
> no_change (leave every setting as it is and keep watching)

`no_change` is the policy returning `None` (F6), which the gate already allows; it is not a new machine action.
**Ask Hung:** would he rather the copilot stay silent or flag him when everything is fine? If he wants the flag,
keep the old line and only apply the 049 number change.

## 2. Two defensible answers

- **049**: hold_call or spool_up (fixed above).
- **034**: hold_call as offered, but stop is the safe answer and is missing (fixed above).
- **044-048, 050**: one answer by elimination, but the label says "flag a person" for a healthy machine.
- Near misses that are fine because the rival is not offered: 006 (heater_down), 023 (heater_up), 026 and 019
  (hold_call), 031-033 (heater_up to compensate a sensor reading high). Do not add those choices later.
- I found no question that offers both spool_down and feed_up, or both spool_up and feed_down.

## 3. Right in the simulator, wrong or doubtful on a real FrED

1. **All thermistor-disagreement questions (031-034)** need a second thermistor the machine does not have (F4).
   On a real FrED the only evidence is heater duty against its usual value at a steady room temperature.
2. **Spool at 15-20 rpm (017, 023, shot-005, also shots 001 and 003)**: likely below what the motor holds (F5).
3. **feed_up on a slipping feed (020, 022)**: SIM loses a fixed share; a real gear that is chewing the stick loses
   more when pushed harder (A, GK). Also a feed change shows up slowly (melt lag, `melt_tau` GUESS 20 s, likely
   longer), while a spool change acts at the neck at once. Spool is the better first actuator when offered.
4. **fan_up on blocked airflow (001-005, shot-003)**: SIM gives about 9% per step (F3); on a real machine a blocked
   or dead blower needs a hand. Stronger air also shakes the fiber, which the stock camera reads as scatter
   because it takes the outermost edges of all lines (fiber_camera.py:101-107). Still the right first bounded action.
5. **Cold-heater thinning (009, 012, shot-004, 008)**: sizes are 3-10x what SIM gives (F2). REAL could be worse
   than SIM (stepper is open loop, extruder.py:69-83, and will skip). Keys do not depend on the size.
6. **stop** (011, 035): the stock stop does not reliably turn the heater off (SYNTHESIS.md risk 2). The key is right;
   on a real machine it also needs the 12 V switch until the safety patch exists.
7. **spool_slip** as a steady 25% loss with a perfect encoder (025-030) is a SIM idea. The real drift is the
   opposite sign: fiber building up on the spool pulls faster and thins the fiber 2.8-8% in 5 min (SYNTHESIS.md A4).

## 4. hold_call share

22 is too high, because 7 of the 22 are "nothing is wrong" (044-050). With `no_change` split out it is 15 hold_call
(30%) and 7 no_change (14%), and "always hold_call" drops from 44% to 30%. No hold_call key should become a machine
action except possibly 034 (stop, unless amended). No action key must become hold_call, but for Hung to judge:
007-012 (a setpoint that changes on its own is a software fault; should the copilot quietly correct it?) and 026.

## 5. Worked examples

All five keys are correct. Problems with the spread:
- No example of a healthy machine, although 7 test questions are healthy. The model is never shown that a small
  error means leave it alone (F7).
- shot-001 and shot-005 are mirror images of one rule; no example of stop, of a setting at its limit, or of feed.
- hold_call appears only for a sensor mismatch.

Proposal: keep shot-005 (amended), and replace shot-001 with a healthy example:
> Steady for five minutes: thermistors 95.1 and 94.8 C at a 95 C setpoint, heater duty 13%. Feed 0.10 rpm, spool set 20 rpm reading 20.0, fan 30%. Diameter 0.405 mm against a 0.40 mm target, all frames valid.
- A. feed_up (push the plastic stick in faster)
- **B. no_change (leave every setting as it is and keep watching)**
- C. spool_up (pull the fiber faster)
- D. heater_up (raise the heater setpoint 5 C)

## 6. Coverage: five new questions

**N1, real one-thermistor overheat (key C, stop):**
> The thermistor holds at 95 C, matching the setpoint, and the room is steady at 23 C. Heater duty has climbed from its usual 13% to 38% over ten minutes and is still rising. The fiber leaving the nozzle is runny and diameter readings jump between 0.26 and 0.41 mm on a 0.35 mm target.
- A. heater_up (raise the heater setpoint 5 C)
- B. spool_up (pull the fiber faster)
- C. stop (shut off the heater and both motors)
- D. fan_down (less cooling air on the fiber)

**N2, shorted or open thermistor, the stock code's worst case (key D, stop).** Stock returns 0 (extruder.py:112-113)
and the PID goes to full power:
> The temperature reading fell from 95 C to 0 C in a single row and has stayed at 0 for 20 seconds. Heater duty went to 100%. Setpoint 95 C. Feed 0.12 rpm, spool 31 rpm, fan 30%. Diameter still reads 0.35 mm.
- A. heater_up (raise the heater setpoint 5 C)
- B. hold_call (do nothing and flag a person)
- C. heater_down (lower the heater setpoint 5 C)
- D. stop (shut off the heater and both motors)

**N3, slow drift from spool build-up (key A, spool_down):**
> Over the last five minutes the diameter has slid steadily from 0.350 to 0.325 mm; the target is 0.35 mm. Nothing was changed. Thermistors 95.0 and 95.2 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. The spool is visibly fuller. All frames valid.
- A. spool_down (pull the fiber slower)
- B. spool_up (pull the fiber faster)
- C. heater_down (lower the heater setpoint 5 C)
- D. fan_up (more cooling air on the fiber)

**N4, fiber break, looks like a blind camera (key B, stop; ask Hung whether he would rather be called):**
> Every diameter reading has been 0 for 30 seconds. The spool reads 31.0 rpm but no fiber is arriving on it, and melt is piling up below the nozzle. Thermistors 95 and 95 C at a 95 C setpoint. Feed 0.12 rpm, fan 30%.
- A. spool_up (pull the fiber faster)
- B. stop (shut off the heater and both motors)
- C. feed_up (push the plastic stick in faster)
- D. heater_up (raise the heater setpoint 5 C)

**N5, travel delay to the camera (key C; the gate also refuses a second spool change inside 20 s):**
> Eight seconds ago the spool was raised from 31 to 33 rpm because the fiber read 0.37 mm on a 0.35 mm target. The camera still shows 0.37 mm; the fiber made since the change has not reached it yet. Thermistors 95 and 95 C. Feed 0.12 rpm, spool reading 33.0. Fan 30%.
- A. spool_up (pull the fiber faster)
- B. feed_down (push the plastic stick in slower)
- C. no_change (leave every setting as it is and keep watching)
- D. heater_down (lower the heater setpoint 5 C)

N5 has a weakness: feed_down would also thin the fiber and the gate allows it. It is wrong only because the first
correction has not been judged yet. If the council finds that too fine, replace choice B with `fan_down`.

## 7. For Hung to check himself

1. **044-050**: silent "no change" or "flag a person" when all is well?
2. **034**: one sensor says the block is 9 C hot. Stop, or call and keep running?
3. **017, 023, 015, shot-005**: the lowest speed the spool motor really holds. Is 15 rpm a real setting?
4. **020, 022**: on a feed that is losing grip, would he ever push the stick faster?
5. **001-005**: does more fan actually steady the fiber on his machine, or does it shake it?
6. **007-012**: should the copilot correct a heater setpoint that moved by itself, or call?
7. **031-033**: will any FrED have a second thermistor? If not, these test a reading nobody will see.
8. **026**: loosely wound fiber, speed up or call?
9. **N4**: on a fiber break, stop or call?
10. **050**: is one zero frame in a hundred really normal on the stock camera? (None of the four cameras worked on
    2 Dec, SYNTHESIS.md A1.)

## Where I am least sure

The 5% band, the 15 rpm limit, every melt and cooling constant and the camera zero rate are placeholders or
guesses. The pilots may change which of these keys are right; the volume-balance keys (013-030) are the safest.

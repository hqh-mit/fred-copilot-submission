# Round 2, Fable seat: votes on LEDGER.md P1–P11 (4 Dec 2026)

Read: LEDGER.md, round1-neon.md, `fred_actions.md`, and `sim/fault_sim.py` again for the heater loop. Nothing was run.
Tags as before: O = seen in a file, A = assumption, SIM / REAL = which physics the reason rests on.

**P1 (044–048, 050): accept.**
Reason (O, SIM): the policy's "nothing to do" is `None` (fault_sim.py:304); `hold_call` latches the copilot off
(:269). Duty changes in these questions match the fitted heater, so the machine is healthy. The wall-thermometer
wording in 046 is right: no FrED has an ambient sensor (REAL).
Against my vote: `no_change` is not in `ACTIONS`, so the test now scores a label the gate has never seen by name; and
if Hung wants a flag on a healthy machine, the old text was right.

**P2 (049): accept.**
Reason (SIM, O): 1% is inside camera noise (0.006 mm is 1.7% of 0.35, fault_sim.py:57, GUESS), so spool_up has no
case; a single-row thermistor spike is the fitted normal (:36-37).
Against: the question no longer tests the edge of the band at all; it becomes a second copy of 048.

**P3 (034): accept.**
Reason (O, SIM): a steady 104 C needs 15.5% duty in the fitted heater (fault_sim.py:174), so the text is
self-consistent and below the 115 C limit; "held for five minutes" removes the runaway reading.
Against: the block is still 9 C hotter than commanded on a machine with no cutoff; a careful operator could still
say stop. That stays with Hung.

**P4 (026): accept.**
Reason (REAL, A): loose winding is a mechanical clue that makes "call a person" as good as spool_up. Without it the
readings say only "thick, all else normal", and volume balance gives spool_up.
Against: this was the only question with a visible winding clue; it now duplicates 025 and 027, and the real question
(speed up or call?) is avoided, not answered.

**P5 (019): accept.**
Reason (O, REAL): the stepper is open loop (extruder.py:69-83), so it cannot report a speed. Slowing the pull does
not add load to a feed that is losing grip.
Against: "advances more slowly than usual" is something an operator can hardly see at 0.12 rpm (about 1 mm of stick
in 16 s; A). The clue may be unrealistic even if the key is right.

**P6 (020): accept.**
Reason (O, SIM): a feed-side change reaches the camera through the melt lag (`melt_tau` 20 s, GUESS) plus travel
(150 mm at about 25 mm/s), so "a minute" fits and "a few seconds" did not.
Against: the REAL doubt about feed_up on a slipping feed is untouched; the key stays SIM-only (For Hung item 3).

**P7 (037): accept.**
Reason (REAL, O): a camera scale shift is still fully decidable from the micrometer reading; the stock diameter is
pixels times one stored coefficient (fiber_camera.py:107), so any change in camera distance changes it.
Against: "after the frame was wiped down" still points at the camera; the hint is weaker, not gone.

**P8 (shot-005): accept.**
Reason (O): 0.14 rpm and 36 rpm give 0.351 mm; 36 to 34 rpm stays where the motor line gives positive duty
(calibration.yaml: 0% at about 20 rpm).
Against: the test questions 017 and 023 still sit at 15 rpm, so the examples are now cleaner than the test.

**P9 (worked examples): accept.**
Reason (O, REAL): duty at 100% while the reading is above setpoint cannot come from the PID (duty = error + ...,
fault_sim.py:210, would be near 0), so no setpoint change can help; stop is the only answer. The healthy example
shows the model that a 1% error is left alone.
Against: there is now no example of "thick, so pull faster", only its mirror; the stop example makes 011 and 035
nearly free points; and the healthy example's label depends on Hung's answer to item 1. If the harness takes only
five examples, I would keep the stop example and lose shot-003 last.

**P10: vote A** (keep 031–034, labelled SIM-only, and still add the one-thermistor question from A6).
Reason (O, SIM): the questions are sound redundancy reasoning and their duty figures match the heater model; the
second thermistor is parked, not cancelled. Dropping four cuts the set to 46 and removes most of the "call a
person for a sensor fault" cases.
Against: the report is about a real FrED, and four questions rest on a reading no FrED gives (extruder.py:101).
A reader may take the score as evidence for real hardware.

**P11, each new question:**

- **N1 (Neon's new-005): amend.** The physics does not hold with the stock gains. With kp 1 and ki 0.001
  (fault_sim.py:200, 210), a reading 1 C under setpoint adds 1% duty at once and about 0.06% per minute; duty cannot
  climb from 13% to 48% in three minutes (O, SIM). High duty needs a reading well below setpoint. My own round-1 N1
  had the same fault. Exact replacement, same choices and key **D stop**:
  > Setpoint is 95 C. Over one minute the single thermistor reading fell from 95 C to 62 C and has stayed near 62 C for three minutes, although heater duty has been about 46% the whole time (usual 13%). The room is steady at 23 C. Melt below the nozzle looks unusually runny and diameter swings 0.24 to 0.43 mm on a 0.35 mm target. Feed 0.12 rpm, spool 31.0 rpm, fan 30%.

  (33 C of error gives 33% duty, plus the 13% already held: 46%. It matches the agreed cutoff rule "duty over 50%
  for 60 s with under 2 C rise", SYNTHESIS.md gate 1 item 5.)
  Against: the gains come from the GUI on a real machine (extruder.py:189-191), so the exact duty is an assumption;
  and a reading 33 C low also fits a real cold block with a failed heater, where stop is harmless but not needed.
  The runny melt is what separates the two.

- **N2 (reading 0 C, duty 100%): accept.** Reason (O, REAL): stock code returns 0 for a shorted or open thermistor
  (extruder.py:112-113) and the PID then asks for full power. Against: hold_call is offered and "flag a person" is
  not absurd to a small model; but doing nothing at 100% duty is unsafe, so the key is still single.

- **N3 (slow drift, fuller spool): amend,** only to meet the one-thermistor rule. Replace "Thermistors 95.0 and
  95.2 C at a 95 C setpoint." with "Thermistor 95.1 C at a 95 C setpoint." Rest and key **A spool_down** unchanged.
  Reason (REAL): a fuller spool has a larger winding radius, so the same rpm pulls faster and thins the fiber.
  Against: the 7% slide in 5 min is from the model's range (2.8–8%, SYNTHESIS.md A4), never measured.

- **N4 (fiber break): amend,** same rule. Replace "Thermistors 95 and 95 C at a 95 C setpoint." with "Thermistor
  95 C at a 95 C setpoint." Rest and key **B stop** unchanged. Reason (REAL): with no fiber to pull, the feed keeps
  pushing melt onto the fans and frame; no speed setting re-threads it. Against: nothing is overheating, so "call a
  person" is as safe as stop; the question is single-answer only because hold_call is left out (For Hung item 5).

- **N5 (Neon's new-004, half-second jump): accept.** Reason (SIM, REAL): the neck cannot change diameter in one
  row; the simulator's neck lag is about 1 s (fault_sim.py:237, GUESS) and a feed-side change is slower still, so a
  step between two rows is the camera. Against: a spool coupling that lets go at once could make a near-step in
  about 2 s, which a small model cannot tell from 0.5 s; without a hand measurement this is the weakest new question.

## One note for the lead (not a new topic; same physics check as N1)

035 says the control thermistor "holds at 95 C" with duty at 40%. With the stock gains that pair cannot hold for
long either (O, fault_sim.py:210). The key (stop) does not depend on it, so no change is needed; it only matters if
the report quotes the question as realistic.

## For Hung (one addition)

7. Which heater PID gains are really set in the GUI on each machine? The simulator assumes kp 1, ki 0.001, kd 0.05;
   every duty figure in the test (N1, 031–035, 044–047) follows from them.

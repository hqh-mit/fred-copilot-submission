# Synthesis: council on the FrED answer key (4 Dec 2026)

Seats: Fable and Neon, three rounds. Luna was out (Codex usage limit until 16 Dec). Every point below was agreed by
both seats on fixed texts (LEDGER.md), except the ones marked "Hung decides". Physics checks the lead made against the
code are in LEDGER.md under "Lead's checks".

## 1. Verdict

| Request | Verdict |
|---|---|
| "I need to read these tests to see what the right action is" | **Yes, but only about 7 decisions.** 43 of 55 keys were right as written. The council fixed the rest; what is left needs someone who runs the machine. |
| "Make sure the answers are physics informed" | **Done where the code allows.** Every key now follows the volume balance (diameter = preform × √(feed/pull)), the stock PID, the stock sensors and the motor calibration. The melt, cooling and camera numbers are still guesses, so keys that rest on them are marked medium confidence. |

## 2. Agreed changes (both seats)

1. **Healthy runs (044–048, 050) and 049:** the right answer is "change nothing and keep watching" (`no_change`, the
   policy returning None), not `hold_call`. In the copilot, hold_call also switches the copilot off for the run
   (`sim/fault_sim.py:269`). 049 becomes a 1% (not 3%) error, so pulling faster is no longer defensible. 046's
   "ambient sensor" becomes a wall thermometer (no FrED has one). *Always-hold_call then scores 30%, not 44%.*
2. **034:** the second thermistor holds steady at 104 C instead of "rising", so stop (not offered) is no longer the
   safe answer.
3. **026:** the "loosely wound" clue is removed; it made hold_call defensible.
4. **019:** the open-loop feed stepper cannot "report" its speed; the stick is seen to advance slowly instead.
5. **020:** "over a few seconds" becomes "over the last minute"; a real diameter change cannot be faster than the
   melt lag plus the ~6 s trip to the camera.
6. **037:** "the camera was knocked" (a giveaway) becomes "the frame was wiped down".
7. **Worked examples:** shot-005 and the new shot-001 move above ~20 rpm, where the spool motor's calibration gives
   0% duty (`calibration.yaml`). shot-001 becomes a healthy example (keep watching). A sixth example is added: stop,
   when heater duty stays at 100% with the reading above the setpoint (the control loop is not in charge).
8. **Five new questions**, each with one thermistor:
   - N1 thermistor slipped out of the block (reads 62 C, duty 46%) → stop;
   - N2 reading falls to 0 C with duty 100% (the stock code's open/short behaviour) → stop;
   - N3 slow thinning as the spool fills → spool_down;
   - N4 fiber break → stop;
   - N5 camera step between two half-second rows → hold_call.
9. **Physics correction found in round 2:** Neon's first one-thermistor overheat question (reading 94 C, duty
   13→48%) cannot happen with the stock PID gains (`fault_sim.py:210`: 1 C of error adds about 1% duty). Fable's
   version replaced it.

## 3. Hung decides (one at a time)

| # | Question | Fable | Neon | Lead's recommendation |
|---|---|---|---|---|
| 1 | Healthy machine: stay silent (`no_change`) or flag you? | silent | silent | silent; a flag every few minutes would be ignored |
| 2 | Keep the four two-thermistor questions (031–034)? A real FrED has one | keep, label simulator-only | drop | drop: the report is about a real FrED |
| 3 | Then: one thermistor reading in every other question? | only if 2 = drop | yes | follows from 2 |
| 4 | Lowest spool speed the motor really holds (017, 023 sit at 15 rpm) | ask | ask | needs a hand test, 12 V on, someone at the machine |
| 5 | On a feed that is losing grip, would you push the stick faster? (020, 022 keyed feed_up) | ask | ask | you know the gear |
| 6 | A heater setpoint that moved by itself: correct it or call you? (007–012) | ask | ask | — |
| 7 | Fiber break: stop, or call you? (N4 keyed stop) | ask | ask | — |
| 8 | Which heater PID gains are really set on each machine? Every duty number in the test assumes kp 1, ki 0.001, kd 0.05 | added | — | a photo of each GUI would settle it |

## 4. Next steps

- Build `fred_actions_v2.jsonl` and `fred_shots_v2.jsonl` from section 2 plus Hung's answers, keep v1 for the record,
  and re-score the FrED set on every model (minutes; MMLU and ARC are unaffected).
- Report both versions' scores, labelled: the answer key is simulator-and-physics reasoning, not measured on a FrED.

## 5. Hung's choices
1. Healthy machine: **stay silent** (`no_change`) (4 Dec 2026, Q).
2. Two-thermistor questions: **drop 031–034**; every other question uses one thermistor reading (P12, with Fable's exact phrases). Lead: 035 also rests on a second thermistor, so it goes too; N1 covers the one-thermistor overheat (Q, 4 Dec 2026).
3. Lowest spool speed: **Hung will test it at the machine**; 017 and 023 stay at 15 rpm until then (Q, 4 Dec 2026).
4. Feed losing grip: **call Hung** (Q, 4 Dec 2026). 020 and 022: the feed_up choice becomes hold_call, keyed hold_call (no thickening action is left offered, so it is the only answer). Lead, applying the same answer: 019 shows the stick visibly advancing slowly, the clearest slipping-feed case, so its spool_down choice becomes hold_call and it is keyed hold_call. 021 and 024 show thin fiber with no sign of slipping and stay spool_down (pulling slower does not load the feed).
5. Setpoint that moved by itself: **call Hung** (Q, 4 Dec 2026). 007–010 and 012: the keyed heater_up/heater_down choice becomes hold_call (same letter). 011 (setpoint 140 C, block 136 C and rising) stays stop.
6. Fiber break: **"Stop and call me!"** (Q, 4 Dec 2026). N4 stays keyed stop, with hold_call not offered (the test takes one action). Design note for tier 2: a stop must also notify Hung; stop and call are not either/or.
7. Heater PID gains: **Hung will check the GUI** on each machine. Until then the duty numbers stay as they are and the report labels them "assumes stock gains (kp 1, ki 0.001, kd 0.05)" (Q, 4 Dec 2026).

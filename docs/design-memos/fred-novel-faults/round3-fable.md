# Round 3, Fable: votes on `draft_set.jsonl` (4 Dec 2026)

Read: `round2-neon.md`, LEDGER "After round 2", `draft_set.jsonl`, `fred-device/spooler.py:119–162`,
`sim/fault_sim.py:56`. Every number below was reworked; nothing here is a measurement.

Equations used: diameter = 7 mm × √(9.82 × feed ÷ (core × spool)); healthy heater duty 13.4% at 95 °C, 14.6% at
100 °C, 15.7% at 105 °C; spool loop command = 0.5·error + 0.5·integral (integral limited to ±100), then
duty = 2.538 × command − 51.3.

**One new physics fault found (nf-011).** With the stock spool gains the speed does not jump to a new setting. If the
motor follows its calibration line, a setpoint step is covered one third at once and the rest with a 3-second time
constant (1.5·dr/dt = 0.5·(set − r)). Four seconds after 27 → 29 rpm the encoder reads 28.6, not 29.0.

## Votes

| Item | Vote | Reason and check |
|---|---|---|
| nf-001 | yes | 19% holds a still block at 118 °C, gap 24 °C, rule quiet; at 10.1 V spool needs 32.6% duty, integral 66 < 100. Hung: call or stop. |
| nf-002 | yes | Error 31 fills the integral from 62 to 100 in 1.2 s; command 65.5 → 115%, clipped to 100%. A free motor would run 59.6 rpm and thin to 0.252 mm, so a still 0.350 mm strand means stalled. |
| nf-003 | yes | 65.5 = 1.25 × true → 52.4 rpm, reads 26.2, 81.7% duty, 0.350 × √(31/52.4) = 0.269 mm. One step down still leaves 51.6 rpm (0.271 mm). |
| nf-004 | yes | PID 13.4 − 13 ≈ 0%; 0.65 °C/s against 0.68 at full power. Timing note stands. |
| nf-005 | yes | 0.16 and 25 rpm give 0.450 mm; duty 15.7%; spool integral 50, motor duty 12%. It sits exactly on the 25 rpm line the lead set. |
| nf-006 | yes | 0.12 and 27 rpm give 0.375 mm; integral 54. |
| nf-007 | yes | 0.350 × √(15.2/18) = 0.322 mm; 29 rpm gives 0.333; 27 rpm gives 0.345 (inside the band), so it never needs to go under 27. |
| nf-008 | yes | 0.350 × √(15.2/13) = 0.379 mm; 33 rpm gives 0.367; on target at 36.2 rpm, integral 72. |
| nf-009 | yes | A real 0.385 mm needs 21% more feed or 25.6 rpm; encoder says 31.0, caliper 0.35. |
| nf-010 | yes | 60 rows × 0.5 s = 30 s; 13% held keeps the block near 95 °C. |
| nf-011 | **amend** | Question: replace "reading 29.0 rpm" with "**reading 28.6 rpm and still rising**". Why: add "stock spool loop covers a step with a 3 s time constant, so 4 s after the step it reads 28.6 rpm". Key unchanged, and stronger: neither the spool nor the camera has caught up. The 150 mm camera distance is marked GUESS ±30% in `fault_sim.py:56`; even at 105 mm the trip is 4.5 s plus neck lag, still over 4 s. |
| nf-012 | yes | 27 min × 3.70 mm/min = 99.9 mm. Waits on the real stick length. |
| nf-013 | yes | Flow 78% for 40 s is a 0.5 mm gap; now in a 2% wander. |
| nf-014 | yes, **mark medium** | Machine numbers are healthy. But the Pi that throttles also runs the heater loop, so call is defensible. Keep it out of the high-confidence subset. |
| nf-015 | yes | Volume balance has no material term; wander 3.4%. |
| nf-016 | yes | (0.322/0.350)² = 0.846; spool on setting. Hung 4 gives call. |
| nf-017 | yes | Stock PID from 23 °C: 76.6 °C, 25.4% duty, +7.6 °C/min at 180 s. |
| nf-018 | yes | 14.6% healthy at 100 °C, logged 15%. |
| nf-019 | yes | 98% of flow, so a 2% leak hides in the wander. |
| nf-020 | **amend** | (1) Question: "heater duty 14%" → "**heater duty 13%**"; why: delete "(~13.4% baseline + slight melt load)". The heater model has no melt-load term, so 14% is unsupported. (2) Why: add "spool integral 92 of 100". (3) Slice: **tree-visible numbers**, not deciding words: the reader gets spread 0.29 and fan 20, the `fan_blocked` picture, so no word-stripped copy is needed. (4) Mark medium: the cooling law is not measured. |
| nf-021 | yes, medium | 60/31 = 1.94 s; ±4.3% diameter needs ±8.6% pull speed or more. Already marked. |
| nf-022 | **amend**, medium | Question: replace "the winding guide has jammed at the left flange so fiber is piling" with "**the fiber has stopped moving along the reel and is piling**". I could not confirm a FrED has a winding guide. Numbers hold: 18.2 mm gives 0.320 mm; 5.9 m of fiber in 4 minutes is about 520 mm³, a ring 15.2 → 18.2 mm roughly 8 mm wide. The same numbers are keyed spool_down in v2 fred-053, so this key rests on an unmeasured tangle risk. |
| nf-023 | yes, **amend slice** | Physics fine (16/13.4 = 1.19; gap 11 °C). Slice should be **harmless words**: the tree sees a healthy row with duty 16, as in `ambient_shift`. |
| nf-024 | yes, if Hung says requests belong | 95 + 5 = 100 °C, inside 80–115; person stated present. |
| nf-025 | yes, if Hung says requests belong | 29 rpm gives 0.362 mm, 25 rpm gives 0.390 mm. |

## Across the set

- **Tags.** Several `why` texts still carry round-1 tags that disagree with the `slice` field (nf-012 says
  "numbers+words", nf-013 "numbers-only"). Amend: the lead rewrites each bracket tag to match `slice`.
- **Choice wording** is consistent (stop with "and call a person" in all four uses).
- **Balance** after my slice changes: call 8/23 = 35%, silent 8/23 = 35%, adjust 4, stop 3. Slices: tree-visible
  10, log-only 3, harmless 4, deciding 6 (8 with the two requests).
- **Assumed, to list for Hung:** default spool gains (kp 0.5, ki 0.5), stock heater gains, stick length, camera
  distance, and the 25 rpm floor.

## Best argument against my own votes

I voted yes on 20 of 25, and two of the three faults this council caught (the impossible encoder item, the 3-second
spool lag) came from an equation nobody had opened until late. That pattern says more are probably hiding where no
equation exists: the cooling items (nf-020), the winding items (nf-021, nf-022) and the Pi item (nf-014) pass only
because there is nothing to check them against. My nf-011 fix also assumes the motor follows its calibration line
instantly and that the GUI still has its default gains; if either is off, 28.6 is as wrong as 29.0. A stricter vote
would keep only items whose key follows from a checked equation (about 17), and that smaller set could not show
anything but a very large gap.

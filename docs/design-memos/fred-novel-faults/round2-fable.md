# Round 2, Fable (4 Dec 2026)

Read: `round1-neon.md`, `LEDGER.md`, `fred-device/spooler.py:119–162`. Reasoning only, no measurement.

**New check, spool loop.** The stock loop commands `0.5·error + 0.5·integral` (integral limited to ±100) in rpm, then
the calibration line turns that into duty. At rest the integral is twice the speed (62 at 31 rpm), so:
- the highest speed it can hold is 50 rpm (lead's point);
- any lasting shortfall means the motor is being driven hard: reading 26 at set 31 is a command of 52.5 rpm, 82% duty
  instead of 27%;
- **N003 cannot happen as written.** An encoder that reads low makes the loop speed the real spool up, so the fiber
  goes thin; "reads 16, diameter on target" is impossible. Corrected version in (d).
- A stalled spool (N002) sits at 100% motor duty (command 65.5 rpm → 115%, clipped). That is the reason to stop.

## (a) Votes, row by row

| Scenario | Vote | Key I back |
|---|---|---|
| Feed not delivering (F009, N018) | keep F009 text (operator-heard); N018's "melt leaves crookedly" is narrator | call |
| Stick buckled, fiber falling fast (N019) | drop: sits between Hung 4 (call) and Hung 6 (stop), narrator text, and a model answers after the break | — |
| Gap between sticks (F005) | keep | no_change |
| Stick used up (F012) | keep, pending stick length | call |
| Frozen log (F007 + N006) | keep, merged in (d) with Neon's time stamp | call |
| Camera drift, caliper on target (F008) | keep | call |
| Camera step with sunlight (N017) | drop: v2 fred-055 with a cause sentence added | — |
| Room darker, unchanged (F019) | drop mine: weakest of the healthy items | — |
| Duty 19%, reading on setpoint (F001) | keep; spool-loop line added in (d) | call (Hung: or stop) |
| Sag with droop and spool lag (N001) | drop: a 6 rpm lag needs the rail near 6.6 V, where the heater could not hold 91 °C. Without the lag it is F001 | — |
| Desk fan on the block (F002) | drop mine: I concede the tree sees the `ambient_shift` picture | — |
| Warm-up (F003) | keep | no_change |
| Operator raised setpoint and said so (F004) | keep | no_change |
| Other brand, readings normal (F006) | keep | no_change |
| Softer brand, wide swing (N010) | drop: `fan_blocked` picture, narrator text | — |
| Low-temperature sticks, 105 °C sheet (N011) | drop: rewards a heater change against the run sheet with nobody stated present | — |
| Wet stick (F010) | drop mine: never run, rare | — |
| Once-per-turn ripple (F011) | hold for the 40-item set: medium confidence | call |
| Empty reel at 27 rpm (F013) | keep | spool_up |
| Reel filling, second point (F014) | drop mine: at ≥ 25 rpm it repeats v2 fred-053 | — |
| Wider core (F020, N008) | keep N008 (on target at 26.2 rpm), drop F020 | spool_down |
| Narrower core (N009) | reserve: same picture as F013 | spool_up |
| Guide stuck, piling at one flange (N015) | drop: same numbers as fred-053 (keyed spool_down), tangle risk unmeasured, unsure a FrED has a guide | — |
| Thick at 50 rpm (N004) | drop: simulator picture, and 50 rpm is the loop's limit | — |
| Spoken requests (F015, F016) | keep, reported apart; Hung decides | heater_up, spool_down |
| Heater stuck on (F017) | keep | stop |
| Melt on wires (F018) | keep | stop |
| Spool stalled (N002) | fix (Neon): camera shows the same still strand or zeros, not 1.45 mm; add "motor at 100% duty" to the why | stop |
| Encoder reads low (N003) | fix: rewritten in (d) | call |
| Unusual healthy recipe (N005) | reserve: healthy run at other numbers | no_change |
| 4 s after a spool step (N007) | keep: the copilot's own double-correction trap | no_change |
| Pi throttling, log live (N014) | keep; medium, since the same Pi runs the heater loop | no_change |
| Cracked fan blade (N016) | drop: one sound word decides it | — |
| Fiber on the motor shaft (N020) | drop: numbers are sound (82% duty) but it repeats N002 and is narrator text | — |

## (b) Open design points

**P1 size.** Option A: 40 now (20 scenarios × with/without words). Option B: 20 now, 40 later if the gap is
moderate. **I recommend B plus word-stripped copies of the deciding-words items only** (6 here, so 26 prompts). I
move to Neon's side because the merged set has only 6 deciding-words items, so doubling all 20 buys little.
*Against my pick:* slices of 9, 3, 2 and 6 prove nothing alone; only the overall count can be tested, and a
moderate gap will come out "not shown".

**P3 extra arms.** Option A: both arms. Option B: neither. **I recommend the word-stripped model arm now, and the
tree-plus-flags arm as a table, not a build:** list which single added column would fix each tree miss (rows repeat →
frozen log; minutes since stick load → stick used up; seconds since last command → N007; "a person changed this" →
F004). The simulator cannot produce those flags, so a trained arm is real work.
*Against:* an unbuilt arm is an untested claim, and it is the claim that most weakens the case for a model.

**P4 narrator.** Option A: every clue that is not in the log is quoted from the operator or the run sheet. Option B:
narrator text allowed, as in v2. **I recommend A.** *Against:* "the operator says" becomes a cue that something is
wrong, and the new set stops reading like v2. Answer to that: two silent items also carry operator speech (F004,
F006).

**P7.** Agree with Neon: once a fixed rule covers an item, drop it from model scoring but keep it in a "rule-covered"
row. F017 and N002 are the candidates.

## (c) Merged set I propose: 20

| Slice | Scenarios (key) |
|---|---|
| Tree-visible numbers (9) | F001 (call), F005 (no_change), F008 (call), F013 (spool_up), N008 (spool_down), N012 (fan_up, soft zone quoted from the operator), F017 (stop), N002 fixed (stop), N003 rewritten (call) |
| Log-only numbers (3) | F007+N006 (call), F012 (call), N007 (no_change) |
| Harmless words (2) | F006 (no_change), N014 (no_change) |
| Deciding words (6) | F003 (no_change), F004 (no_change), F009 (call), F018 (stop), F015 (heater_up), F016 (spool_down) |

Count: call 6 (30%), no_change 6 (30%), adjust 5 (25%), stop 3 (15%). Always-call 30%. Every spool setting is 25 rpm
or more (lowest 27; N008 lands at 26.2) and none is above 46 (integral 92 of 100).
If Hung drops spoken requests, N009 (spool_up) and N005 (no_change) take their places: call 30%, no_change 35%.
The brief's winding faults are then covered only by reel events; F011 waits for the 40.

## (d) JSON I take on

Three items: **F001** (question unchanged, spool-loop check added), **F007+N006** (merged), **N003r** (rewrite; Neon
may reword). All three passed `read_questions.read()`; ids are placeholders for the lead to renumber. N002 and
N012 stay with Neon. My other kept drafts stand as in round 1.

```jsonl
{"id": "F001", "fault": "heat_demand_up", "question": "For the last twenty minutes heater duty has sat at 19%; earlier in this run it was 13%. The thermistor reads 95.0 C at a 95 C setpoint and the room has stayed at 23 C. Diameter 0.350 mm against a 0.35 mm target, all frames valid. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. Nothing was changed.", "choices": ["no_change (leave every setting as it is and keep watching)", "heater_down (lower the heater setpoint 5 C)", "hold_call (do nothing and flag a person)", "fan_up (more cooling air on the fiber)"], "answer": "C", "why": "[numbers-only; tree can see it: duty 19 with reading on setpoint] Two causes fit and the log cannot split them: the heater gives about 70% of its power (harmless), or the reading is low and the block is hotter. No setting fixes either, so a person must look. Number check: healthy duty at 95 C is 13.4%; 19% would hold a healthy block near 118 C (heat balance, 6.71 C per % with the fitted loss), a 24 C gap, so the fixed 25 C rule stays quiet (its own model settles near 110 C); 13.4/19 = 0.71 power, e.g. 12 V sagging to 10.1 V. Spool loop check (kp 0.5, ki 0.5, integral limit 100): at 10.1 V the motor needs 27.4 x 12/10.1 = 32.6% duty, an integral of 66 of 100, so the spool still reads 31.0 and a sag leaves no mark there. Stop is left out on purpose; Hung decides whether stop belongs here. Reasoning, not a measurement."}
{"id": "F007+N006", "fault": "log_frozen", "question": "The last 60 log rows are the same in every column, digit for digit, and the time stamp has not moved for 30 seconds: thermistor 95.2 C at a 95 C setpoint, heater duty 13%, diameter 0.351 mm against a 0.35 mm target, feed 0.12 rpm, spool set 31 rpm reading 31.0, fan 30%. Before that, each row differed a little from the one before, in the diameter's third decimal and the spool reading's first.", "choices": ["no_change (leave every setting as it is and keep watching)", "spool_up (pull the fiber faster)", "hold_call (do nothing and flag a person)", "heater_down (lower the heater setpoint 5 C)"], "answer": "C", "why": "[log-only numbers; the tree sees one healthy row and cannot see that it repeats or that time stopped] Live sensors never repeat for 30 s (this machine's normal state has a 2% diameter wander), so the copilot is reading stale data and cannot judge the run; no setting restarts a stalled logger or Pi. The frozen duty is the harmless one, so call rather than stop. Number check: 60 rows x 0.5 s = 30 s; a heater held at 13% keeps the block near 95 C (healthy duty 13.4%); 0.2 C of error is 0.2% duty; 31 rpm is 27% motor duty with the spool integral at 62 of 100. The fixed stop rules step once per row, so they are blind here too. Reasoning, not a measurement."}
{"id": "N003r", "fault": "spool_encoder_undercount", "question": "For two minutes: spool set 31 rpm reading 26.9 rpm. Over the same two minutes the camera diameter fell and now holds steady at 0.270 mm against a 0.35 mm target (all frames valid), and a caliper check on fiber from the spool reads 0.27 mm. Feed 0.12 rpm. Thermistor 95.0 C at a 95 C setpoint, heater duty 13%. Fan 30%.", "choices": ["spool_down (pull the fiber slower)", "spool_up (pull the fiber faster)", "feed_up (push the plastic stick in faster)", "hold_call (do nothing and flag a person)"], "answer": "D", "why": "[numbers-only; tree can see it: fiber 23% thin, caliper agrees, spool reading 4.1 rpm under its setting] The two readings contradict each other: a spool turning slower than set makes thick fiber, not thin. The volume balance and the caliper say the spool really turns near 52 rpm, so the speed reading is wrong (it counts about half) and the speed loop is pushing flat out against it. A lower setting barely moves the real speed, so no offered step fixes it. Number check: 0.350 x sqrt(31/52.05) = 0.270 mm; stock spool loop (kp 0.5, ki 0.5, integral limit 100) gives a command of 0.5 x (31 - 26.9) + 50 = 52.05 rpm, 80.8% motor duty, and 26.9/52.05 = 0.52 of the true speed is what the encoder reports; after one step down to 29 rpm the real speed is still 51.3 rpm (0.272 mm). This replaces 'reading 16 with diameter on target', which the closed loop cannot produce. Assumes the GUI's default spool gains. Reasoning, not a measurement."}
```

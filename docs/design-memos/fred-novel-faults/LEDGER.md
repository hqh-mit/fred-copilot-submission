# Ledger: FrED faults the tree was never built for

Seats: Fable, Neon. Luna out (Codex usage limit until 16 Dec), not replaced.

## Lead's checks (after round 1)
- **Fable's stop-rule numbers hold** (ran `SafetyCheck` with the reading held at 95 °C for an hour): heater duty 19% →
  heat-model gap 15.0 °C (rule quiet, so F001 reaches the model); 23% → 25.4 °C (rule fires); 28% → 38 °C.
- **The spool motor is closed-loop** (`fred-device/spooler.py:119` `dc_motor_close_loop_control`): PID on the
  encoder, GUI defaults kp 0.5, ki 0.5, kd 0.05, integral clamped to ±100, output in rpm units passed through the
  calibration line. A moderate supply sag is compensated by the loop: 35 rpm under a 9.8 V rail needs about 46% duty,
  well inside reach. **So N001's "spool set 35, reading 29" cannot come from a sag.** The integral clamp also caps the
  sustained command near 50 rpm (0.5 × 100), so **N004's 50 rpm sits exactly at the loop's ceiling**: fine on paper,
  but any extra load leaves it short.
- **N002's numbers can't happen:** when the pull stops, the fiber in front of the camera stops moving too, so the
  camera keeps seeing the old 0.35 mm strand (or loses it); it cannot watch the diameter grow to 1.45 mm 150 mm below
  the nozzle.
- **Low spool speeds:** F014 (23 rpm = 7% motor duty) and F020 (target needs 23.6 rpm) sit near the ~20 rpm point
  where the motor gets 0% duty. Hung is still to test the lowest working speed; v2 kept 15–25 rpm items open until then.
  Prefer operating points at or above 25 rpm (Neon's practice).
- Volume-balance and PID numbers in every other draft check out (F005, F008, F012, F013, F017, N003, N005, N007,
  N008, N009 recomputed).

## Design points

| ID | Point | Fable | Neon | State |
|---|---|---|---|---|
| P1 | Size | 40 = 20 scenarios × 2 (with and without the deciding words); one pre-named main comparison | 20 now, 40 later if the gap is moderate | **open** |
| P2 | Score slices separately, never one blended number | numbers-only / harmless words / deciding words | tree-visible numbers / log numbers outside the 13 features (timing, staleness) / numbers+words | **agreed in substance**; lead proposes 4 slices: tree-visible numbers, log-only numbers outside the 13, harmless words, deciding words |
| P3 | Extra arms | model without the words; tree + 3 flags (stick age, "a person changed this", rows repeat) | not raised | **open** |
| P4 | Words must be something the operator said or the run sheet shows, never a narrator who sees the machine | yes | several drafts use narrator text (N015, N016, N018, N019, N020) | **open** |
| P5 | Balance | call 35 / silent 30 / adjust 25 / stop 10 | call 35 / silent 20 / adjust 30 / stop 15 | **agreed**: call ≤ 40%, every class present, letters balanced |
| P6 | Heater cartridge failing | flag: the heat rule catches it | drop: caught | **agreed: drop** |
| P7 | Stop-rule gaps found | frozen log; heater stuck on (duty 0, reading climbing) | frozen log; stalled spool | **agreed to report to Hung**; open: retire an item from model scoring once a fixed rule covers it (Neon) |
| P8 | Spoken requests (F015, F016) belong in a fault test? | Hung decides | not raised | **for Hung** |
| P9 | Stick length | assumed 100 mm | not used | **for Hung** (measure one) |

## Draft questions: merge list (F = Fable, N = Neon)

| Scenario | Drafts | Key(s) | State / lead's note |
|---|---|---|---|
| Feed not delivering (clog, jam, set screw) | F009, N018 | call | **agreed key**; merge to one, operator-heard clues only |
| Stick buckled and jammed, fiber falling fast | N019 | stop | **open**: stop (fiber about to break) vs call (Hung 4: feed not delivering → call) |
| Gap between sticks, already healing | F005, N013 | no_change | **agreed**; keep F005 (numbers-only) |
| Stick used up | F012 | call | Neon to vote; stick length assumed |
| Frozen log | F007, N006 | call | **agreed**; merge |
| Camera drifts with daylight, caliper on target | F008 | call | Neon to vote |
| Camera steps instantly with sunlight | N017 | call | Fable to vote; overlaps F008 |
| Room darker, readings unchanged | F019 | no_change | Neon to vote |
| Supply sag, reading on setpoint, duty 19% | F001 | call (stop for Hung) | Neon to vote |
| Supply sag with droop and spool lag | N001 | call | **needs fix**: closed-loop spool can't lag 6 rpm (lead's check) |
| Desk fan across the block, duty up | F002 | no_change | **open**: Neon calls steady door draft a duplicate of ambient_shift; F002 is air on the block, not room temperature |
| Warm-up from cold | F003 | no_change | Neon to vote |
| Operator raised setpoint and said so | F004 | no_change | Neon to vote |
| Different stick brand, readings normal | F006 | no_change | Neon to vote |
| Softer brand, long soft zone, wide swing | N010 | fan_up | **open**: same 13-number picture as fan_blocked, which the tree learned → not new for the tree |
| Low-temperature sticks on a 105 °C sheet, fan maxed | N011 | heater_down | **open**: overrides the run sheet; heater action with nobody said to be present |
| Wet stick at 105 °C | F010 | call | Neon to vote; medium confidence |
| Once-per-turn ripple from a lump on the reel | F011 | call | Neon to vote; medium confidence |
| Empty reel swapped in at 27 rpm | F013 | spool_up | Neon to vote |
| Reel filling, second operating point | F014 | spool_down | **needs fix**: 23 rpm near the motor floor |
| Wider core (20 mm / 18 mm) | F020, N008 | spool_down | merge; keep the one with rpm ≥ 25 at target |
| Narrower core (13 mm) | N009 | spool_up | Fable to vote |
| Guide stuck, fiber piling at one flange | N015 | call | Fable to vote; narrator text (P4) |
| Thick fiber with spool at its 50 rpm ceiling | N004 | feed_down | **open**: unexplained thick fiber with speeds on setting = simulator's spool_slip, so not new; 50 rpm is the PID's ceiling |
| Spoken requests (heater step, new product) | F015, F016 | heater_up, spool_down | **for Hung** (P8) |
| Heater stuck on, duty 0, reading climbing | F017 | stop | agreed key; model too slow (range rule fires in ~33 s); report as timing loss |
| Melt leaking onto wires, operator leaving | F018 | stop | Neon to vote |
| Spool motor stalled | N002 | stop | **needs fix** (camera can't see 1.45 mm); key stop agreed? Fable to vote |
| Encoder reads 16 at 31, diameter and caliper on target | N003 | call | Fable to vote |
| Unusual but healthy recipe (105 °C, 0.45 mm) | N005 | no_change | Fable to vote |
| Asked 4 s after a spool step, camera not caught up | N007 | no_change | Fable to vote |
| Fast recipe, soft further, fan at 20% | N012 | fan_up | **open**: 13 numbers look like fan_blocked (tree pattern) |
| Pi throttling, log live, machine healthy | N014 | no_change | Fable to vote |
| Cracked fan blade, buzzing | N016 | call | **open**: Fable "bad, tests word-spotting"; Neon "good with changes" |
| Fiber wrapped on the motor shaft, spool slowing | N020 | stop | Fable to vote |

## Rounds
- Round 1: both in. Round 2: answer the open IDs and vote on every row, then propose your merged set.

## After round 2
**Lead's checks:** both seats independently found that N003 ("encoder reads 16 rpm, diameter on target") can't happen
with the closed-loop spool: a low-reading encoder makes the PID drive the real spool faster, so the fiber gets thin.
Neon's fixed version (reads 26.2 rpm at 82% PWM, true about 52.4 rpm, fiber 0.269 mm) checks out: the integral clamp
gives an output of 0.5 × 4.8 + 0.5 × 100 = 52.4 rpm-equivalent, 2.538 × 52.4 − 51.3 = 81.7% duty, and
0.350 × √(31/52.4) = 0.269 mm. N002's fix (100% PWM; a free motor would reach (100 + 51.3)/2.538 = 59.6 rpm; the
stranded fiber at the camera stays 0.350 mm) checks out. The tree's number reader (`read_questions.read`) was run on
every item of `draft_set.jsonl`; it extracts the deciding number wherever the item is tagged tree-visible.

**Agreed by both (17):** F001, N002 (fixed), N003 (Neon's fix), F017, N005, F013, N008 (merged with F020, 18.0 mm core),
N009 (fixed), F007+N006 (merged), N007, F012, F005, N014, F009+N018 (merged), F003, F004, F018.
**P4: agreed.** Operator or run-sheet words only, no narrator. **P7: agreed.** An item a fixed rule covers moves to
a "rule-covered" row (F017, N002 candidates).

**Settled by the lead:**
- **P1 size and the 6 split items:** both seats say 20 is underpowered, and the split is only over which 3 of 6 extra
  items to keep (Fable: F008, N012, F006; Neon: F011, N015, F002). Keep all 6: **23 items**, plus F015/F016 if Hung
  says spoken requests belong (25). Medium-confidence items (F011, and any a seat marks) are also scored as a
  separate high-confidence subset. Always-call scores 8/23 = 35%.
- **P3 extra arms:** the word-stripped copy of every deciding-words item runs now (cheap). The tree-plus-flags arm
  stays a table (which one added column would fix each tree miss); the simulator can't produce those columns, and
  the deadline is 9 Dec.
- **Answer letters** will be rebalanced by the lead by reordering choices after round 3 (now A6 B4 C8 D5).
- N012's soft-zone clue reworded as operator speech (P4).

**Round 3:** each seat checks every item of `draft_set.jsonl`: yes / amend (exact replacement words) / no, with the
physics reason.

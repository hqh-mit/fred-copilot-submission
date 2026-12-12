# Synthesis: FrED faults the decision tree was never built for (4 Dec 2026)

Seats: Fable and Neon, three rounds. Luna out (Codex usage limit until 16 Dec), not replaced. The question file is
[novel_set.jsonl](novel_set.jsonl) (25 items: 23 ready, 2 waiting on Hung). Every key is physics and stock-code
reasoning, **not measured on a FrED**. Lead's physics checks are in [LEDGER.md](LEDGER.md).

## 1. Verdict
| Hung's idea | Verdict |
|---|---|
| Test the tree against the models on faults outside the simulator | **Good, with changes.** On faults whose clue is in the log's numbers, the comparison is fair. Where the clue is something the operator said, the tree can't win by design, so those are scored as their own group and each is also run with the words removed. |
| About 20 questions | **Good with changes: 23 (+2).** 20 can only show a very large gap (about 45 points). Both seats called it underpowered. |
| Physics-informed answers | **Done where the code allows.** Seven drafted questions had numbers the machine can't produce, mostly because the spool motor runs its own feedback loop (`fred-device/spooler.py:119`). All were fixed or dropped. Four items rest on physics nobody has measured (cooling, winding, the Pi) and are marked medium. |

## 2. Agreed (both seats, or settled by the lead where noted)
1. **New faults covered:** supply sag (heater at 70% power), spool motor stalled, encoder counting half, heater stuck
   on, an unusual but healthy recipe, reel changes (empty reel, wider core, narrower core), camera drifting with
   daylight, frozen log, asked too soon after a spool step, stick used up, gap between sticks, Pi throttling, a
   different stick brand, feed not delivering (clog, jam, slipping gear), warm-up from cold, operator moved the
   setpoint and said so, melt leaking onto wires, fast recipe under-cooled, wobbling reel, fiber piling at one spot,
   desk fan on the block.
2. **Dropped:** failing heater cartridge (the fixed heat rule stops it first), cracked fan blade (tests spotting the
   word "buzz", not reasoning), wet stick (can't bubble below 100 °C; kept for a later set), thick fiber at the 50 rpm
   spool ceiling (the same picture as the simulator's spool slip).
3. **Words come only from the operator or the run sheet**, never a narrator who can see the machine.
4. **Scored in four groups, never one blended number:** tree-visible numbers (10), numbers in the log but outside the
   tree's 13 (3: frozen log, asked too soon, stick used up), harmless words (4: the numbers say healthy, the words are
   an oddity), deciding words (6). Plus: a high-confidence subset (19), and each deciding-words item also run with the
   words removed.
5. **Balance:** call 8, stay silent 8, adjust 4, stop 3. Always-call scores 35%. Letters 6/6/6/5.
6. **Spool speeds stay at 25 rpm or above** until Hung measures the motor's lowest working speed.
7. **Items a fixed rule covers move to a "rule-covered" row** if a rule is added: heater stuck on (nf-004) and
   spool stalled (nf-002).

## 3. Stop-rule gaps the council found (for Hung; not part of the test)
- **Frozen log:** the stop rules check each new log row, so if the logger stalls they go blind too. A "no fresh row
  for 5 s → stop" rule would close it.
- **Heater stuck on:** duty logged 0% while the reading climbs at the full-power rate. Today only the 130 °C limit
  catches it, about 33 s later. A "reading 10 °C over setpoint and rising with duty 0 → stop" rule would be faster.
- **Spool stalled:** motor at 100% PWM, encoder 0. No rule looks at the motors.

## 4. Phasing and risks
- **Now:** Hung answers section 5; then score the tree and the jarvis models (minutes).
- **Risks:** the key follows our own reasoning (Hung approves each; a teammate answering blind would help); words
  that hand over the answer (the word-stripped runs measure it); four medium items rest on unmeasured physics.
- **Later:** replace three scenarios with real, harmless logs (a desk fan, room lights, a stick running out) with
  someone at the machine.

## 5. Hung's choices (4 Dec 2026)
1. Spoken requests (nf-024, nf-025): **include** them. The set is 25 questions; always-call scores 8/25 = 32%.
2. Heater at 19% with the reading on setpoint (nf-001): **call**, not stop.
3. The three stop-rule gaps (section 3): **add all three** to `sim/safety_rules.py` (done: rules `stuck`, `stall`,
   `frozen`, with matching simulator faults and tests). Items they cover move to the rule-covered row: nf-002 (stall),
   nf-004 (heater stuck on), nf-010 (frozen log).
4. Answer keys: **Hung reads them first**; nothing is scored until he approves.
5. Stick length (nf-012 assumes 100 mm): open.

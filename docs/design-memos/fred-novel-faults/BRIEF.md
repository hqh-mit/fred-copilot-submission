# Council brief: FrED faults the decision tree was never built for (4 Dec 2026)

Seats: Fable and Neon. Luna is out (Codex usage limit until 16 Dec) and is not replaced.
Folder: `docs/design-memos/fred-novel-faults/`. Write only your own memo here. Change nothing else, start no servers,
touch no Pi. Plain words; name files and functions when you cite them.

## 1. The person's idea (Hung, 4 Dec 2026)
1. On the current 50-question FrED set, a small decision tree that reads only numbers ties the best language model
   (tree 46/50, Qwen3.5 27B 45/50). So on those questions a language model adds nothing a tree can't do. Any case for
   a model in tier 2 has to come from faults the tree was never built for.
2. "Use council to design and draft this": about 20 new multiple-choice questions on FrED faults **outside the
   simulator**, with an answer key Hung approves, to compare the tree with the models fairly.
3. The answers must be physics-informed where possible (his rule from the first answer-key council).

## 2. What exists (read these; every number here was checked against these files on 4 Dec)
- **The 50-question set and its key:** `/mnt/models/fred-llm/olmicro/data/fred_actions_v2.jsonl` (format: `id`,
  `fault`, `question`, `choices` (4), `answer` (letter), `why`); worked examples `fred_shots_v2.jsonl`. How the key was
  settled: `docs/design-memos/fred-answer-key/SYNTHESIS.md` (read section 5, Hung's 7 answers: healthy run → stay
  silent; slipping feed → call; setpoint moved by itself → call; fiber break → stop and call; one thermistor only).
- **The tree:** `/mnt/models/fred-llm/tree-baseline/`. `FEATURES.md` defines the only 13 numbers it can see
  (`d_ratio`, `spread`, `zero_frac`, `setpoint_c`, `set_minus_recipe`, `t1_minus_set`, `t2_minus_set`, `duty`,
  `feed_rpm`, `spool_set`, `spool_err`, `fan_pct`, `hand_ratio`). `read_questions.py` pulls them out of a question's
  text; text-only clues ("fiber stays soft", "new stick loaded", trends) are invisible to it on purpose. It was trained
  on simulated runs of the 10 simulator faults with the label rule in `FEATURES.md`. `COMPARISON.md` has the scores;
  on the 5 question types the simulator lacks it got 2/5, the 27B 3/5.
- **The simulator's faults** (`sim/fault_sim.py`, `FAULTS`): fan_blocked, heater_offset, feedstock, feed_slip,
  spool_slip, thermistor_bias, camera_scale, camera_dropout, ambient_shift, and since today thermistor_out and
  thermistor_open. A "new" fault is anything else.
- **Fixed stop rules run before any model** (`sim/safety_rules.py`, decided today in `docs/DECISIONS.md`): stop and
  call when the 5 s median reading moves more than 20 °C, reads below 5 °C or above 130 °C, or sits 25 °C below what a
  heat balance on the logged heater duty predicts for 30 s. Questions those rules already catch don't test the model.
- **Benchmark so far:** `docs/experiments/fred-llm-benchmark.md`. A chat-format run (model writes before answering,
  thinking off and on) is in progress on jarvis; results go to `/mnt/models/fred-llm/olmicro/results/chat/`.
- **Speeds on the 4 FrED Pis** (`~/.cache/fred-llm/q9b/RESULTS.md`, measured 3–4 Dec, thinking off): 9B reads a prompt
  at 2.4 tokens/s and writes at 2.1; 4B 4.5 and 3.6; Swift 27B (3.5-bit) writes 0.8–1.1 tokens/s. A model answer takes
  minutes; the tree takes under a millisecond.

**Machine facts (stock `fred-device` code and `sim/fault_sim.py`; check every number you write against these):**
- Preform: EVA glue stick, 7 mm. Fiber diameter at steady state = 7 mm × √(feed surface speed ÷ pull speed); feed
  gear 11 × 25/28 mm, spool 15.2 mm. 0.12 rpm feed with a 31 rpm spool gives 0.350 mm. Temperature is not in it.
- Heater: one thermistor (ADC channel 0), PID duty = error + 0.001·∫error − 0.05·d(reading)/dt (kp 1, ki 0.001,
  kd 0.05), so 1 °C of error ≈ 1% duty. Healthy duty at 95 °C ≈ 13% (fitted: 6.71 °C per % duty, time constant 842 s).
  No over-temperature cutoff. An open or shorted thermistor reads 0 °C, so the heater goes to 100%.
- Spool motor: duty = 2.538 × rpm − 51.3 (calibration.yaml), so 0% duty at about 20 rpm; it has an encoder.
  Feed: an open-loop stepper with no encoder.
- Fan: two 5015 blowers aimed at the fiber. Camera: reports 0 when it finds no fiber. EVA sets somewhere between 51 and
  83 °C (`docs/experiments/fan-cooling.md`).
- Actions (`ACTIONS`): spool_up/down ±2 rpm (15–50), feed_up/down ±0.01 rpm (0.08–0.20), fan_up/down ±10% (0–100),
  heater_up/down ±5 °C (80–115), hold_call (do nothing and call a person; the copilot goes quiet), stop (heater and both
  motors off, and call a person), and no_change (the copilot says nothing).

## 3. House rules (most at risk in **bold**)
- **Check every number you put in a question against the equations above** (the PID, the volume balance, the motor
  line), not only the direction of the effect. The last council shipped an impossible heater pair until someone worked
  the PID equation (lesson, 4 Dec).
- **Simulated data is not evidence.** These questions are reasoning, not measurements; say so in each `why`.
- **No answer leaks:** the question must not name the fault or use the action's words.
- **Hardware safety:** a question may never reward an action that runs the heater or motors into danger; where the
  stock code has no cutoff, stop is right.
- Hung's 7 answers stand (section 2). Don't re-argue them.

## 4. Settle, with reasons
1. **Which new faults?** List candidates that really happen on a FrED or a similar desktop extruder and are not in
   the simulator. Ideas to judge (good / bad / good with changes): nozzle clog or partial clog, the stick running out
   or a gap between sticks, a stick jammed or buckling in the feed, a wet or contaminated stick, a different glue stick
   brand (other melt behaviour), fiber wrapping the wrong way or crossing on the spool, spool winding piling up at one
   edge, the camera fogged or moved, camera exposure changing with room light, a loose feed gear set screw, the motor
   power supply sagging, the Pi throttling or the logger falling behind (stale rows), the fan blade cracked
   (vibration), a draft from an open door, heater cartridge failing (power drops at full duty), and any you think
   matter more.
2. **What may a question contain?** The tree sees only the 13 numbers; a model can also read words. On the real FrED
   the copilot gets the Pi log, the run sheet, an occasional caliper reading and, with voice mode, what the operator
   says. Decide which inputs are fair and realistic, and whether some questions should be numbers-only (so the tree
   and the model see the same thing) and some numbers-plus-words. Say how the comparison stays fair.
3. **Which of these reach the model at all?** Drop or flag any that the fixed stop rules (section 2) catch first.
4. **Answer key method:** for each question, the physics that fixes the answer and one line that checks every number.
   When the right answer depends on something we have not measured, the key is "call", and say why.
5. **Balance:** the mix of adjust / call / no_change / stop so that "always call" scores no more than about 40%, and
   so a model can't score well by always calling. Include healthy-but-unusual runs where the right answer is to stay
   silent.
6. **Size and statistics:** is 20 enough to show a difference between the tree and a model? Say what count of
   questions would let a paired comparison (McNemar, as in `COMPARISON.md`) show a real gap, and recommend a number.
7. **Draft the questions:** each seat drafts its own set in the exact JSON-lines format of `fred_actions_v2.jsonl`,
   ids `nf-001`…, each with a `why` that includes the number check. The council then agrees one merged set.
8. **Risks and phasing:** what could make this test unfair or useless (the key following our own reasoning, words
   that hand the model the answer, faults too rare to matter), and what to do about each.

## 5. Rounds
- **Round 1 (independent, ≤ ~1,500 words plus your draft questions):** `round1-<name>.md`. Answer 1–8, then your draft
  questions as JSON lines in a fenced block at the end (aim for 15–20).
- **Lead writes `LEDGER.md`** after each round: one row per point and per drafted question, each seat's position, and
  agreed / open / dropped. The lead checks the physics of every drafted question.
- **Round 2:** read the other memo and the ledger; agree by ID, give concerns with fixes, revise your questions.
- **Round 3 (≤ ~800 words):** fixed texts. Vote yes / amend (exact words) / no on each open item, plus the best
  argument against your own vote. Stop when nothing is open but stated options for Hung.

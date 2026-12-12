# Council brief: is the FrED fault-to-action answer key right? (4 Dec 2026)

Lead: Claude (Opus). Seats: Fable, Neon, Luna. Folder: `docs/design-memos/fred-answer-key/`.
User lens skipped on purpose: this reviews a test's answer key and does not change how the person works.

## 1. The person's request (Hung, 4 Dec 2026, own words condensed)
1. "I think I also need to read these tests to see what the right action should be, right?"
2. "Use /council to do this, especially make sure the answers are physics informed when possible."

## 2. What exists

**The test** (written 4 Dec 2026 by a helper model, from the simulator; only 4 of 50 spot-read by the lead):
- `/mnt/models/fred-llm/olmicro/data/fred_actions.md` — **read this first**: all 55 questions with the keyed answer
  and the writer's one-line reason. Same content as `fred_actions.jsonl` (50 test questions) and `fred_shots.jsonl`
  (5 worked examples shown before every test question).
- Use: small language models (Ai2 Olmicro 275M–2.7B base models; Qwen3.5 0.8B–27B at 4-bit) get the 5 examples,
  then one question, and must answer with a letter. The result tells us whether a small on-machine model (tier 2 of
  FrED Copilot) can pick the right bounded action. Each question must have **exactly one defensible answer**.
- 22 of 50 keyed answers are `hold_call`, so always answering hold_call scores 44%.

**The physics sources, in order of trust:**
- Real FrED: `fred-device/` (the stock code: `extruder.py`, `spooler.py`, `fan.py`, `fiber_camera.py`,
  `controller.py`, `calibration.yaml`), `docs/course/FrED_2025_User_Manual_rev20261011.txt` (mostly assembly; the
  preform is pushed by a stepper and gear into a heater block, fiber passes two fans, then a USB camera, then the
  spool on a 60 RPM DC motor), `docs/course/2.sFrED_Sensors_Instrumentation.txt`.
- Our simulator `sim/fault_sim.py`: `Plant` (line 27; each constant is tagged FIT = fitted to real FrED heater logs,
  STOCK = from fred-device, GUESS = placeholder), `FAULTS` (line 72), `ACTIONS` (line 114: step sizes, limits, waits;
  marked placeholders), `rules` (line 290: the tier-1 rule table), and the physics in `sim/README.md`: settled
  diameter = preform × sqrt(feed speed / pull speed) (volume balance); viscosity rises as the melt cools (Arrhenius);
  high melt pressure makes the feed slip; the fan sets the distance to freeze (Kase-Matsuo heat transfer); the camera
  sees the fiber after it travels from the neck.
- Earlier council on FrED failure modes: `docs/design-memos/failure-analysis/SYNTHESIS.md` (which failures are real,
  what the stock code does wrong, e.g. no over-temperature cutoff, the stock code reads 0 and turns the heater on
  when a thermistor shorts).
- General fiber-drawing and polymer-extrusion physics from your own knowledge is welcome, **tagged as such**.

**Lead's checks already done:**
- The volume balance in the simulator means pulling slower (`spool_down`) and feeding faster (`feed_up`) both thicken
  the fiber. The writer avoided offering both in one question.
- The action gate (`_apply`) refuses `heater_up/down` above 115 C or below 80 C, and spacing changes closer than the
  wait time. A question whose keyed action the gate would refuse is wrong.

## 3. House rules for the review
- **Physics first.** For every verdict, say whether it rests on the simulator (SIM), on real fiber-draw/extrusion
  physics (REAL), or both, and flag every place where the simulator's physics and real physics would disagree.
  Where they disagree, the key should follow REAL physics if the question's numbers make it decidable, otherwise the
  question should be amended so it is decidable, or dropped.
- Tag claims O (observed in a file, give the path and line), Q (the person said it), A (your assumption).
- Do not stand in for the person: if an answer depends on how Hung runs the machine (e.g. would he rather stop than
  call), mark it "ask Hung", don't decide it.
- Every change must be **exact replacement text** (question, the 4 choices, the keyed letter), keeping: one action
  per choice from `ACTIONS`, no fault names or hint words (slip, blocked, bias, offset, dropout) in the question,
  under about 90 words, plain sentences of readings an operator would see.
- Safety: a question where the safe answer is `stop` must not be keyed to anything else.
- Read-only everywhere except your own memo. No servers, no hardware, no Pis, no git.

## 4. Settle, with reasons
1. **Per question (all 55, including the 5 examples):** verdict *keep*, *amend* (with exact text), or *drop*, a
   physics reason in one or two lines, the SIM/REAL tag, and confidence (high / medium / low).
2. Which questions have **two defensible answers** among their choices? (The most likely failure.)
3. Which keyed answers are right in the simulator but **wrong or doubtful on a real FrED**?
4. Is the `hold_call` share (22 of 50) right, too high or too low? Which hold_call keys should be a real action,
   and which action keys should be hold_call?
5. Are the 5 worked examples correct and a fair spread? (They are shown before every question, so an error there
   misleads every answer.)
6. Coverage: anything important missing (e.g. a fault that only shows in one reading, a slow drift, a case where
   two faults look alike) that would make the test more physics-informed? Give at most 5 new questions as exact text.
7. For the person: which questions should Hung personally check (the 5–10 that most need someone who has run the
   machine)?

## 5. Rounds
- **Round 1, independent, in parallel:** `round1-<fable|neon|luna>.md`, at most about 3,000 words. Start with one
  table row per question ID: `ID | verdict | tag | confidence | reason`. Put exact amended texts below the table.
  Then answer questions 2–7 briefly.
- After each round the lead writes `LEDGER.md`: every ID where the seats disagree or anyone proposed a change,
  with **one fixed proposed text** per open ID.
- **Round 2 onward:** vote on each open ID's fixed text: *accept* or *amend with exact words*, plus the best argument
  against your own vote. Only open IDs are sent back. Stop when nothing is open, or after round 4.

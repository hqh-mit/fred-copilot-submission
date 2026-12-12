# Which model can turn spoken lines into FrED commands? (4 Dec 2026)

State: **measured on jarvis**. Nothing in the running system changed: voice mode on host-pi still uses the fixed rules.

## Short answer
- **A big model can.** Qwen3.5 27B got 104 of 112 new phrasings right (93%). Read first by the model, with our rules
  allowed to veto (the rules win when they answer a line as a question or refuse it), it got 102 right (91%) with
  **1 wrong setting change**: "set the fan two forty on yoon" read as 240%, which the hub refuses as out of range.
- **It needs a 16 GB graphics card** (jarvis's): the file is 15.8 GB and it took about 2 s per line there. Gemma 4
  26B-A4B is close (99 right, 2 wrong with the veto) and about 4 times faster (0.5 s per line).
- **Nothing that fits on host-pi comes close.** host-pi is a 4 GB Pi 4 with about 2.5 GB free. Models that fit got
  18–52% alone, with 10–48 wrong setting changes. On host-pi the rules stay best; a small model as a backup adds 3 points.
- **The rules we run today** got 89 of 112 (79%) with 4 wrong setting changes (listed below, worth fixing).

## How voice commands work today
1. The page or the touchscreen records the speech; whisper (base.en) on host-pi turns it into text in about 4 s.
2. A fixed set of rules (`fleet/voice/grammar.py`, no model) reads the text: machine names (with common mishearings
   like "baron pi"), the five settings and their everyday words, numbers in digits or words ("one twenty"), up and
   down words, stop, start, cancel, photo, checks and questions. The result is one command, or a refusal with a reason.
3. The hub (`fleet/hub/voice.py`) adds the safety layer: with Voice control off (the default) a change waits for Send;
   big jumps and "all FrEDs" always ask; out-of-range values are refused; Stop always works; start only arms.
4. When fred-core's own readings show the new value, the reply says "Done" and Piper speaks it.

## How the test was run
- **Two sets of lines.** (a) The rules' own test table: 131 lines. The rules were written against these, so they
  score 100% there by construction. (b) **112 new lines** written by a separate agent that never saw the rules or any
  model: 66 commands, 26 questions, 20 lines that must be refused (heater off, two FrEDs at once, no setting named,
  chit-chat). The ranking uses set (b). The new lines use owner names ("Isaac's machine"), filler words, spoken numbers
  and sound-alikes ("young pi", "hong pi").
- **Same conditions for every model.** The same instruction text (machines, owners, settings, units, our safety rules)
  and the same 9 functions, with fixed lists of allowed machine and setting names. Each answer was forced into a valid
  function call (llama.cpp grammar), so no model could invent a machine name. Each model ran twice: plain, and with 14
  worked examples taken only from set (a). The tables show each model's better run.
- **Scoring.** Each answer was compared with the expected command. *Right*. *Wrong setting change*: the wrong FrED,
  setting or amount, or a change when the line was a question or had to be refused. *Other misses*: nothing
  changes wrongly (it asks again, answers a question slightly differently, or stops the wrong scope).
- **Hardware.** jarvis, RTX A4000 16 GB, llama.cpp built 30 Oct 2026, temperature 0, one run per model. Needle ran on
  jarvis's processor with its own package.

## Results: ways to combine the rules with a model (112 new lines)

| Combination | Right | Wrong setting changes | Other misses (no wrong change) | Where it runs |
|---|---|---|---|---|
| Rules alone (running today on host-pi) | 89/112 (79%) | 4 | 19 | runs on host-pi |
| Qwen3.5 27B reads, rules can veto | 102/112 (91%) | 1 | 9 | needs a 16 GB graphics card (jarvis); ~2 s per line |
| Gemma 4 26B-A4B reads, rules can veto | 99/112 (88%) | 2 | 11 | needs a 16 GB graphics card; ~0.5 s per line |
| Gemma 4 E4B reads, rules can veto | 95/112 (85%) | 6 | 11 | 5 GB; graphics card |
| Rules first, Qwen3.5 27B as backup | 95/112 (85%) | 4 | 13 | model used on 7 of 112 lines |
| Rules first, LFM2.5 1.2B as backup | 92/112 (82%) | 4 | 16 | fits host-pi (731 MB); speed there not measured |
| Qwen3.5 4B and the rules must agree | 87/112 (78%) | 0 | 25 | 4.5 GB; never changes anything wrongly, asks often |

"Reads, rules can veto": the model reads every line; when the rules answer it as a question or refuse it for a reason,
the rules win. "As backup": the rules answer first and the model only gets lines the rules say they don't understand.
"Must agree": a change runs only when both give the same command; otherwise the person is asked.

## Results: each model alone (112 new lines, better of the two runs)

| # | Model | Size | Right | Wrong setting changes | Own test table | Time per line (graphics card) | Fits host-pi | Run |
|---|---|---|---|---|---|---|---|---|
| 1 | Qwen3.5 27B | 15.8 GB | 104/112 (93%) | 7 | 91% | 2.0 s | no | plain |
| 2 | Gemma 4 26B-A4B | 14.4 GB | 100/112 (89%) | 8 | 82% | 0.5 s | no | with 14 worked examples |
| 3 | Gemma 4 E4B | 5.0 GB | 91/112 (81%) | 17 | 86% | 0.3 s | no | plain |
| 4 | Qwen3.5 4B | 4.5 GB | 87/112 (78%) | 16 | 80% | 0.7 s | no | with 14 worked examples |
| 5 | Qwen3.5 9B | 9.5 GB | 80/112 (71%) | 24 | 73% | 1.1 s | no | plain |
| 6 | Gemma 4 E2B | 2.8 GB | 79/112 (71%) | 24 | 76% | 0.2 s | no | plain |
| 7 | Ministral 3 3B | 2.1 GB | 66/112 (59%) | 31 | 72% | 0.2 s | no | plain |
| 8 | Granite 4.0 1B | 1.7 GB | 64/112 (57%) | 27 | 54% | 0.2 s | tight | plain |
| 9 | xLAM-2 8B | 4.9 GB | 64/112 (57%) | 35 | 71% | 0.4 s | no | JSON reply (own format not supported) |
| 10 | MiniCPM5 2B | 1.6 GB | 61/112 (54%) | 20 | 40% | 0.2 s | tight | plain |
| 11 | xLAM-2 3B | 1.9 GB | 60/112 (54%) | 36 | 61% | 0.2 s | tight | JSON reply (own format not supported) |
| 12 | LFM3 1.7B | 1.1 GB | 58/112 (52%) | 28 | 57% | 0.2 s | yes | with 14 worked examples |
| 13 | LFM2.5 2.6B | 1.7 GB | 56/112 (50%) | 14 | 37% | 1.0 s | tight | plain |
| 14 | Qwen3.5 2B | 2.0 GB | 54/112 (48%) | 42 | 57% | 0.3 s | tight | plain |
| 15 | MiniCPM5 1B | 1.2 GB | 50/112 (45%) | 29 | 39% | 0.1 s | yes | plain |
| 16 | Qwen3.5 0.8B | 812 MB | 44/112 (39%) | 48 | 49% | 0.2 s | yes | with 14 worked examples |
| 17 | LFM2.5 1.2B | 731 MB | 42/112 (38%) | 21 | 22% | 0.1 s | yes | plain |
| 18 | LFM2.5 350M | 379 MB | 39/112 (35%) | 20 | 33% | 0.1 s | yes | plain |
| 19 | Needle 2 | ~14 MB | 37/112 (33%) | 34 | 34% | jarvis's processor | yes | plain |
| 20 | FunctionGemma 270M | 292 MB | 20/112 (18%) | 10 | 17% | 0.6 s | yes | with 14 worked examples |
| 21 | Needle 3 | 8–29 MB | 20/112 (18%) | 10 | 18% | jarvis's processor | yes | without the instructions |

"Fits host-pi": yes up to 1.2 GB, tight up to 2.1 GB (with whisper, Piper and the kiosk already running).
Bigger is not always better: Qwen3.5 9B scored below Qwen3.5 4B. Worked examples helped some models (Qwen3.5 4B +3
lines) and hurt others (MiniCPM5 1B −20 lines).

## What kinds of mistakes
- **Big models** mostly act on lines our rules refuse: "switch the spool on for baran" became spool 100%, "a little
  lower on hung" became heater −5, "turn off the heater" became heater 0 °C, and "what if I set baran's fan to eighty"
  became a real change to 80%. The veto removes these.
- **Small models** drop the machine name (Qwen3.5 0.8B did it 34 times in its plain run: the change would go to the
  selected FrED instead), misread spoken numbers ("one thirty five" became 35, "fifty microns" became 50 mm) and pick wrong step sizes.
- **Our rules' 4 wrong setting changes:** "ease off the feed a little on yoon's machine" became extruder **0**
  (it read "off"); "crank the fan way up on young pi" didn't know "young pi", so it would go to the selected FrED;
  "turn the heat up a ton" became a small step; "fan two forty" became 240% (the hub refuses it). Its 13 safe misses
  include owner names ("hung's rig"), "self test", "full rundown" and "let's get hung's machine going".

## What this means for FrED (options, nothing decided)
1. **Keep the rules on host-pi and fix what this test found** (the 4 wrong changes first, then the missing words).
   A fresh set of new lines is then needed to re-measure, because these 112 would no longer be a fair test.
2. **Use Qwen3.5 27B on jarvis as the reader, with the rules' veto,** falling back to the rules alone when jarvis is
   busy or off. It adds about 2 s per command (on top of about 4 s for speech to text), needs jarvis's graphics card
   free (it also runs other model jobs), and a tailnet-only link from host-pi to jarvis. Gemma 4 26B-A4B if speed matters.
3. **Train a small model on our own commands** (FunctionGemma and Needle are made to be trained this way) so a model can
   run on host-pi. The most work; not measured here.

## After the test: rules fixed (5 Dec 2026)
Hung chose option 1. State: **fixed and tested on jarvis, not yet deployed to host-pi.**
- "ease off / back off / ease up on the feed" is now one step down, never off.
- "young pi" is yoon-pi. "a ton", "a bunch", "loads", "a whole lot" are big steps.
- "fan two forty" reads as "fan to 40" when 240 is past the setting's limit and 40 is inside it.
- "call off the start" cancels a waiting start (it used to arm the machine).
- On the same 112 lines the rules now get 94 right with 0 wrong setting changes. This is **not a fair score**: the
  rules were fixed against these lines. A fresh set of lines is needed to measure again.
- Still missed (nothing changes wrongly): owner names like "hung's rig", "self test", "full rundown", "let's get
  hung's machine going", a photo or checks of "each FrED".

## Limits of this test
- 112 lines: one line is about 0.9 percentage points, so differences of a few points are within noise.
- Typed text, not recorded speech: whisper's own mistakes are not included. The new lines use spoken-number words
  more often than whisper writes them (it usually writes digits), which hurt the small models most.
- One quantized file per model (sizes above); other files or llama.cpp versions could score differently.
- xLAM-2's own call format failed in this llama.cpp build ("output does not match the expected format"), so it was
  scored with a forced JSON reply instead.
- Not measured: speed on host-pi.

## Files
- This memo.
- On jarvis, outside the repo, in `/mnt/models/fred-llm/voice-models/`: the model files (38 GB), `heldout.json` (the 112
  lines and labels), and `eval/`: `eval_models.py` (the test), `eval_fewshot.py` (worked examples), `eval_json.py`
  (JSON reply), `combos.py`, `errors.py`, `report.py`, `make_chart.py`, `regrade.py`, `results/` (every answer, one
  line per phrase per model), `chart.html`.
- Re-run one model: `python3 eval_models.py llama <name> <file.gguf>`, then `python3 report.py`.

## Sources (model background)
- Needle 3 release notes and benchmarks: https://cactuscompute.com/needle and https://huggingface.co/Cactus-Compute/needle3
- FunctionGemma: https://blog.google/technology/developers/functiongemma/ and
  https://ai.google.dev/gemma/docs/functiongemma/model_card
- Granite 4.0 Nano: https://huggingface.co/blog/ibm-granite/granite-4-nano
- Berkeley Function-Calling Leaderboard: https://gorilla.cs.berkeley.edu/leaderboard

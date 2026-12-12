# Learning log, follow-up round F1: Fable

Tags: **O** observed, **Q** Hung's words, **A** assumed. Six columns are settled (Q 4 Dec ~13:00). Nothing built.

## 1. Six columns, properly

**The change that makes them work: the number leads the card.** A 222 px column holds about 30 characters (O, BRIEF
6a), so the number can't sit at the right edge of the title. Put it on the card's first line, at the left: the eye
runs down the left edge of each column instead.

```
 12 of 16 report picks kept · 139 findings · 13 open · synced 2 h ago
 [All][Report 16][Changed today][Open][Flagged]  [processors][function calling][headless][voice][ui]  [search…]
┌MODELS───────────┐┌PI CLUSTER───────┐┌PROCESSORS, HEAT─┐┌FRED AND SAFETY──┐┌VOICE AND UI─────┐┌PIS AND METHOD───┐
│17 · 2 open      ││20 · 1 open      ││23 · 2 open      ││31 · 3 open      ││14               ││34 · 1 open      │
│● 46 of 50  Simul.││○ 2.32 tokens/s Pi││○ 8–9%        Pi ││○ 0 °C  Simulated││● 91%     jarvis ││○ Trap        Pi │
│Decision tree on ││Qwen 9B on 4 Pis,││Speed lost to    ││What a shorted   ││Voice commands,  ││Wired switch     │
│the FrED actions ││best: 3 cores ↺4 ││heat          ↺1 ││thermistor reads ││27B + rules veto ││gives no address │
│─────────────────││─────────────────││─────────────────││─────────────────││─────────────────││─────────────────│
│  … 5 more cards ││                 ││                 ││                 ││                 ││                 │
│ [11 more]       ││ [14 more]       ││ [17 more]       ││ [25 more]       ││ [8 more]        ││ [28 more]       │
└─────────────────┘└─────────────────┘└─────────────────┘└─────────────────┘└─────────────────┘└─────────────────┘
```
("Simulated" is written in full on the page; shortened here only to fit the sketch.)

- **Names** (all under 17 letters, count on its own second line, so none is cut): Models · Pi cluster · Processors,
  heat · FrED and safety · Voice and UI · Pis and method.
- **Card, three lines, 79 px** (as measured, O): line 1 = mark lamp (hollow unchecked, filled kept, amber flagged) ·
  number and unit, bold · where measured, right. Lines 2–3 = title, at most 40 characters · ↺N at the end.
- **Which six:** up to 3 pinned (steady from day to day), then 1 open question, then the newest changes. About 5 a
  day arrive per column (O, 6a), so without pins the whole column would change daily.
- **Expanded view:** unchanged, full width above the board.
- **Widths:** six columns from 1340 px, and on the 2560 monitor (261 px, same text per line, O). 900–1340 px: three
  columns, two rows. Under 900 px: one column, group names as buttons.
- **No longer fits:** one-line rows, the right-edge number, the 35-character title limit.

## 2. The learning line

The **title names what was measured or asked; the number is the answer.** The title never repeats the number.
With no number, the slot holds one fixed word by kind: **Decided · Trap · Dead end · Open**. No made-up numbers.

| Before (mockup, O) | After: line 1 / title |
|---|---|
| Heat costs only 8–9% of speed · 8–9% | 8–9% · Pi / Speed lost to heat |
| 9B on 4 Pis: 3 cores beat 4 · 2.32 tokens/s | 2.32 tokens/s · Pi / Qwen 9B on 4 Pis, best: 3 cores |
| Agent leaked a file per thermistor read · full in 1.5 h | 1.5 h · Pi / Agent file leak: time until it fails |
| Tiny 'smart' models: no chance · dead end | Dead end · Simulated / Pi-sized models choosing FrED actions |
| The switch gives no addresses · (blank) | Trap · Pi / Wired switch gives no addresses |
| Voice changes are off by default · decided | Decided · 4 Dec / Voice control starts switched off |

## 3. Capture without prompting (Q 4 Dec ~12:45)

AGENTS.md rule:
```
## Learning log (every model)
- If this turn measured, decided, corrected or ruled out something about FrED, record it before you reply, with
  `python3 ~/fred-learnings/tools/learnings/log.py`: run `find "<words>"` first; if a finding matches, `add-version
  L-<nnn>`; otherwise `new`. Never change an earlier number in place.
- At most 3 findings a turn. Status lines, plans and to-dos are not findings.
- Title: 40 characters at most, naming what was measured. Value: a number with its unit, or empty.
- The tool runs the lint. If it refuses, fix the line; never weaken the lint. Never call Keep, Flag or Pin.
- End your reply with "Learning log: L-<nnn> added", "… updated", or "Learning log: nothing new".
```
- The last line lets Hung see it happen, and a missing line is the sign a session skipped the rule.
- **Lint** (`tools/learnings/lint.py`, at write time): title ≤ 40, claim ≤ 90; value is a number, range or "N of M"
  with a unit from `units.toml`, else empty; a `measured` finding names an evidence file that exists; the title holds
  none of the value's digits; a list of banned short forms ("tok/s", "w/"); plus the agreed privacy and duplicate checks.
- **Reaching every model:** one tool at one fixed path, so the rule works from any of the 13 checkouts (O, C14).
  Neon and Luna read only AGENTS.md, so the lead also puts the rule in every brief until each branch has it.
- **A bad line** that passes the lint: Hung presses Flag; flagged findings leave the first six.
- **Review load:** Keep only the report picks (16 today), not 30 a day. The header counts "12 of 16 report picks
  kept". Everything else stays marked unchecked, honestly.

## 4. Implementation changes (SYNTHESIS §2 otherwise stands)

- **B:** `learnings.css` six equal columns; `card()` in `learnings-tab.js` with the format above; `pickSix()`.
- **D:** `log.py` (`find`, `new`, `add-version`) replaces `new_finding.py`; `units.toml`; `tools/learnings/test_lint.py`.
- **A, C1, C2:** unchanged; seeders use the new title rule.
- **Cut to phase 2:** chart frames (evidence rows and paths stay), the view log, the 15-minute timer.

## 5. Verdict: good with changes

Smallest version worth building before 9 Dec: **phase 1a alone** (files, lint, `log.py`, seed, the rule, the report
pack). It gives the report its traceable numbers with no page at all. The tab (1b, cut as above) follows only if
it doesn't take machines or Hung's hours from the experiments (AGENTS.md: experiments first).

## Open points

1. Option A: number-first cards. Option B: title-first, as in the mockup. I recommend A.
2. Option A: Keep only report picks. Option B: Keep everything. I recommend A.
3. Option A: wait for each branch to pick up the rule. Option B: the lead also adds it to every brief now. I recommend B.
4. Option A: build 1b before 9 Dec without charts. Option B: with charts. I recommend A.

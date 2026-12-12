# Learning log tab: round 1, Fable

Tags: **O** observed (source named), **Q** Hung's words (dated), **A** assumed. Design only; nothing built or run.

**The one idea:** the unit is a **finding** (one question, one current answer) that carries its own **history** of
earlier answers. A correction is a new version inside the same finding, never a new entry. The compact view shows
only the latest version, so an old number cannot appear as current.

## (a) Verdicts on Hung's ideas

| # | Idea | Verdict | Reason |
|---|---|---|---|
| 1 | A tab | Good | Only TEAM.md and TODO.md reach the hub today (O, `deploy_fleet.sh` `copy_code`); the tab pattern is cheap (O, `team-tab.js`, 84 lines). |
| 2 | Logs learnings across threads | Good with changes | Not a log of events. 28 of 139 survey items are corrections in 42 chains (O, BRIEF 2f); a dated list would show each wrong number again. Findings with history instead. |
| 3 | Results and visualizations | Good with changes | Charts as plain SVG pictures (C1). The 7 chart pages can't be embedded (C2); they open in a new browser tab through a locked-down route (C3), later. |
| 4 | Compact and expandable | Good | Two-line card; one full-width panel when opened. |
| 5 | Learning-log point of view | Good | The history ("believed → true, who noticed, why") is the learning. Hung's questions set off many corrections (O, both surveys). |
| 6 | A column per subsystem | Good with changes | 15 subsystems run from 1 to 20 entries and 8 columns leave ~25 characters a line (O, C5). Six columns; the rest become filter buttons. |
| 7 | Council designs it | Good | With Luna's seat empty, the lead should check load-bearing claims harder. |

## (b) Answers to questions 2–9

**2. What counts.** A finding is a claim that changed what we believe or do, with evidence another person can check.
Test: would the report or the next experiment differ without it? Not findings: status, plans, run logs, to-dos.
Kinds: measured · decision · gotcha · dead end · open question. "Correction" is a version, not a kind.
Fields: `id` (L-031), `title`, `column`, `tags`, `kind`, `claim` (≤ 90 characters), `value`, `unit` (from a fixed
list, with basis, e.g. "tokens/s, wall clock": units drift, O survey), `method` (FrED / Pi / jarvis / Sim / Calc /
Est / Web), `date`, `state` (proposed, built, tested on jarvis, deployed), `status` (current / open / disputed / dead
end), `evidence[]` (label, where: repo, hub copy or jarvis only, path, checksum), `thread` (title and date),
`noticed_by`, `written_by` (model), `report` (rationale / evidence / data), and `history[]` (date, value, method,
source, why it changed).

**3. Layout.** Six columns of ~14rem (222 px at 1440, O C5). A subsystem gets a column only with 8 or more findings;
below that it is a tag. Counts from BRIEF 2f (splits of "cooling" are A):

| Column | Made of | ~Entries |
|---|---|---|
| Models | benchmarking 10, function calling 6, tier-2 tree 1 | 17 |
| Model on the Pis | distributed model 20 | 20 |
| Pi CPU, GPU, heat | CPU 7, GPU 9, Pi cooling ~7 | 23 |
| FrED machine and safety | wiring 12, simulator and failure analysis 12, fiber cooling ~5, fred-core 2 | 31 |
| Voice and site | voice 6, hub and UI 8 | 14 |
| Pis, network, how we work | access 20, process 13, jarvis 1 | 34 |

Every name Hung gave (processors, function, headless, voice, ui) is a tag button. A cross-cutting finding lives in
one column and lists "also: …". A column shows pinned findings, then the newest changes, 7 cards, then "N more";
its top line gives the count and the open count. Under 1100 px and on a phone: one column, column names as buttons.
Touchscreen: not in phase 1 (`kiosk.html` is a separate page, O). Expanded view: one full-width panel above the
board, one at a time (a chart needs the width); the address ends `#learn/L-031` so an entry can be cited.

**4. Sources and upkeep.** (i) One seed harvest from the two surveys, which already hold 139 checked items.
(ii) A new AGENTS.md rule: a thread that produces or corrects a result updates the finding file in the same turn
(threads already write notebooks unasked, O). (iii) A daily sweep lists result files changed with no finding touched.
Model-written entries show at once, marked **Unchecked**; Hung's **Keep** press is stored on the hub against the
entry's checksum, so a later edit shows **Changed** until kept again. Guard: `tools/learnings_lint.py` fails when
two current findings share a `title` key.

**5. Evidence and charts.** Files up to 200 KB are copied beside the finding and linked; larger ones show the
jarvis path as text with a "jarvis only" chip, never a dead link. Threads show title and date only.
`tools/learn_chart.py` draws an SVG from the named data file with its own colours; the page shows it with `<img>`
(C1). Cost: no hover values, so the data table sits under it. Phase 2:
"Open full chart" serves the six self-contained pages with the C3 policy. Trap: `Handler.send` always adds the hub
policy, and a second policy header only tightens (A, browser rule), so `send` needs a replace option (O, `hub.py`).

**6. Jarvis to host-pi.** Master copy: `docs/learnings/L-*.md` in the repo, one file per finding (many sessions edit
at once; one big file would collide): a short settings header read with `tomllib`, then a markdown body. A new
`deploy/deploy_fleet.sh learn` step copies only that folder, without a restart, and writes `index.json` (built time,
count, lint result). The header reads "139 findings · synced 12:40"; over 24 h it shows **Stale**; a failed lint
copies nothing.

**7. Privacy.** Everyone on the tailnet reads; only admin presses Keep and Pin. The lint refuses addresses, emails,
tailnet host names, key-like text and GPQA question text. Nothing Hung-only is proposed. O: today's Team tab already shows a Tailscale address and the tailnet host name from
`docs/TODO.md` (`today-team-1440.png`, "Remote view" rows), against the house rule.

**8. The report.** A **Report** filter shows pinned findings (the surveys name 16 candidates). "Copy for report"
copies claim, number, method and id. `tools/learn_report_pack.py` lists pinned findings with their data files (the
data to hand in). `written_by` and Keep give the AI-use disclosure its counts.

**9. Phasing.** The files are the valuable half; they serve the report even if the tab slips.
- Before 9 Dec, phase 0 (lead): format, 3 sample findings, lint. Phase 1 (three builders at once):
  A `fleet/hub/learn.py` (`load_findings`, `learn_payload`, file route), routes in `hub.py`, `fleet/tests/test_learn.py`;
  B `fleet/hub/static/learn-tab.js`, `learn.css`, one `TABS` line in `app.js`;
  C the seed files, `tools/learn_chart.py`, the `learn` deploy step, the AGENTS.md rule.
- After: Keep marks, chart pages, sweep, kiosk card.
- Risks: goes stale; a correction filed as a new finding; a private detail reaching GitHub.
- Prediction: by 8 Dec at least 10 numbers in the 4-page summary carry an L-id, and the hub's `audit` table holds
  at least 15 `learn-open` rows from Hung (a new row written when an entry is opened; no such log today, O).

## (c) Sketches

```
FrED Copilot  5 of 5 online                                                              Hung · admin  [STOP ALL]
 Fleet  Control  FrED  Team [Learnings]
 [All 139] [Report 16] [Changed this week] [Open 13] [Unchecked 131]  tags: [processors][function][headless][ui]
 [ search findings…            ]                                   139 findings · synced 12:40 from jarvis
┌MODELS 17 ·2 open──┐┌MODEL ON PIS 20───┐┌PI CPU GPU HEAT 23┐┌FRED + SAFETY 31──┐┌VOICE + SITE 14───┐┌PIS, HOW WE WORK 34┐
│Tier 2: tree beats ││9B speed, 3       ││Weights read per  ││Shorted thermistor││Commands: 27B +   ││eduroam drops      │
│every Pi-size model││threads           ││word, per Pi      ││reads 0 °C: heater││rules veto        ││packets > ~1,200 B │
│46/50  Sim  4 Dec ↺1││2.33 tok/s Pi  ↺5 ││1.12 GB  Pi   ↺1  ││full on  Sim      ││91%  jarvis       ││Pi  3 Dec          │
│───────────────────││──────────────────││──────────────────││──────────────────││──────────────────││───────────────────│
│9B, 4-bit vs 8-bit ││27B at 3.5 bits   ││Heat costs compute││Spool buildup     ││Speech on host-pi ││4 builders at once │
│GPQA               ││1.13 tok/s Pi  ↺2 ││8–9%  Pi      ↺1  ││thins fiber       ││4.0 s to text     ││33 min         ↺3  │
│71.7 / 74.2%  Pi   ││──────────────────││──────────────────││3–8% / 5 min  Sim ││Pi            ↺1  ││───────────────────│
│ [15 more]         ││ [18 more]        ││GPU maths vs CPU  ││ [29 more]        ││ [12 more]        ││Heater pin after   │
└───────────────────┘└──────────────────┘│~15× slower  Pi   │└──────────────────┘└──────────────────┘│crash  DISPUTED    │
                                         └──────────────────┘                                        └───────────────────┘
 [Talk] [Pick FrED] [Type a command or question                ] [Send]            Voice control: Off   (voice bar)
```
↺5 = corrected five times. Method words are plain text; colour is kept for Unchecked, Changed, Disputed and Stale.

```
┌ L-031 · MODEL ON PIS · measured · UNCHECKED ─────────────────────────── [Keep] [Pin for report] [Copy] [Close] ┐
│ Qwen3.5 9B on 4 Pis is fastest at 3 threads: 2.33 tokens/s (wall clock) · Pi · 4 Dec · deployed               │
│ HOW IT CHANGED                                                    ┌ chart: words over time (SVG picture) ┐     │
│  3 Dec 20:23  ~1.5 words/s      Est   model table                 │                                      │     │
│  3 Dec 22:23  1.77–2.12 tok/s   Pi    first runs                  │                                      │     │
│  4 Dec 06:41  2.54 at 4 cores   Pi    clock test (dllama timer)   └ data: clock-20261204 run CSVs ───────┘     │
│  4 Dec 10:44  2.05 → 3 cores win Pi   timer missed 30–110 ms per token                                          │
│  Noticed by: Hung, 10:17, "but the table says 3 cores at 1500 wrote the most words?" (Q)                        │
│ EVIDENCE  q9b/RESULTS.md (hub copy) · clock results.md (hub copy) · cpu/NOTEBOOK.md (jarvis only)               │
│ THREAD    Pi 4 CPU cores and memory, 3–4 Dec · written by Claude                                                │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## (d) Automation table

| Step | Kind | Mode | Cost if wrong | Undo | Silent failure noticed by | Tier |
|---|---|---|---|---|---|---|
| Seed 139 findings from the surveys | gather | automate, once | wrong number on screen | delete the file | count in `index.json` against 139 | ask first |
| Thread updates its finding | gather | automate | missed or duplicate | edit the file | sweep list | silent, shows Unchecked |
| Daily sweep: results with no finding | analyse | assist | list ignored | none needed | header "sweep 09:00"; "Sweep failed" chip; pause: delete the T3 scheduled task | tell after |
| Add a correction as a new version | decide | assist | old or wrong number as current | history keeps every version | **Changed** chip until Keep | tell after |
| Lint for private details | analyse | automate, fails closed | a secret on GitHub (hard to undo) | remove, rotate | lint line in `index.json`; test in `fleet/tests` | silent |
| Draw SVG charts | analyse | automate | wrong plot | redraw | panel shows the data file and its date | silent |
| Copy to host-pi | act | manual now; automate with Hung's standing OK | stale page | previous folder kept | "synced" time, **Stale** chip; pause: a `PAUSED` file in the folder | ask first, then tell after |
| Keep, Pin for report | decide | manual | — | press again | — | Hung only |
| Commit and push | act | manual | — | — | — | ask first, always |
| Write into the Google Doc | act | — | — | — | — | never |

## (e) Source of truth

| On screen | Comes from |
|---|---|
| Number, unit, method, date | latest `history` version in `docs/learnings/L-*.md` |
| ↺N and the history rows | that file's `history` list |
| Evidence rows | `evidence[]`; the checksum is compared with the copied file |
| Chart | SVG drawn from the data file named under it |
| Unchecked, Kept, Changed | hub SQLite table `learn_marks` (id, checksum, who, when) |
| Counts per column and filter | counted by `learn_payload` from the files served |
| "synced 12:40", lint result | `index.json`, written by the `learn` deploy step on jarvis |
| Stale | hub clock minus that time |
| Disputed, Open | `status` field |

## (f) What it removes (LENS section 5)

| Before | After |
|---|---|
| Steps 1–3: remember the thread, find it, ask a model | type in the search box |
| Step 4: open a report file and a chart page | open the card: number, chart, files |
| Step 5: check for a later correction (usually skipped) | removed: the history is in the entry |
| Step 6: copy a number with a path teammates can't open | Copy for report, with an L-id |
| Step 7: a teammate asks Hung | the tab, or the folder on GitHub |

Seven steps become three; eight kinds of place to look become one. Cost: a ninth place to write unless threads
keep it up; the other copies stay (A).

## (g) Three likeliest ways Hung stops using it

1. **It goes stale after the seed.** Signal: `index.json` built time over 24 h old while
   `find /mnt/models/fred-llm -newermt` lists new result files.
2. **He catches one old number shown as current.** Signal: a version added with `noticed_by` "Hung, on the page",
   then no `learn-open` rows in `audit` afterwards.
3. **Asking a thread stays quicker.** Signal: no `learn-open` rows for 48 h while the report draft cites file paths,
   not L-ids.

## (h) Open points

1. Option A: six-column board. Option B: one full-width list grouped by subsystem. I recommend A, with B's list under 1100 px.
2. Option A: master copy in the repo (teammates read it on GitHub; they still can't open the site, O fleet survey
   thread 8). Option B: on the models drive, never on GitHub. I recommend A; cost: the lint must hold.
3. Option A: unchecked entries show at once, marked. Option B: hidden until Hung keeps them. I recommend A; B makes
   Hung the bottleneck for 139 entries.
4. Option A: copy to host-pi only when asked. Option B: Hung gives a standing OK for hourly copies of this one
   folder, no restart. I recommend B; staleness is the top risk.
5. Option A: files and tab before 9 Dec. Option B: files and report pack only, tab after. I recommend A, files first.
6. Option A: clean the addresses out of `docs/TODO.md` now. Option B: leave it. I recommend A.

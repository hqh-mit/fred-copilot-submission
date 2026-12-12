# Brief: a learning log tab for the FrED Copilot site

Council run of 4 Dec 2026, lead Claude Opus 5.5. Seats: **Fable** (Claude Fable 5.2) and **Neon** (Gemini 4 Neon).
**Luna is out:** her provider reports a usage limit until 16 Dec 2026 (it failed four times on 4 Dec), so the seat is
skipped, not replaced. Design only: nothing is built, deployed, committed or pushed in this run.

Tags everywhere: **O** observed (name the file, command or screenshot), **Q** quoted from Hung (with the date),
**A** assumed. Never speak for Hung; predict as an expert ("the likeliest ways this fails, and the log line that would
show it"). Plain words: Hung is an engineer, not a software developer.

## 1. The person's ideas (Hung, 4 Dec 2026, about 11:43; his words, numbered)
> "I want a tab on the ui that logs our learnings from everything that I am doing and we are doing across the threads
> along with experimental results and visualizations in a compact and expandable way. have /council designing it and
> think about it from a learning log point of view and maybe have separate columns for each major subsystem
> innovation that we are working on, anything from model benchmarking to processors, to function, headless, voice,
> ui, etc."

1. A new **tab** on the FrED Copilot site.
2. It logs **our learnings** from everything Hung does and the team does, **across the threads**.
3. With **experimental results and visualizations**.
4. **Compact and expandable.**
5. Designed from a **learning log** point of view.
6. Maybe **separate columns for each major subsystem**: "model benchmarking, processors, function [calling],
   headless [fred-core], voice, ui, etc."
7. Designed by the council (this run).

**User lens (read [LENS.md](LENS.md) first; summary here).**
- *Job:* when Hung or a teammate needs to know what the project has learned about a part, one calm place gives the
  current answer, its number and its evidence, so they can act on it and use it in the 9 Dec report without file
  hunting ("I don't want to go file hunting for this stuff", Q 28 Nov 2026).
- *Why it isn't happening already (best-supported):* learnings **are** written, but in about eight kinds of place on
  jarvis; only two files (TEAM.md, TODO.md) ever reach host-pi or the teammates; nothing gathers them; and a
  correction made in one place does not reach the others (O, LENS cases 2–5). Hung has no time to be the writer
  (~20 FrED threads active in ~39 h, O), so capture must cost him almost nothing.
- *Today's steps for "what did we learn about X?":* remember the thread → find it among ~24 or ask a model → the
  model reads memory notes and names a file on jarvis → open REPORT.md or a notebook, open a chart → check whether a
  later thread corrected it (usually skipped) → copy the number into the Google Doc citing a path teammates can't
  open. (LENS section 5; three of seven rows are still guesses.)
- *Worst outcome to avoid:* a wall of model-written entries nobody trusts, or an old number shown as current after a
  later run corrected it.

## 2. What exists today

### 2a. The site (all O, this checkout = branch `hung/voice-mode`, which is what host-pi runs; not pushed)
- **Tabs:** `fleet/hub/static/app.js` `TABS` = Fleet, Control, FrED, Team. Each tab module exports
  `render(root, ctx)`, called after every 2 s poll of `/api/state`; `keyed(box, items)` rebuilds only changed
  children. The URL hash picks the tab. The **voice bar** (`voice.js`) is fixed along the bottom of every tab and
  **STOP ALL** sits in the header.
- **Team tab** (`team-tab.js`): fetches `/api/team` at most once a minute. The hub's `team_payload(docs_dir)` in
  `fleet/hub/hub.py` renders `TEAM.md` and `TODO.md` with python-markdown (`render_markdown`, which also turns
  `[ ]`/`[x]` into checklist rows) from `FRED_DOCS=/opt/fred-fleet/docs`; the page inserts that HTML with
  "the one allowed innerHTML". Links panel = `LINKS` in `hub.py` (GitHub, the Master plan doc, the failure-analysis
  sheet).
- **How docs reach host-pi:** `deploy/deploy_fleet.sh` `copy_code` (about line 435) copies `fleet/`, `deploy/` and
  **only `docs/TODO.md` and `docs/TEAM.md`** to `/opt/fred-fleet` as root, at each hub deploy run from jarvis over ssh.
  Nothing else on jarvis reaches host-pi.
- **Security policy on every response** (`hub.py` `CSP`): `default-src 'self'; img-src 'self' data: blob:;
  style-src 'self'; script-src 'self'; frame-ancestors 'none'`. `util.js` `setAttrs` throws on any inline `style`
  attribute (widths go through `pctw`/`pctl`, which set `el.style`).
- **Charts the hub already draws:** `fred-tab.js` `chart(spec, now)` and the Fleet trace build SVG line charts in JS
  from JSON (`/api/core/history`, `/api/history`), with the hover text in an SVG `<title>`.
- **Roles** (`identify()` in `hub.py`): Tailscale login → `/etc/fred-fleet/roles.toml`: admin (Hung), operator
  (teammates), viewer (anyone else on the tailnet); the touchscreen port 8081 is role "kiosk".
- **Storage:** SQLite `/var/lib/fred-hub/hub.sqlite` with `history` (7 days of readings) and `audit` (who did what).
  **No record of page or tab views.** host-pi is a 4 GB Pi 4 with about 3.0 GB available while hub, kiosk, broker and
  speech run (O, memory note, 4 Dec 01:45), storing to an SD card.
- **Layout:** `#page` max-width 92rem; html font 16 px, 18.4 px on screens ≥ 2200 px wide; `.cols` (Team tab) is a
  1.35fr / 1fr grid that becomes one column under 900 px; `.grid` (Fleet) is `repeat(auto-fill, minmax(19rem, 1fr))`.

### 2b. Screenshots of today (practice hub, port 18541; never the live hub)
`~/.cache/fred-copilot-build/learning-log-shots/`: `today-team-1440.png`, `today-team-2560.png` (Hung's 27-inch
monitor), `today-fleet-1440.png`, `today-fred-1440.png`. The Team tab is a long checklist on the left and Links plus
"Fleet at a glance" on the right; at 2560 the page is centred and about 1,650 px wide.

### 2c. Where learnings live today (O, counts taken 4 Dec 11:50)
| Place | What is there | Reaches host-pi / teammates? |
|---|---|---|
| 24 top-level T3 threads, ~8,900 items, 24 Nov–4 Dec | everything, in chat order | no |
| `/mnt/models/fred-llm/` on jarvis | `olmicro/results/REPORT.md`, `q9b/RESULTS.md`, `cpu/NOTEBOOK.md` (27 dated entries, 13 "Measured"), `gpu/NOTEBOOK.md` (8), `gpu/BENCHMARKS.md`, `tree-baseline/COMPARISON.md`, `cooling/cooling-options-20261204.md`, `piper-gpu-math/MATH.md`, research notes, council folders `cpu/design-memos/`, `gpu/design-memos/`; charts `olmicro/results/results.html`, `voice-models/eval/chart.html` | no |
| Claude memory notes (17 files) | one note per topic with dates; **some hold IP addresses, logins and teammates' emails** | no |
| Repo `docs/` | `DECISIONS.md` (4 rows on this branch, 3 on main; none of the 3–4 Dec model decisions), design memos (failure-analysis, voice-mode; fred-answer-key in the main checkout), `TODO.md` (done items carry lessons), `BUILD_TIMES.md` | repo yes (GitHub, all four); host-pi only TODO/TEAM |
| Uncommitted worktree files | voice `MODEL-RANKING.md` (untracked), tier-2 tree branch, cooling plan | no |
| Jarvis knowledge base `~/projects/Jarvis/knowledge/` | 1 FrED entry (eduroam), format: symptom, cause, fix, check, wrong turns, history | no |
| Team Google Doc | team bullets + the 3 Dec progress report (frozen at about 20:00 on 3 Dec) | teammates yes |

- **Volume on 4 Dec alone:** 30 new result, notebook and research files plus 25 council memo files on the models
  drive; 14 of the 17 memory notes changed. (O, `find -newermt`, file dates.)
- **Duplication:** the eduroam lesson is written in 5 places (TODO.md, fleet/README.md, the knowledge base, two memory
  notes); the SPI file leak in 3. (O, grep.)
- **Formats threads invented unasked:** the CPU notebook labels every entry Measured (with source file), Estimate
  (with the arithmetic) or Hypothesis (with the test), and hypotheses get a later "confirmed / rejected" entry; the
  GPU notebook is a timestamped log plus an ownership table. (O)

### 2d. Lead's checks (measured 4 Dec, before round 1)
- **C1 SVG images pass the policy.** An SVG shown with `<img>`, served with the hub's exact CSP, renders its internal
  `<style>` block, `fill` attributes and `style=` attributes alike (Chromium via Playwright). Scripts never run in an
  SVG used as an image (browser rule).
- **C2 Hub pages cannot be framed.** A page served with `frame-ancestors 'none'` is blocked inside an `<iframe>`
  (console: "Framing … violates … frame-ancestors 'none'").
- **C3 A sandboxed chart route works.** A page served instead with `sandbox allow-scripts; default-src 'none';
  style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:` renders and runs its inline script, both
  framed in a hub-like page and as its own tab; `default-src 'none'` stops it fetching anything.
- **C4 Today's chart pages.** Seven, all on jarvis, all built by scripts from JSON or CSV, none fetching anything:
  `q9b/pi-results/charts/thread-test-charts.html` (94 KB), `q9b/pi-results/clock-20261204/clock-test-charts.html`,
  `temps-tied-runs.html`, `words-over-time.html` (82 KB, plain SVG, no script), `olmicro/results/results.html` (24 KB,
  already the Jarvis Dash palette), `results_inline.html`, and `voice-models/eval/chart.html` (12 KB). Six define their
  own colours; six use inline `<script>`. Only the voice chart borrows the theme of the app that drew it
  (`var(--chart-1)`, `var(--foreground)` with no definition), so on its own it shows without its colours. Their data sits
  beside them (`chart_data.json`, `ranking.json`, `results/*.jsonl`, the run CSVs).
- **C5 Column widths.** `#page` is capped at 92rem and the base font rises to 18.4 px on screens ≥ 2200 px, so every
  screen from 1440 px up gets the same ~88rem of content: **the 2560 monitor shows no more text per column than the
  laptop.** With the house gap (0.875rem): 5 columns ≈ 17rem each (~41 characters of 13 px text per line),
  6 columns ≈ 14rem (~34), 7 ≈ 12rem (~29), 8 ≈ 10rem (~25). In pixels at 1440 / 2560: 6 columns 222 / 261 px,
  8 columns 163 / 192 px. (Measured from the CSS; characters per line estimated at half an em each.)
- **C6 The earlier harvest.** 3 Dec 20:04–20:19: 11 exported chat transcripts (~400 KB), the WhatsApp export and page 1
  of the Google Doc → a 2,443-word report with ten "Problems we ran into and what we learned" sections
  (`~/.cache/fred-progress-report/progress_report.md`), pushed into the Google Doc. One-off, by hand.

### 2e. Earlier decisions and patterns to respect
- **DESIGN.md** (Jarvis Dash look; colour only for state; hover text for descriptions; buttons for everything
  clickable; two-press confirm, no pop-ups; 44 px touch targets; "Stale" chip and "last heard N s ago" for stale data)
  and **PRODUCT.md** (the site's mode is *operate*; jobs 1–5 are stop, see, start, checks, who-does-what). The log
  is a *read and review* job; it must not get in the way of Stop.
- **Hung's own pattern for model-written items** (2 Dec 2026, council LESSONS): made automatically, but the
  destination "marks it as something needed to be approved or edited so that I can't miss it" (Q). The Question hub
  shows models' filings blue until Keep.
- **Don't shrink the ask for privacy Hung didn't ask for** (user-lens LESSONS, 2 Dec): show the choice and its cost.
  While a tool is unfinished, give the full ask in phases rather than a cut.
- **Hung reads one point at a time** (Q 1 Dec: long reports go unread); opens HTML in the browser (Q 28 Nov); likes
  research and an HTML mockup before any build (AGENTS.md).
- **The report** (docs/README.md, TEAM.md): rubric rationale 20, evidence 25, data 20 (65 of 100), manufacturability
  15, originality 10, communication 10. Due before 9 Dec on Canvas: a 4-page summary, data others can re-analyse, an
  AI-use disclosure. Showcase 9 Dec, 7–9 PM, Room 7-404, with visitors at the touchscreen.
- **Simulated data is not evidence** (AGENTS.md): the tier-2 answer key and the tree's training data come from the
  simulator; any plot from `sim/` is labelled simulated.

### 2f. The thread survey (two research agents, 4 Dec 11:47–12:01; every number checked against the result files)
Full lists, per thread, with evidence paths: `~/.cache/fred-copilot-build/learning-log/threads-compute.md` (11
threads) and `threads-fleet.md` (13 threads). Each ends with "Totals and patterns". Read at least those two sections.
- **139 learnings in 24 threads** (3–8 per thread). By kind: measured 41 · correction 28 · gotcha 27 · decision 23 ·
  open question or hypothesis 13 · dead end 7. (A learning = a claim that changed what we believe or do, with its
  evidence; status lines and plans were left out.)
- **By main subsystem** (each counted once): Pis/network/access 20 · distributed model on the Pis 20 · process
  (builds, councils, test method) 13 · fault simulator/failure analysis 12 · cooling/heat 12 · FrED hardware/wiring 12 ·
  model benchmarking 10 · Pi GPU 9 · fleet hub/agent/UI 8 · Pi CPU/memory 7 · voice 6 · function calling/tool adapter 6 ·
  headless fred-core 2 · tier-2 tree 1 · jarvis workstation 1. (fred-core and the tier-2 tree have more in their files
  than in chat: `tree-baseline/COMPARISON.md`, BUILD_TIMES.md, PR #7.)
- **Only in chat:** 21 (15%) are in no file. 22 more are partly chat-only, usually the *old* claim a correction
  overturned or Hung's reason for a decision. So **31% would be lost, or could not be shown as a correction, without
  the chats.**
- **Corrections come in chains:** 42 chains are listed (22 + 20). The 9B speed went through about six versions in
  16 hours (estimate → first run → thread test → clock test → timer correction → patched build). Examples: weights read
  per token 2.1 → 1.12 GB; heat cost "about 25%" → 8–9%; "4 cores at 1.5 GHz is fastest, 2.54 tokens/s" → dllama's
  timer missed 30–110 ms per token, and 3 cores wins at every clock; "a shorted thermistor fails safe" → it reads 0 °C
  and drives the heater full on; FrED answer key v1 → v2 (Qwen 9B 70 → 46%).
- **Hung's questions set off many corrections** ("but the table says 3 cores at 1500 wrote the most words?", "is stop
  and call not an option?", "why didn't we just do tiger vnc"). On 4 Dec at 00:42 he asked the CPU thread: "I'm
  assuming we are documenting everything we are learning and hypothesising along the way?" (Q, spelling tidied); that
  question started `cpu/NOTEBOOK.md`.
- **Teammates write in no thread;** their work reaches the record only through Hung (WhatsApp export, Google Doc).
- **Labels already in use:** Measured / Estimate / Hypothesis / Quoted / Simulated; [ours] / [independent] / [maker] /
  [estimate]; status proposed / built / tested on jarvis / deployed to the Pis / superseded; "No longer true" (the
  knowledge base); Thought / True / Changed (the council's LESSONS.md, the closest thing to a learning log today, kept
  in Hung's Jarvis project). **Units and methods drift:** words/s vs tokens/s, dllama's timer vs the wall clock,
  simulated vs measured, published vs ours.
- **Privacy:** the memory note `fred-pi-access.md` holds addresses and personal details: quote its numbers, never link
  or copy it.
- **Report candidates:** each survey ends with its 8 most report-worthy learnings (tier 2 doesn't need a language model
  on the Pi; safety can't be left to the model; the memory wall; measured Pi settings with heat logs; 4-bit vs 8-bit
  GPQA; the 27B at 3.5 bits; the voice-command ranking; the agent file leak; stock-app thermistor hazards; heater model
  validity; spool buildup; speech timings on a Pi 4; fiber cooling physics).

## 3. House rules the plan must keep (AGENTS.md, DESIGN.md)
Most at risk here are marked ⚠.
- ⚠ **No passwords, keys, tokens, IP addresses or emails** on a page or in the repo. Memory notes and chats contain
  them; anything harvested must be cleaned. *(Lead's note after round 1: AGENTS.md itself bans passwords, keys,
  tokens and public exposure; "no addresses or emails" is the knowledge base's rule, applied here because the log's
  files go to GitHub. See LEDGER C13.)*
- ⚠ **Tailnet only.** No public page, no Funnel, no public link to the log.
- ⚠ **Self-contained pages:** no internet, no libraries, system fonts, no inline styles under the CSP; every HTML page
  defines its own colours.
- ⚠ **Show only what you know:** each number says where it comes from; guesses are labelled; a model-written entry
  is not a checked one. **Simulated** results say so.
- ⚠ **Commit or push only when Hung asks; builders never deploy.** A content pipeline must not push to GitHub or
  change host-pi on its own without Hung's standing OK for exactly that.
- Hung's MODULO and other personal material never enters the repo or the site. Only FrED material.
- Stop is always one press and always visible (STOP ALL in the header, the voice bar at the bottom).
- Nothing here drives hardware.

## 4. Settle, with reasons
1. **Verdicts:** for each of Hung's ideas 1–7, good, bad, or good with changes, with the reason.
2. **What counts as a learning,** as opposed to a log line. Give the definition, the kinds, and the fields every entry
   must carry (claim, number, evidence links, date, source thread, how it was measured: real FrED / Pi / jarvis /
   simulated / estimate / from the web; status; what it replaced).
3. **Layout:** the final list of columns (settle it from the survey's counts, not from Hung's examples alone; say what
   happens with cross-cutting entries and with a column that has 1 entry or 40), what sits at the top of a column,
   the **compact** view (what one entry shows in one line), the **expanded** view (inline, side panel or its own page),
   and the phone and touchscreen views. Show an ASCII sketch at 1440 px wide.
4. **Sources and upkeep:** where entries come from (agents at the end of a thread, a harvest of memos, notebooks and
   results, Hung's own notes, teammates), who approves them, and how a later correction updates an earlier entry so
   an old number is never shown as current. Fill the user-lens automation table for these steps.
5. **Evidence and visualizations:** how each entry links to its result file, chart, memo and thread, when the files
   live on jarvis and the threads open only on Hung's machines; how charts are stored and shown (C1–C4), with no
   internet and nothing borrowed from another app's theme.
6. **From jarvis to host-pi:** where the master copy lives, how content gets to the hub, how often, and what the tab
   shows when the copy is stale or the sync failed (last-run time, failure state, pause switch).
7. **Privacy and what teammates see:** roles (admin, operator, viewer, kiosk), the repo reaching GitHub and all four,
   cleaning harvested text, and whether anything is Hung-only. Show any privacy limit as a choice with its cost.
8. **The final report:** how the tab helps the 4-page summary, the re-analysable data and the AI-use disclosure by
   9 Dec (65 of 100 points on rationale, evidence and data).
9. **Phasing, cost and risks:** what ships before 9 Dec and what after; which files a build would touch (split by
   file, so builders work at the same time); the top three risks; and a prediction Hung can check later, with the
   log that would show it.

## 5. Rounds
- **Round 1, in parallel, independent** (≤ about 1,500 words): write `round1-fable.md` / `round1-neon.md` in
  `docs/design-memos/learning-log/` without reading the other seat. Include: (a) verdicts; (b) answers to 2–9 with
  reasons; (c) an ASCII sketch of the tab at 1440 px and one expanded entry; (d) the automation table (step · kind ·
  manual/assist/automate · cost if wrong · undo · how a silent failure is noticed · approval tier); (e) a source-of-
  truth table for every number or status on screen; (f) what it removes (items, steps) before → after; (g) the three
  likeliest ways Hung stops using it, each with the log signal; (h) open points as "Option A … / Option B …,
  I recommend …". Tag claims O/Q/A and name files and functions.
- **After each round** the lead writes `LEDGER.md` (points P1…, each seat's position, agreed/open/dropped) and checks
  load-bearing claims.
- **Rounds 2–3** (≤ about 900 words, last round ≤ 800): read the other seat's latest memo and the ledger; write
  (a) ledger points you now agree with, by ID; (b) concerns with the other plan, each with a fix; (c) your revised
  plan, shorter; (d) open points as options with your recommendation, in your own words. No new topics after round 3.
- **Working rules for seats:** read-only except your own memo. You may run your own practice hub from this checkout
  on your own port only (Fable 18545, Neon 18546):
  `/mnt/models/fred-llm/venvs/fleet-voice/bin/python -m fleet.tests.practice_hub --port <port>`; stop it when done.
  Never the live hub, never a Pi, never a push. You may read the files named above; don't search the whole disk.

## 6. More ideas from the person (after the synthesis, 4 Dec 2026, about 13:00)
> "six columns, also run council on this for proper design, implementation, and practicality of the learning lines"

Earlier in the same exchange (about 12:45): "I'm assuming you will tell the agents to continually add to this our
experimental results and learning so I don't have to prompt for it" (Q, spelling tidied).

1. **Hung picks six side-by-side columns** over the council's 3 × 2 grid. Not to be re-argued: design it properly.
2. A follow-up council on (a) the **proper six-column design**, (b) **implementation**, (c) the **practicality of the
   learning lines**: what a one-line finding says, and whether agents will really write good ones without prompting.

### 6a. Facts measured after the synthesis (lead, 4 Dec about 13:00, `mockup.html` in Chromium)
- **Column width:** 222 px at 1440 × 900, 227 px at 1920, 261 px at 2560 (where the font is 18.4 px, so still ~14rem).
- **Names cut off:** 4 of 6 group names are cut at 1440 ("Pi cluster model", "Processors and heat", "FrED machine and
  safety", "Pis, network, how we work"); the count ("9 findings · 1 open") shares the header line.
- **Cards:** 79 px (title on two lines + a number line) for nearly every finding; 58 px when the title fits on one
  line. The 48 real titles: median 34 characters, 90th percentile 38, longest 39; a 222 px column holds about 30.
- **Above the fold at 1440 × 900:** the columns start at y 241 and the voice bar at y 850, about 610 px: the header
  plus 6 three-line cards just fit (column 559 px).
- **Line length in practice:** 12 of the mockup's 48 claims (25%) are 91–96 characters, over the agreed 90, written by
  the lead with that limit in mind. A writing rule without a mechanical check won't hold.
- **Volume:** the surveys date 27 learnings to 3 Dec and 30 to 4 Dec (by noon): about 30 a day at the current pace,
  about 5 per column per day, so a column's first six cards change daily.
- **Review load:** if ~30 a day arrive Unchecked, "Keep" on each is ~30 presses a day for Hung (A: minutes per check
  unknown).
- **How a rule reaches agents (O):** each session loads `AGENTS.md` from its own checkout (via `CLAUDE.md`), and the 13
  checkouts carry their own branch's copy (C14), so a new AGENTS.md rule reaches a session only once its branch has it.
  Claude sessions in any FrED checkout also load the shared memory index (this session's memory folder is the main
  project's, though it runs in a worktree), where the note `learning-log-auto-capture` now sits. Neon and Luna read
  only AGENTS.md.
- Screenshots: `~/.cache/fred-copilot-build/learning-log-shots/mockup-six-1440.png`, `mockup-grid3-1440.png`,
  `mockup-open-1440.png`, `mockup-phone.png`; the page itself: `docs/design-memos/learning-log/mockup.html`.

### 6b. Settle (follow-up)
1. **Six columns, properly:** column names that fit (Hung's words where possible), the card format (lines, where the
   number sits, title limit), how many cards before "N more" and *which* ones (pinned, newest change, open), the
   expanded view, widths below 1440 (1240, 1100, 900, phone) and on the 2560 monitor, and whatever from the grid
   design no longer fits.
2. **The learning line:** exactly what a line shows (title, number with unit, where measured, ↺N, marks), its limits,
   the plain-word rules, and how lines without a number read (decisions, gotchas, dead ends, open questions). Rewrite
   six real lines from the mockup as examples, before → after.
3. **Practicality of capture:** the exact AGENTS.md rule (≤ 8 lines); when an agent writes; how it finds the existing
   finding to add a version; a cap per turn; what the lint checks; how Neon and Luna get the rule; what happens with a
   bad line; and Hung's review load (~30 a day): Keep every finding, or only the report picks?
4. **Implementation:** confirm or change the agreed phases and builder split (SYNTHESIS §2) for six columns; files,
   functions, tests; what to cut so phases 1a and 1b finish before 9 Dec, with experiments first (AGENTS.md).
5. **Practicality overall:** is it worth building before 9 Dec, and what is the smallest version that still gives the
   report its value? Verdict: good / bad / good with changes.

### 6c. Follow-up rounds
`roundF1-<seat>.md` (≤ about 700 words, independent), then a follow-up ledger, then `roundF2-<seat>.md` (≤ about 800
words, votes on fixed texts). Same rules as before (§3, §5).

# Synthesis: the learning log tab (council of 4 Dec 2026)

**State: designed, not built.** Nothing was built, deployed, committed or pushed. Seats: Claude Fable and Gemini
Neon. GPT-6 Luna was out of quota (usage limit until 16 Dec 2026) and was skipped, not replaced. Three rounds; the two
seats agree on every point (LEDGER.md, "After round 3"). The lead settled one detail, the seed id ranges, with its
reason. Evidence: [LENS.md](LENS.md), [BRIEF.md](BRIEF.md), the two thread surveys (139 learnings in 24 threads).

## The design in five lines
1. The tab shows **findings**, not a log of events. A finding is one question with its current answer and number.
2. When a later run corrects it, the old answer becomes a **version** inside the same finding (the 9B speed went
   through six versions in 16 hours), so an old number can never show as current.
3. **Six groups in a 3 × 2 grid**, one plain-words line per finding with the number at the right edge; click a line
   for its history, evidence and chart.
4. **Agents write findings** at the end of any turn that measured or corrected something; Hung presses **Keep**.
5. **Files first, tab second:** the finding files and a report pack help the 9 Dec summary even before the tab exists.

## 1. Verdicts on Hung's ideas
| # | Idea (Q, 4 Dec) | Verdict | Why |
|---|---|---|---|
| 1 | A tab on the site | Good | Today only TEAM.md and TODO.md reach host-pi (O, `deploy_fleet.sh` `copy_code`). Not on the 800 × 480 kiosk in phase 1: that screen stays for operating. |
| 2 | Log our learnings across the threads | Good with changes | A finding with its history, not a dated list: 28 of the 139 learnings are corrections in 42 chains, and a plain list would keep showing the wrong numbers (O, surveys). |
| 3 | With results and visualizations | Good with changes | The six chart pages that already define their own colours are shown as they are, from an isolated page; the voice chart is fixed at its own generator first (O, C4, C11). |
| 4 | Compact and expandable | Good | One line per finding; one full-width panel when opened. |
| 5 | A learning-log point of view | Good | The history ("believed → true, who noticed, why") is the learning. Hung's own questions set off many corrections (O, surveys). |
| 6 | Separate columns per subsystem | Good with changes | Six groups, not fifteen: the parts range from 1 to 20 learnings, and the page gives every screen the same ~88rem, so eight columns would hold ~25 characters a line (O, C5). Groups sit in a **3 × 2 grid**; Hung's other named parts become filter buttons. *Cost: the six groups are not side by side in one row* (see §3). |
| 7 | Council designs it | Good | Done with two seats; the lead checked the load-bearing claims (C1–C14). |

## 2. Agreed design (a builder can follow this)
**Content (phase 1a)**
1. **What counts:** a claim that changed what we believe, build or run, with evidence another person can check. Not
   status lines, plans, run logs or to-dos.
2. **Findings and versions:** one finding = one question with one current answer. A correction adds a version inside
   the finding (date, claim, value, method, source, why it changed, who noticed). A dropped question becomes status
   **dead end** and names the finding that took its place (`replaced_by`). Kinds: measured · decision · gotcha · dead
   end · open question.
3. **Files:** one per finding, `L-<nnn>.md`, a header read with `tomllib` plus a markdown body. Required: `id`, `title`,
   `group`, `tags`, `kind`, `claim` (≤ 90 characters, plain words, number included), `method` (real FrED · Pi · jarvis ·
   simulated · calculated · estimate · web), `date`, `status`, `evidence[]`, `thread`, `written_by`. Optional when they
   apply: `value`, `unit`, `state`, `noticed_by`, `report`, `history[]`, `replaced_by`. The top-level fields are the
   latest version; `history[]` holds only earlier versions.
4. **One folder:** a dedicated worktree on branch `hung/learnings` at a fixed path outside `.claude/worktrees/` and
   `.t3/worktrees/` (for example `~/fred-learnings/`). Every session writes there by absolute path, whatever checkout
   it runs in. `tools/learnings/new_finding.py` takes the next free L-number with an exclusive create, so two sessions
   can't take the same id. Commits and the pull request happen only when Hung asks.
5. **Lint** (`tools/learnings/lint.py`, fails closed): refuses IP addresses, emails, key-like text, tailnet host names,
   GPQA question text, personal paths and links to the private memory note; duplicate ids or titles; a history entry
   dated after the top-level date; a `measured` finding without value and unit. Nothing Hung-only in phase 1.
6. **Seed:** from the two surveys, with every correction chain folded into one finding. Builder C1 takes L-001–L-099
   (compute survey), C2 takes L-100–L-199 (fleet survey); the lead merges chains that cross both.
7. **AGENTS.md rule:** a turn that produced or corrected a result adds a finding, or a new version of an existing one,
   with `written_by` set to that model. Agents never call the Keep, Flag or Pin routes (any script on jarvis is seen as
   Hung, C9).
8. **Report pack** (`tools/learnings/report_pack.py`, on jarvis): the pinned findings with claim, number, method label,
   versions and data files, plus AI-use counts from `written_by` and Hung's Keep marks.

**The tab (phase 1b)**
9. A **Learnings** tab in `TABS` (`app.js`). STOP ALL and the voice bar stay. Not on the kiosk.
10. **Groups** (counts at seed time): Models 17 · Pi cluster model 20 · Processors and heat 23 · FrED machine and safety
    31 · Voice and site 14 · Pis, network, how we work 34. Below about 8 findings a part is a filter button
    (function calling, headless, tier-2 tree…).
11. **Rows:** plain-words claim · number at the right edge · where it was measured · ↺N (hover: "corrected N times;
    last on <date>"). Six rows, then "N more". "Simulated" written in full. No bracket codes or short forms. Panels are
    3 wide from about 1240 px, 2 wide from 900 px, 1 below.
12. **Group top:** count, open count and pinned findings; no free-text summary line.
13. **Header line:** "8 kept of 139 · 13 open · synced 2 h ago"; filters All, Report, Changed this week, Open,
    Unchecked; a search box.
14. **Expanded panel:** one full-width panel above the grid, one finding at a time: versions newest first with who
    noticed; evidence rows (small files copied to the hub and linked; large or jarvis-only files as plain path text
    marked "jarvis only"; threads by title and date); the chart in an isolated frame with "Open in tab", naming its data
    file and build date. Close button; the address ends `#learnings/L-031` so a finding can be cited.
15. **Marks:** Keep, Flag and Pin, admin only, stored on the hub (SQLite: who, when, the file's checksum; "Changed" after
    an edit) and written to `audit`. The sync step reads them back into `marks.json` beside the findings.
16. **Who sees:** every role sees every finding, with Unchecked shown; the kiosk has no tab.
17. **Charts:** pages copied unchanged and served from `/learnings/chart/<name>.html` with the sandbox policy *instead
    of* the hub's (a new option in `Handler.send`, C11). The bundle step never edits a chart.
18. **View log:** the page posts `/api/learnings/view` on tab and finding opens, so scripts' reads don't count.
19. **Sync:** `deploy/sync_learnings.sh` copies findings, small evidence files and chart pages to
    `/var/lib/fred-hub/learnings/` in one swap, with no hub restart (C10: `/opt/fred-fleet/docs` is wiped by each hub
    deploy). It keeps the last 20 dated copies as an undo, then reads the marks back. Manual in phase 1 (Stale chip
    after 24 h); a failure chip; a pause switch.
20. **Never automatic:** git commit or push; writing into the Google Doc.

**Builders** (after the lead writes the file format, 3 sample findings, the lint, the `/api/learnings` contract and
the `hub.py` wiring, so only the lead edits `hub.py`): **A** `fleet/hub/learnings.py` + `fleet/tests/test_learnings.py`;
**B** `fleet/hub/static/learnings-tab.js` + `learnings.css`; **C1, C2** the seed; **D** `new_finding.py`, the bundle
and report pack, `deploy/sync_learnings.sh`, the voice chart generator fix. The lead wires `app.js`, `index.html`
and AGENTS.md.

## 3. Choices left for Hung
| Point | Fable | Neon | Lead's recommendation |
|---|---|---|---|
| Your word "columns": 3 × 2 grid, or six side by side | grid (switched from six columns in round 2: those wrap each claim to three lines, ~34 characters) | grid (~72 characters a line) | Grid; but show both in the clickable mockup and let Hung pick. |
| Standing OK to copy to host-pi every 15 minutes (Stale after 1 h) | yes, recommended | after Hung's OK | Phase 2, Hung's call. Until then a manual copy. |
| When to build | 1a first; cut 1b if the seed slips | 1a then 1b | Hung's call. AGENTS.md puts experiments and data first; 1a helps the report directly. |
| The Tailscale address and tailnet host name on today's Team tab (`docs/TODO.md`) | clean it now | flagged | A separate one-line fix if Hung wants it; outside this design. |

## 4. Phasing and top risks
- **Phase 1a (first):** finding files, lint, seed, AGENTS.md rule, report pack.
- **Phase 1b:** the tab, Keep / Flag / Pin, Report filter, chart pages, manual sync, view log.
- **Phase 2:** "+ Add note" (only once teammates can open the site), the 15-minute copy, a daily gap list (result files
  changed with no finding touched), SVG figures for the report, a kiosk view, automatic drafting only if the gap list
  shows misses for a week.
- **Risks:** (1) it goes stale after the seed; (2) a correction filed as a separate finding, so two numbers look
  current; (3) a private detail reaching GitHub; (4) a flood of unchecked entries. Fixes: versions inside a finding,
  the lint, the header's "kept of" count, the Stale chip.

## 5. Prediction (gate 3) and its logs
By 8 Dec: at least 10 numbers in the 4-page summary cite an L-id (counted by hand); Hung opens the tab on at least 3
of the 4 days; at least half of the 16 report picks are kept or flagged. Logs: the new view log and the marks table.
Neither exists today (O, `hub.py`). Kill signal: no opens for 48 h while the report draft cites file paths instead of
L-ids.

## 6. Facts that changed during the council (lead's checks)
- A second security-policy header can't loosen the hub's: the chart route must *replace* it (C11).
- Anything synced into `/opt/fred-fleet/docs` disappears at the next hub deploy (C10).
- jarvis is seen by the hub as Hung, admin (C9): handy for syncing marks, but agents must be told never to press Keep.
- 13 checkouts of the repo exist on jarvis, so "one file per finding in the repo" needed one fixed folder (C14).
- The 2560 monitor shows no more text per column than a laptop (C5).

## 7. The person's choices
- **4 Dec, ~12:45:** "yes" to the clickable mockup (Q). Made: [mockup.html](mockup.html), 48 real findings from the
  thread survey, the council's 3 × 2 grid and six side-by-side columns behind one switch, Keep / Flag / Pin saved in the
  browser, a sync-state switch (fresh, stale, failed) and the five-line case behind an "i" button. Layout still to pick.
- **4 Dec, same message:** "I'm assuming you will tell the agents to continually add to this our experimental results
  and learning so I don't have to prompt for it" (Q, spelling tidied). Yes: that is agreed item 7, the AGENTS.md rule,
  which ships with phase 1a, once the folder exists to point at. Until then the seed step re-reads every FrED thread
  after the survey's 4 Dec 12:00 cut-off, so nothing is lost. Saved as the memory note `learning-log-auto-capture`.
- **4 Dec, ~13:00: "six columns"** (Q). Hung picks six side-by-side columns over the council's 3 × 2 grid, and asks
  for a follow-up council on "proper design, implementation, and practicality of the learning lines" (Q). Running
  it in this folder: BRIEF §6, rounds `roundF1-*`, `roundF2-*`, the follow-up ledger, and §10 below.

## 9. Mockup build check (4 Dec)
- `user-lens/scripts/click_check.py mockup.html --journey "Decision tree matches the 27B > Pin for report"
  --expect "Pinned for report" --keeps "Pinned for report"`: **PASS**. Every button changes the page; the real case
  plays to its end and survives a reload. Three CHECK lines are the buttons already selected at load (the default
  layout, the current tab, the All filter).
- Screenshots beside today's site: `~/.cache/fred-copilot-build/learning-log-shots/mockup-grid3-1440.png`,
  `mockup-six-1440.png`, `mockup-open-1440.png`, `mockup-phone.png` (compare `today-team-1440.png`). Same tokens,
  header, tabs and voice bar.
- What the mockup taught: in the grid a title stays on one line up to about 35 characters at 1440 px, so `title` needs a
  ~35-character limit in the lint; six columns cut the group names ("PI CLUSTER MOD…") and wrap every card to three
  lines; under 640 px rows stack as small cards.

## 8. Lens check
`user-lens/scripts/check.py LENS.md --big --built`: PASS (4 Dec, after the mockup). Rubric row that still fails:
**8, in part** (until the phase-2 gap list, nothing notices a session that skips the AGENTS.md rule). Row 17 now passes:
the mockup's click check plays case 4 to its end (§9).

## 10. Follow-up: six columns, implementation and the learning lines (4 Dec, rounds F1–F2)
Hung chose six side-by-side columns and asked for "proper design, implementation, and practicality of the learning
lines" (Q). Fable and Neon agree on every point; the lead merged compatible amendments and settled three details
(LEDGER, "After F2"). **Verdict: good with changes.** Smallest version worth building before 9 Dec: **phase 1a alone**
(files, lint, capture tool, seed, rule, report pack): it gives the report its traceable numbers with no page. The thin
tab follows before 9 Dec only if Hung says it takes nothing from the experiments.

**The six columns**
1. **Names:** Models · Pi cluster · Processors, heat · FrED and safety · Voice and UI · Pis and method. The count
   ("17 · 2 open") sits on its own second line. All fit (C16).
2. **Card, number first, three lines:** line 1 = lamp · **bold number with unit** · where it was measured (right);
   lines 2–3 = the title (≤ 40 characters, never the number) · ↺N. Every number sits at the same place.
3. **No number:** the slot holds a fixed word: Decided · Trap · Dead end · Open, or Works · Fails for yes-or-no
   results. Where it was measured still shows. No made-up numbers.
4. **Which six cards:** up to 3 report picks (Hung's pins, or the survey's suggestions until he pins), then the newest
   open question, then the newest changes; a flagged finding leaves the six. Then "N more". Six fit above the voice bar
   at 1440 × 900 (C15).
5. **Lamps:** hollow grey = written by a model, not checked; hollow violet = a report pick waiting for Keep, or a kept
   finding changed since; filled = kept; amber = flagged. Only violet asks for a press; hover text and the expanded
   view say it in words.
6. **Header:** "12 of 16 report picks kept · 139 findings · 13 open · synced 2 h ago" (and "2 held back" when the lint
   holds files back). Filters: All · Report · Changed this week · Open · Flagged; the five tag buttons; search.
7. **Widths:** six columns from 1320 px; three columns in two rows from 900 px; one column below 900 px with the group
   names as buttons. The page stays 92rem, also on the 2560 monitor (261 px columns); revisit after use (C17).
8. **Expanded view:** unchanged, full width above the board; it opens in place below 900 px.

**The learning line (what every agent writes)**
- `title` ≤ 40 characters naming what was measured or asked; `value` = a number with a plain unit (tokens/s, °C, mm,
  GB/s, min), else a fixed word; `claim` ≤ 90 characters for the expanded view; `where` = Pi · jarvis · real FrED ·
  Simulated · Calculated · web · Decided.
- Before → after (from the F1 memos): "Heat costs only 8–9% of speed" → **8–9%** · Pi / *Speed lost to heat*;
  "9B on 4 Pis: 3 cores beat 4" → **2.32 tokens/s** · Pi / *Qwen 9B on 4 Pis, best: 3 cores*; "The switch gives no
  addresses" → **Trap** · Pi / *Wired switch gives no addresses*; "Voice changes are off by default" → **Decided** /
  *Voice control starts switched off*.
- A rule alone won't hold the limits: 12 of the lead's own 48 mockup claims broke the 90-character limit (BRIEF 6a).

**Capture without prompting**
- One tool, `~/fred-learnings/tools/learnings/log.py` (`find`, `new`, `add-version`): it lints every write, refuses a bad
  line, and takes the next L-number with an exclusive create. It replaces `new_finding.py`.
- **The AGENTS.md rule, as shipped:**
  ```
  ## Learning log (every model)
  - If this turn measured, decided, corrected or ruled out something about FrED, record it before you reply with
    `python3 ~/fred-learnings/tools/learnings/log.py`: `find "<words>"` first; if a finding matches, `add-version L-<nnn>`
    (never change an earlier number in place); otherwise `new`.
  - At most 2 findings a turn. Status lines, plans, run logs and to-dos are not findings.
  - Title ≤ 40 characters naming what was measured or asked, never the number; value = a number with a plain unit, or
    empty; claim ≤ 90 characters; say honestly where it was measured.
  - The tool runs the lint: if it refuses, fix the line, never the lint. Never press Keep, Flag or Pin; never commit or
    push unless Hung asks.
  - End replies to Hung with "Learning log: L-<nnn> added" or "… updated" (both if two; add "N more waiting" if you held
    some back), or "Learning log: nothing new".
  ```
- **Reaching every model:** the rule goes into AGENTS.md on `main` and into each branch when it next takes `main`; the
  lead adds it to every brief meanwhile; Claude sessions already load the memory note `learning-log-auto-capture`.
- **Lint failures:** refused at write time; the sync never copies a file that still fails (the header counts them);
  a privacy failure stops the whole copy.
- **Hung's review load:** Keep only for the report picks (16 today), not ~30 findings a day. A bad line that passes
  the lint: Flag it, and it leaves the first six.

**Implementation changes** (SYNTHESIS §2 otherwise stands)
- **B:** six columns in `learnings.css`; `card()` and `pickSix()` in `learnings-tab.js`.
- **D:** `log.py` (replaces `new_finding.py`), `units.toml`, `tools/learnings/test_lint.py`.
- **A, C1, C2:** unchanged; the seeders follow the new title rule.
- **Thin tab, if built before 9 Dec:** six-column cards, expanded view, Keep, Flag and Pin, Report and Flagged
  filters, manual sync, the one-line view log for the prediction. **Phase 2:** chart frames, the 15-minute copy,
  "+ Add note", the gap list.

**Mockup v2 (4 Dec, after F2):** [mockup.html](mockup.html) now shows the agreed design only: six columns with the new
names, number-first cards, the fixed words, the four lamps, "N of 16 report picks kept", the Flagged filter, 3 × 2 from
900 px and group buttons below. All 48 lines pass the agreed limits (title ≤ 40, claim ≤ 90, no repeated number).
`click_check.py --journey "Decision tree on the FrED action set > Keep" --expect "1 of 16 report picks kept" --keeps
"1 of 16 report picks kept"`: **PASS** (two CHECK lines are the current tab and the All filter). Drawing it showed one
thing the texts missed: the grey and violet lamps looked alike at 10 px, so the unchecked lamp is now dim and the
report-pick lamp violet with a glow. Screenshots: `~/.cache/fred-copilot-build/learning-log-shots/mockup2-*.png`. The
first mockup (grid and columns) is kept at `~/.cache/fred-copilot-build/learning-log/mockup-v1-grid-and-columns.html`.

## 11. Status (4 Dec 2026, 20:00)
- **Running on host-pi:** the Learnings tab (six columns, open finding, Keep / Flag / report pick for Hung, notes,
  gap list, chart frames) and the kiosk's "Learned" view. Checked on the live hub: 124 findings served, chart pages
  get the sandbox policy, the Tests tab and a running queued test survived the deploy.
- **Running on jarvis:** `fred-learnings-sync.timer` (every 15 minutes) and `fred-learnings-gaps.timer` (daily 08:00).
  Pause: `touch ~/fred-learnings/PAUSED`.
- **Built, not committed:** everything. Hub code in this checkout (branch `hung/learning-log-design`); findings, tools
  and the AGENTS.md rule in `~/fred-learnings` (branch `hung/learnings`). The copy that was deployed is this checkout
  merged with the uncommitted test-queue checkout, in `/mnt/models/fred-llm/scratch/learning-log-deploy`.
- **Not yet true:** the AGENTS.md rule reaches other checkouts only once `hung/learnings` is merged to `main`.
- **Tests:** fleet 296 OK here (348 OK merged), tools 53 OK, lint clean. jarvis's system Python has no `markdown`
  library, so one old test fails there; run the fleet suite with `/mnt/models/fred-llm/venvs/fleet-voice/bin/python`.

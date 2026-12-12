# Ledger: learning log tab

Seats: **Fable** and **Neon**. **Luna: out of quota from round 1** (Codex usage limit until 16 Dec 2026; not replaced).

## Lead's checks after round 1 (all O, 4 Dec)
- **C9** A read-only `GET /api/state` from jarvis to the live hub (12:03) comes back as **Hung, role admin**. A script
  on jarvis can call the hub's admin routes with no new password; equally, anything running on jarvis acts as Hung.
- **C10** host-pi (read-only ssh, 12:03): the hub runs as user `fred-hub`; `/var/lib/fred-hub` is owned by fred-hub
  (mode 750); `/opt/fred-fleet/docs` is root-owned and holds only TEAM.md and TODO.md; SD card 57 GB with 45 GB free;
  2.6 GB RAM available; load 0.23. `copy_code` swaps out `/opt/fred-fleet/{fleet,deploy,docs}` at every hub deploy
  (`deploy_fleet.sh` ~line 447), so anything synced *into* those three folders is wiped by the next deploy.
- **C11** Fable's trap is real (Chromium test): a chart page sent with the hub's CSP **plus** the sandbox CSP as a
  second header is still refused inside a frame ("frame-ancestors 'none'"); sent with the sandbox CSP **instead**, it
  renders and runs its script. `Handler.send` must be able to *replace* the policy for a chart route. Applies to both
  plans.
- **C12** Both memos' group counts add to 139 (BRIEF 2f). A 3-wide grid at 1440 px gives ~457 px panels; six columns
  give ~222 px (≈34 characters per line of 13 px text). The seven chart pages total ~297 KB.
- **C13** Both seats saw that today's Team tab shows a Tailscale address and the tailnet host name (`docs/TODO.md`,
  "Remote view"). AGENTS.md bans passwords, keys, tokens and public exposure; "no addresses or emails" is the knowledge
  base's rule, which BRIEF §3 applied to this log because its files go to GitHub. Cleaning TODO.md is outside this
  design: it goes to Hung as a separate item.

## Agreed in round 1 (both seats; no need to revisit)
| ID | Point |
|---|---|
| A1 | A new **Learnings** tab in `TABS` (`app.js`); STOP ALL and the voice bar stay; **not** on the 800 × 480 kiosk in phase 1. |
| A2 | A learning is a claim that changed what we believe, build or run, with evidence another person can check. Not status lines, plans, run logs or to-dos. |
| A3 | Not 15 columns: **six groups**, every group with roughly 14–36 entries; Hung's named parts (processors, function, headless, voice, ui) stay reachable as filter buttons. |
| A4 | Each group shows a capped number of entries, then "N more"; replaced numbers are out of the default view but one press away. |
| A5 | **Expanded view:** one full-width panel above the groups, one entry at a time, no pop-up. |
| A6 | Under the narrow breakpoint, one column, the entry opens in place, 44 px buttons. |
| A7 | Model-written entries appear at once, marked (Unchecked / Draft), until Hung presses **Keep**; the mark is stored on the hub with who and when (Hung's 2 Dec pattern). |
| A8 | Agents add entries at the end of a turn that produced or corrected a result (a short AGENTS.md rule), each as its own file so sessions don't collide. |
| A9 | Phase 1 is seeded from the two surveys (139 items, 42 chains). |
| A10 | A lint/sanitizer **fails closed** on IP addresses, emails, key-like text, tailnet host names, GPQA question text and personal paths; nothing Hung-only in phase 1. |
| A11 | Evidence: small files copied to the hub and linked; large or jarvis-only files shown as plain path text with a "jarvis only" mark, never a dead link; threads by title and date only. |
| A12 | Plain SVG pictures go in `<img>` (C1); interactive chart pages need their own route with their own policy (C3, C11). |
| A13 | Copy to host-pi without restarting the hub; manual first; automatic only with Hung's standing OK; the header shows "synced N ago", a Stale chip, a failure chip and a pause switch. |
| A14 | A **Report** filter (the surveys' 16 picks), an export of the picks with their numbers, method labels and data files, and AI-use counts from who wrote and who kept each entry. |
| A15 | Never automatic: git commit or push; writing into the Google Doc. |
| A16 | A new view log (tab opens, entry opens) on the hub, for the prediction. |
| A17 | Top risks: going stale; a correction filed as a separate, contradicting entry; a private detail reaching GitHub; a flood of drafts. |

## Open after round 1: proposed joint texts
For each J, answer **Accept**, **Amend** (give your exact replacement words) or **Reject** (with the reason), and give
the best argument *against* your own vote in one line. Write your final answer in your own words, not "agree with X".

| ID | Fable (r1) | Neon (r1) | Lead's proposed joint text |
|---|---|---|---|
| **J1 Layout** | 6 side-by-side columns (~14rem, 2–3-line cards, 7 then "N more"); one list under 1100 px | 3 × 2 grid of 6 panels (~28rem, one-line rows, 6 then "+N more") | *Not proposed yet.* Each seat: final layout, its strongest point, and how it reads with plain words (no abbreviations like "3c@1.6"). If still open after round 2, the lead makes both as screenshots for Hung. |
| **J2 Groups** | Models · Model on the Pis · Pi CPU, GPU, heat · FrED machine and safety · Voice and site · Pis, network, how we work (17/20/23/31/14/34) | Models & Bench · Pi Cluster & Compute · Hardware & Thermal · Safety & Fault Sim · Voice & Fleet UI · Ops, Net & Method (17/36/24/14/14/34) | Use Hung's own words where a group exists: **Models** (benchmarks, function calling, tier-2 tree) · **Pi cluster model** (distributed model) · **Processors and heat** (Pi CPU, GPU, Pi cooling) · **FrED machine and safety** (wiring, simulator and failure analysis, fiber cooling, headless fred-core) · **Voice and site** · **Pis, network, how we work**. A group needs about 8 findings; below that a part is a filter button. |
| **J3 Corrections** | One finding holds its versions (`history[]`); "correction" is a version, not a kind; card shows the latest and ↺N | Separate entries linked by `replaces` / `replaced_by`; "correction" is a kind; "Superseded (K)" toggle | One **finding** = one question with one current answer. A correction adds a **version** to the same finding (date, value, method, source, why it changed, who noticed). The card shows the latest version and ↺N; the expanded panel lists every version, newest first. Kinds: measured · decision · gotcha · dead end · open question. |
| **J4 Master copy** | `docs/learnings/L-*.md`, one file per finding, TOML header + markdown body | `docs/learnings/entries.json` + `inbox/` draft files merged by `build_bundle.py` | One file per finding in the repo, `docs/learnings/L-<nnn>.md` (header read with `tomllib`, markdown body), so sessions never edit the same file by accident and GitHub shows each finding readably. A build step validates, lints and writes the bundle; no inbox. |
| **J5 Field list** | id, title, column, tags, kind, claim ≤90, value, unit, method, date, state, status, evidence[], thread, noticed_by, written_by, report, history[] | id, title ≤55, metric, kind, track, also, basis, status, review, replaces, date, who_triggered, source_thread, evidence, report_pick | Fable's list, with Neon's `basis` words for `method` (real FrED · Pi · jarvis · simulated · calculated · estimate · web) and `review` kept on the hub (J9), not in the file. `claim` ≤ 90 characters, plain words, number included. |
| **J6 Harvest** | Daily sweep *lists* result files changed with no finding touched (assist) | `harvest.py` *drafts* entries from result files (automate, phase 2) | Phase 1: the daily gap list (a T3 scheduled task; last run, failure chip, pause by deleting the task). Auto-drafting only if the gap list shows the agents' rule missing findings for a week. |
| **J7 Charts** | Phase 1: SVG pictures drawn from the data (`tools/learn_chart.py`) in `<img>`, data table under; chart pages in phase 2 | Phase 1: bundle the 7 pages (voice chart given its own colours), sandboxed route, `<iframe sandbox="allow-scripts">` in the panel + "Open in tab" | Phase 1: serve the six self-contained pages (and the voice chart once it defines its own colours) from one sandboxed route, shown in the expanded panel with "Open in tab"; `send()` gains a replace option (C11). SVG pictures from `learn_chart.py` come with the report pack, for pinned findings only. |
| **J8 Notes from people** | none | "+ Add note" in the tab, stored on the hub, for Hung and teammates | Phase 1: "+ Add note" (operators and admin) stores a short draft on the hub; the sync job pulls notes back to jarvis as Unchecked finding files, so the repo stays the one master. |
| **J9 Where marks live** | Keep in hub SQLite against the file checksum ("Changed" after an edit) | Keep/Flag in hub SQLite | Marks (Keep, Flag, Pin for report) live on the hub with who, when and checksum. After each push the sync job pulls them back (C9: jarvis can call the hub as admin) into `docs/learnings/marks.json`, so GitHub and the report pack know what Hung checked. |
| **J10 Who sees what** | everyone on the tailnet reads; admin keeps and pins | viewer sees only checked entries; operators add notes, export | Everyone with a role sees every entry, with Unchecked shown; admin keeps, flags and pins; operators add notes and export; the kiosk has no tab. |
| **J11 Phase-1 scope** | files, read-only tab, SVG; Keep marks *after* (but the sketch shows Keep) | Keep/Flag, Add note, export, charts all in phase 1 | Phase 1 (before 9 Dec): files + lint + seed, the tab with groups, expanded panel, Keep/Flag/Pin, Report filter and export, chart pages, manual sync. Phase 2: timer, gap list, notes if not done, SVG report figures. |
| **J12 Staleness** | Stale after 24 h; standing OK for hourly copies | Stale after 1 h; 15-min timer in phase 2 | Manual sync: always show "synced N h ago", Stale chip after 24 h. With Hung's standing OK: copy every 15 min, Stale after 1 h. Target folder `/var/lib/fred-hub/learnings/` (survives hub deploys, C10). |
| **J13 Group top line** | pinned findings, count and open count | a free-text "Best:" line per group | The top of each group shows its count, its open count and its **pinned** findings; no separate free-text summary (it would be a second, unsourced claim that goes stale). |
| **J14 Prediction** | by 8 Dec ≥ 10 summary numbers carry an L-id; ≥ 15 `learn-open` rows | ≥ 2 opens a day; Keep/Flag ≥ 50% of report picks; one export | By 8 Dec: at least 10 numbers in the 4-page summary cite an L-id; Hung opens the tab on at least 3 of the 4 days; at least half the 16 report picks are kept or flagged. Log: the new view table and the marks table. |
| **J15 Builders** | lead phase 0; A hub, B tab, C seed + tools + deploy + AGENTS rule | B1 tools, B2 hub, B3 tab, B4 sync; lead wires | Lead first: file format, 3 sample findings, lint, the `/api/learnings` contract. Then at once: **A** `fleet/hub/learnings.py` + routes + `send()` option + tests; **B** `learnings-tab.js` + `learnings.css`; **C** seed conversion + bundle/sync script + chart colours fix. Lead wires `app.js`, `hub.py`, AGENTS.md. |

## After round 2

**State.** No swap: Fable moved to Neon's grid, Neon kept it, so J1 is agreed with Fable's row format. Agreed as
proposed by both: **J2, J4, J10, J12, J13.** Both amended J3, J5, J7, J9, J11, J14 and J15 in compatible ways; the
merged texts are F1–F9 below. J8 (notes) is split. Both accepted J6 ("phase 1 gap list") but both then put the gap list
in phase 2 under J11, so F3 moves it. The lead adds three points neither memo settled: F10 (new, load-bearing), F11, F12.

**Lead's check C14** (O, `git status`, `git worktree list`, 12:16): jarvis has **13 checkouts** of this repo (main + 12
worktrees). The main checkout is on `main` with 15 uncommitted changes from other sessions, and AGENTS.md forbids
switching branches there. "One file per finding in the repo" (J4) does not yet say *which* folder ~20 sessions write
to, or how two sessions avoid taking the same L-number.

**Agreed J1 (layout).** A 3 × 2 grid of six group panels (~457 px each at 1440 px). Each row: a plain-words claim ·
the number at the right edge · where it was measured · ↺N (hover: "corrected N times; last on <date>"). Six rows, then
"N more". "Simulated" written in full; no bracket codes or short forms. *What Hung's "columns" (Q 4 Dec) loses: the six
groups are no longer side by side in one row; the synthesis shows him both.*

### Final texts for round 3 (vote Accept / Amend with exact words / Reject, plus the best argument against your vote)
| ID | From | Text |
|---|---|---|
| **F1** | J3 + both amendments | One finding = one question with one current answer. A correction adds a **version** inside that finding (date, claim, value, method, source, why it changed, who noticed). The row shows the latest version and ↺N; the expanded panel lists every version, newest first. When the question itself is dropped (e.g. Needle as the command model), the finding's status becomes **dead end** and it names the finding that took its place (`replaced_by`). Kinds: measured · decision · gotcha · dead end · open question. |
| **F2** | J5 + Neon's amendment | Required: `id`, `title`, `group`, `tags`, `kind`, `claim` (≤ 90 characters, plain words with the number), `method` (real FrED · Pi · jarvis · simulated · calculated · estimate · web), `date`, `status`, `evidence[]`, `thread`, `written_by`. Optional when they apply: `value`, `unit`, `state`, `noticed_by`, `report`, `history[]`; the lint requires `value` and `unit` for `measured`. Marks stay on the hub (F5). |
| **F3** | J6, phase fixed | **Phase 2:** a daily gap list (a T3 scheduled task listing result files changed with no finding touched; last run shown, a failure chip, delete the task to pause). Automatic drafting only if the gap list shows the agents' rule missing findings for a week. |
| **F4** | J7 + Fable's amendment | Phase 1: the six self-contained chart pages, and the voice chart once its own generator on jarvis (`voice-models/eval/make_chart.py`) defines its colours, are copied **unchanged** (the bundle step never edits a chart) and served from one isolated route, `/learnings/chart/<name>.html`, whose response carries the sandbox policy **instead of** the hub policy (a `Handler.send` option, C11). Shown in the expanded panel with "Open in tab". The panel names the chart's data file and the date the chart was built. SVG figures for the report come with the report pack in phase 2. |
| **F5** | J9 + Fable's amendment | Keep, Flag and Pin live on the hub (SQLite: who, when, the file's checksum; "Changed" after an edit) and are also written to `audit`. The sync/export step on jarvis reads them back (C9) into `marks.json` beside the findings. Agents never call the mark routes (an AGENTS.md line), because any script on jarvis is seen as Hung (C9). |
| **F6** | J8, split | "+ Add note" is **phase 2**, built only after the teammates can open the site (the Tailscale share in TODO.md) and phase 1 has shipped. Until then a thought goes to any thread, which writes the finding file. |
| **F7** | J11, both amendments | **Phase 1a** (first): finding files, lint, the 139-item seed, the AGENTS.md rule, the report pack. **Phase 1b:** the tab (3 × 2 groups; expanded panel with versions, evidence and chart), Keep, Flag and Pin, Report filter, chart pages, manual sync, view log. **Phase 2:** "+ Add note", the 15-minute timer, the gap list, SVG report figures, a kiosk view. (Flag sits in 1b: same route and table as Keep, one more button.) |
| **F8** | J14 + Fable's amendment | By 8 Dec: at least 10 numbers in the 4-page summary cite an L-id (counted by hand); Hung opens the tab on at least 3 of the 4 days; at least half the 16 report picks are kept or flagged. Opens are logged by the page's own call (`POST /api/learnings/view`), so reads by scripts on jarvis are not counted. |
| **F9** | J15, both amendments | Lead first: file format, 3 sample findings, lint, the `/api/learnings` contract and the `hub.py` wiring (routes, the `Handler.send` policy option), so only the lead edits `hub.py`. Then at once: **A** `fleet/hub/learnings.py` + `fleet/tests/test_learnings.py`; **B** `fleet/hub/static/learnings-tab.js` + `learnings.css`; **C1** seed from the compute survey (76); **C2** seed from the fleet survey (63); **D** `tools/learnings/` (lint, bundle, report pack), `deploy/sync_learnings.sh`, the voice chart generator fix. Lead wires `app.js`, `index.html`, AGENTS.md. |
| **F10** | new (C14) | Every session writes findings to **one folder on jarvis**, by absolute path, whatever checkout it runs in. Option A: a plain folder outside git (e.g. `/mnt/models/fred-llm/learnings/`) as the live master, copied into the repo by pull request when Hung asks. Option B: one dedicated worktree on its own branch (e.g. `.claude/worktrees/learnings`, branch `hung/learnings`) that nothing else edits; commits and the pull request come from there when Hung asks. Either way, `tools/learnings/new_finding.py` makes a new file by taking the next free L-number with an exclusive create, so two sessions can't take the same id. Lead recommends B (one place, history kept, GitHub only when Hung asks). |
| **F11** | new (detail) | Panels 3 wide when each holds about 60 characters on one line (window ≥ ~1240 px), 2 wide from 900 px, 1 below 900 px (the site's existing breakpoint in `fred.css`). |
| **F12** | Fable's concern 7 | The tab's header line reads "<kept> kept of <total> · <open> open · synced <N> h ago"; Unchecked is a filter button, not the headline number. |

## After round 3 (final): nothing open between the seats
| ID | Fable (r3) | Neon (r3) | Result |
|---|---|---|---|
| F1, F3–F8, F11, F12 | Accept | Accept | **Agreed** as written. |
| F2 Fields | Amend: top-level fields are the latest version; `history[]` holds only earlier versions; the lint refuses a history entry dated after the top-level `date` | Amend: add `replaced_by` to the optional fields | **Agreed, merged:** the two additions don't touch each other, and each seat accepted the base text. |
| F9 Builders | Amend: lint is the lead's; C1 takes L-001–L-099, C2 L-100–L-199; each seeder folds its correction chains; the lead merges chains that cross both surveys | Amend: lint is the lead's; `new_finding.py` goes to D; C1 L-001–L-076, C2 L-077–L-139 | **Agreed** on lint and `new_finding.py`. *Settled by the lead:* Fable's id blocks, because folding chains into versions makes the final counts unknown in advance; exact ranges would leave gaps anyway or overflow. |
| F10 One folder | Option B, plus: a fixed path outside `.claude/worktrees/` and `.t3/worktrees/`; the sync step keeps the last 20 dated copies as an undo | Option B, at a fixed path not in an auto-cleaned folder | **Agreed: Option B** with Fable's two additions (Neon raised the same path risk). |

No swaps in round 3. Rounds: 3 (stopped early: nothing open but Hung's own choices). Left for Hung (SYNTHESIS §3):
the 3 × 2 grid against his word "columns" (taste: shown in the mockup), a standing OK for the 15-minute copy to host-pi
(phase 2), when to build, and the Tailscale address on today's Team tab (C13, a separate item).

# Follow-up ledger (six columns, implementation, the learning lines)
Hung, 4 Dec ~13:00: "six columns, also run council on this for proper design, implementation, and practicality of the
learning lines" (Q). Seats: Fable and Neon (Luna still out). Fable hit the account's 5-hour limit during F1 and was
resumed after the 13:10 reset (same agent).

## Lead's checks after F1 (O, mockup.html in Chromium, 4 Dec ~13:35)
- **C15** Six three-line cards (79 px) under a two-line column header end at about y 759 at 1440 × 900, under the voice
  bar at y 850: six cards fit; seven would end near 838.
- **C16** Every proposed column name fits on its own line: widest "Processors, heat" 127 px of 192 px at 1440 (146 of
  227 at 2560); "FrED and safety" 119; "Pis and method" 111.
- **C17** Widening `#page` for the Learnings tab only would move the header, STOP ALL and the tab row, which sit inside
  `#page` (`index.html`), so the page would jump when switching tabs. At 2560 a `min(126rem, 96vw)` page gives ~365 px
  columns; at 1920 only ~289 px.
- **C18** Agreed point A7 said every model-written finding shows Unchecked until Keep; both seats now limit Keep to the
  report picks. That changes A7, so it is voted below (G7), not assumed.

## Agreed in F1 (both seats, no vote needed)
| ID | Point |
|---|---|
| H1 | Six columns stay (Hung's choice); short names; the count goes on its own second header line. |
| H2 | A card's title is at most 40 characters and never repeats the number; plain units (tokens/s, °C, mm), no short forms. |
| H3 | The tab's header line counts report picks kept: "12 of 16 report picks kept · 139 findings · 13 open · synced 2 h ago". |
| H4 | Keep is asked only for report picks, not for all ~30 findings a day. |
| H5 | One capture rule in AGENTS.md, ≤ 8 lines; agents look for an existing finding first and add a version; never press Keep, Flag or Pin. |
| H6 | The expanded view stays full width above the board; under 900 px it opens in place. |
| H7 | Phase 1a (files, lint, capture tool, seed, rule, report pack) comes first; chart frames move to phase 2. |
| H8 | Verdict on the whole: good with changes. |

## Follow-up texts for round F2 (vote Accept / Amend with exact words / Reject, plus the best argument against your vote)
| ID | Fable F1 | Neon F1 | Text to vote on |
|---|---|---|---|
| **G1 Names** | Models · Pi cluster · Processors, heat · FrED and safety · Voice and UI · Pis and method | MODELS · PI CLUSTER · PROCESSORS · FRED SAFETY · VOICE & UI · PIS & SETUP | **Models · Pi cluster · Processors, heat · FrED and safety · Voice and UI · Pis and method** (all fit, C16; "and" reads plainer than "&"). |
| **G2 Card order** | number first: line 1 = lamp · bold number and unit · where; lines 2–3 = title · ↺N | title first (2 lines), then a footer: bold value · where · ↺N | **Number first.** Line 1: lamp · bold number and unit · where measured (right). Lines 2–3: the title, then ↺N. Every number sits at the same place in every column, so the eye runs down one edge. |
| **G3 No number** | one fixed word by kind: Decided · Trap · Dead end · Open | a bold verdict of ≤ 18 characters ("Default off") | **The number slot holds one fixed word by kind when there is no number: Decided · Trap · Dead end · Open.** A short verdict, if useful, goes in the title (≤ 40). No made-up numbers. |
| **G4 Which cards** | 6: up to 3 pinned, then 1 open question, then the newest changes; flagged leave the first six | 5: pinned, open or flagged, newest change | **Six cards** (they fit, C15): up to 3 pinned, then the newest open question, then the newest changes. A flagged finding drops out of the six and sits under the Flagged filter. Then "N more". |
| **G5 Widths** | 6 from 1340 px; 3 × 2 from 900; 1 below 900, names as buttons | 6 from 1280 px; 3 from 900; 1 below 900, opens in place | **Six columns from 1320 px** (each ≥ ~200 px, ~28 characters); **three columns in two rows from 900 px**; **one column below 900 px** with the group names as buttons and findings opening in place. |
| **G6 Big monitor** | keep 92rem (261 px at 2560, same text as a laptop) | widen the Learnings page to min(126rem, 96vw) from 1920 px (~365 px) | **Keep 92rem in phase 1b**: widening one tab moves the header and tabs (C17). Revisit after Hung has used it on the 27-inch monitor. |
| **G7 Marks** | Keep only report picks; every other finding stays honestly marked unchecked | dots only on report picks and edited kept cards; others quiet, "model-written" when opened | **Lamps: hollow grey = written by a model, not checked; hollow violet = a report pick waiting for Keep; filled = kept; amber = flagged.** Only violet asks for Hung's press. This replaces A7. |
| **G8 Capture tool** | one `log.py` at a fixed path (find, add-version, new) that runs the lint as it writes; replaces `new_finding.py` | `new_finding.py --search`, then `lint.py` before finishing | **One tool, `~/fred-learnings/tools/learnings/log.py`, with `find`, `new` and `add-version`; it runs the lint on every write and refuses a bad line.** It takes the next L-number by exclusive create (F10). |
| **G9 The rule** | 5 bullets; at most 3 findings a turn; end every reply with "Learning log: L-nnn added / updated / nothing new" | 5 bullets; at most 2 a turn; run the lint before finishing | The rule as written in roundF1-fable.md §3, with **"at most 2 findings a turn"**, and the last line of every reply: **"Learning log: L-nnn added", "… updated", or "Learning log: nothing new"** (a missing line shows a skipped rule). |
| **G10 Reaching every model** | one tool at a fixed path; the lead puts the rule in every brief until each branch has it | merge into `main` AGENTS.md, pull into the worktrees | **All three:** the rule goes into AGENTS.md on `main` and is merged into each active branch when that branch next takes `main`; the lead adds it to every brief meanwhile; Claude sessions already have the memory note. |
| **G11 Lint failures** | the tool refuses at write time | the sync skips invalid files, writes `sync-errors.json`, shows a warning chip | **Both:** `log.py` refuses a bad line at write time; the sync step never copies a file that fails the lint (the others still copy) and the header shows "2 findings held back". Privacy checks stay fail-closed. |
| **G12 Before 9 Dec** | phase 1a alone is the minimum; the tab only if it takes nothing from the experiments | phase 1a plus a thin six-column tab | **Phase 1a first and alone is the minimum. The thin tab (cards, expanded view, Keep and Pin, Report and Flagged filters, manual sync, the one-line view log for the prediction; no charts, no timer) follows before 9 Dec only if Hung says it takes nothing from the experiments.** |

## After F2 (final): nothing open between the seats
| ID | Fable (F2) | Neon (F2) | Result |
|---|---|---|---|
| G1, G2, G3, G5, G6, G8, G10, G11 | Accept | Accept | **Agreed** as written. |
| G4 Which cards | Amend: the top slots are report picks (Hung's pins, or the survey's suggestions until he pins) | Accept | **Agreed, merged:** a clarification; the page has one pin, "Pin for report". |
| G7 Marks | Accept | Amend: violet also marks a kept finding edited since Keep | **Agreed, merged:** Neon's addition keeps F5's "Changed after an edit". Fable's colour-alone worry is met by words in the hover and the expanded view. |
| G9 The rule | Amend: cap 2, and the last line says "N more waiting" | Amend: 6-line text, last line mandatory (comma-separated if two), limits up front | **Agreed, merged** into one text (SYNTHESIS §10). *Settled by the lead:* the last line is required in replies to Hung, not in a helper agent's or council seat's report (Neon's own objection: noise and fixed-format replies). |
| G12 Before 9 Dec | Accept | Amend: Flag in the thin tab, so the Flagged filter has a button | **Agreed, merged:** F7 already had Flag in phase 1b; G12's text had dropped it. |

*Also settled by the lead:* "Works" and "Fails" join the fixed words for yes-or-no results that have no number (the
mockup's "Trixie runs the stock FrED software" had no honest slot), and the "Unchecked" filter becomes "Flagged"
(G7 makes Keep a report-pick step; G12 names the Flagged filter). No swaps. Rounds F1–F2 done.

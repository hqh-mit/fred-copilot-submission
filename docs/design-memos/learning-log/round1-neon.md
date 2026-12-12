# Learning Log Tab — Round 1 (Neon)

Tags: **O** observed, **Q** Hung's words, **A** assumed. Design only; no build, deploy, or push.

## (a) Verdicts on Hung's Ideas 1–7 (Q, 4 Dec 2026)

1. **New site tab:** *Good with changes.* Add `Learnings` to `TABS` (`fleet/hub/static/app.js:10-15`, O) so teammates share one tailnet URL with `STOP ALL` and voice bar intact (`index.html:23,32`, O). Change: omit on 800×480 kiosk (`kiosk.html`, O), which stays *operate*-only (`PRODUCT.md`, O).
2. **Logs across threads:** *Good with changes.* 31% of 139 learnings are partly/wholly chat-only (`BRIEF.md:148`, O). Change: log settled claims (not chatter), plus notebooks, reports, and teammate WhatsApp/Doc work (`threads-fleet.md:247`, O).
3. **Results & visuals:** *Good with changes.* 7 HTML charts exist on jarvis (~270 KB, C4 O). Change: ship self-contained copies + raw CSV/JSON to host-pi and patch `voice-models/eval/chart.html`'s missing theme colours (C4, O).
4. **Compact & expandable:** *Good.* Matches Jarvis Dash density (`DESIGN.md`, O) and Hung reading one point at a time (Q 1 Dec, `BRIEF.md:129`).
5. **Learning-log view:** *Good.* Centres the 42 correction chains (`BRIEF.md:151`, O), basis tags, and draft-until-Keep review (Q 2 Dec, `BRIEF.md:124`).
6. **Subsystem columns:** *Good with changes.* `#page` caps usable width at ~88rem on 1440 px and 2560 px (C5, O); 7–8 columns squeeze to 25–29 chars/line while raw survey counts span 1–20 (`BRIEF.md:143`, O). Change: **6 balanced tracks** in a **3-column × 2-row grid** (~450 px/col) with focus pills.
7. **Council design:** *Good.* Catches security, privacy, and staleness traps before building with 5 days left (`AGENTS.md:8`, O).

## (b) Answers to Questions 2–9

**Q2. What counts as a learning.** A claim that changed what the team believes, builds, or runs, backed by evidence or a ruling—not status lines or to-dos (`TODO.md`, O). Six kinds (`BRIEF.md:140`, O): `measured`, `correction`, `gotcha`, `decision`, `hypothesis`, `dead-end`. Required fields in `docs/learnings/entries.json` (JSON = structured text file): `id`, `title` (≤55 chars), `metric` (value+unit+method), `kind`, `track` + `also`, `basis` (`real-fred`|`pi`|`jarvis`|`simulated`|`estimate`|`web`), `status` (`current`|`superseded`|`open`|`not-deployed`), `review` (`draft`|`checked`|`flagged`), `replaces`/`replaced_by`, `date` (EST), `who_triggered` (Hung's question/rationale, `threads-compute.md:102`, O), `source_thread`, `evidence` (bundled files/charts + muted jarvis path), `report_pick`.

**Q3. Layout.** Six tracks from the 15 survey subsystems (`BRIEF.md:143-146`, O): **Models & Bench** (17), **Pi Cluster & Compute** (36), **Hardware & Thermal** (24), **Safety & Fault Sim** (14), **Voice & Fleet UI** (14), **Ops, Net & Method** (34). At 1440+ px: 3-column × 2-row panel grid (`.pnl`). Each column top pins track name, active/draft counts, and 1-line **Current Best Answer**. Compact rows show 1 line (`[kind] claim + metric + basis`), capped at 6/col with `+N more` and `Superseded (K)` toggles—keeping 36-entry and 1-entry tracks balanced. Cross-cutting items live in 1 `track` and link via `also`. **Expanded view:** clicking a row opens a full-width **Inspector panel** pinned above the grid (no modal pop-up, `DESIGN.md:9` O; ~1,400 px wide for charts, with Prev/Next/Close). **Phone (<900 px):** 1 column, inline expand, 44 px targets (`DESIGN.md:12`). **Kiosk:** omitted.

**Q4. Sources & upkeep.** Fixes scattered notes (LENS R1) and zero writer time (R2): (1) *Agent inbox (assist):* 5-line `AGENTS.md` rule has agents drop draft JSONs into `docs/learnings/inbox/` at turn end—capturing the 31% chat-only learnings live; (2) *Harvester (automate):* `tools/learning_log/harvest.py` extracts drafts from `NOTEBOOK.md`, `RESULTS.md`, `REPORT.md`, `COMPARISON.md`, `SYNTHESIS.md`, `DECISIONS.md`, `KB/*.md`; (3) *Quick note (manual):* inline **+ Note** (`POST /api/learnings/note` → SQLite `learning_notes`) for Hung/teammates without Git. Drafts show a violet `DRAFT` chip until Hung (`admin`) clicks **Keep**/**Flag** (`POST /api/learnings/review`, Q 2 Dec). Setting `replaces:[old_id]` makes `tools/learning_log/build_bundle.py` mark `old_id` `superseded`, back-link `replaced_by`, and move it under `Superseded (K)`—preventing old numbers showing as current; overlapping active metrics warn at build time.

**Q5. Evidence & charts.** `build_bundle.py` bundles all 7 charts and injects Jarvis Dash CSS variables into `voice-models/eval/chart.html` (C4, O). Because main hub CSP (browser security rule) blocks framing (`frame-ancestors 'none'`, `hub.py:268`, C2 O), `fleet/hub/learnings.py` serves charts at `GET /learnings/chart/<id>.html` with the C3 sandboxed header (`sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:`, O), embedded via `<iframe sandbox="allow-scripts">` (isolated mini-page) plus "Open chart". Static SVGs (vector drawings) use `<img>` under main CSP (C1, O). Raw CSV/JSON (≤2 MB/file for SD safety) serves at `/learnings/data/<file>`. Jarvis paths and T3 threads show as muted metadata + Copy button, never broken links.

**Q6. Jarvis → host-pi.** Master file is `docs/learnings/entries.json` on jarvis (committed/pushed only when Hung asks, `AGENTS.md:31`, O). Rather than restarting the hub (`deploy_fleet.sh:432`, O), `deploy/sync_learnings.sh` pushes `bundle.json`, `meta.json`, `charts/`, `data/` via SSH atomic swap (`deploy_fleet.sh:449`, O) to `/var/lib/fred-hub/learnings/`. Phase 1 is manual; Phase 2 adds a 15-min `systemd` timer (Linux scheduled job, `AGENTS.md:98`) after Hung's standing OK. If `synced_at` >1 h or `last_error` is set, the header shows dashed grey `Stale` (`DESIGN.md:10`) or amber `Sync failed` while keeping existing entries readable. Pause: `~/.config/fred-learnings/PAUSED` (or `systemctl --user stop`), shown as `Paused`.

**Q7. Privacy & roles.** `hub.py:60-70` (O): `admin` (Hung) reads, Keeps/Flags, tags report picks, exports; `operator` (teammates) reads, downloads data, adds notes, exports; `viewer` sees only `checked` entries; `kiosk` hides tab. `tools/learning_log/sanitize.py` uses regex (pattern checks) and **fails the build** on `100.x.x.x` Tailscale IPs (preventing the leak in `today-team-1440.png`, O), emails, secrets, `fred-pi-access.md` links, GPQA questions, or `modulo` paths. **Choice + cost:** 100% team-safe log omits ~2 personal jarvis notes to eliminate GitHub/teammate leak risk.

**Q8. Final report (65/100 rubric, 9 Dec).** `Report (16)` filters both surveys' top-8 lists (`BRIEF.md:168`, O). `GET /api/learnings/export` outputs: (1) 4-page Markdown outline by Rationale/Evidence/Data with `Measured`/`Simulated` tags and correction chains; (2) `.zip` of raw CSV/JSON; (3) AI-use disclosure (model drafts vs Hung-caught fixes + `BUILD_TIMES.md`).

**Q9. Phasing, file split, risks, prediction.**
- **Ph 1 (before 9 Dec):** seed 139 entries/42 chains/7 charts; tab, Inspector, Keep/Flag, +Note, Export, manual `sync_learnings.sh`, `AGENTS.md` rule. **Ph 2 (after):** 15-min timer + thread-delta harvester.
- **Parallel split (`AGENTS.md:122`):** B1 `tools/learning_log/{schema,sanitize,build_bundle,test_learning_log}.py`, `docs/learnings/entries.json`; B2 `fleet/hub/learnings.py`, `fleet/tests/test_learnings.py`; B3 `fleet/hub/static/{learnings-tab.js,learnings.css}`; B4 `deploy/sync_learnings.sh`; Lead wires `hub.py`, `app.js`, `index.html`, `deploy_fleet.sh`, `AGENTS.md`.
- **Top 3 risks:** (1) draft flood; (2) unlinked corrections; (3) secret/IP leak.
- **Prediction + log:** Hung opens the tab ≥2×/day before 9 Dec, Keeps/Flags ≥50% of report picks, and exports once—measured by SQLite table `learning_views(ts,user,role,action,entry_id)` in `hub.sqlite` (`LENS.md:24`, O).

## (c) ASCII Sketches (1440 px Compact & Expanded Inspector)

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│[FC] FrED Copilot·5/5 online·all idle                            Hung·admin [STOP ALL]│
│[Fleet][Control][FrED][Team][Learnings*]                                              │
├──────────────────────────────────────────────────────────────────────────────────────┤
│LEARNINGS·139 active·12 drafts·Synced 4m [All 6*][Report(16)][Drafts][+Note][Export]  │
├───────────────────────────┬───────────────────────────┬──────────────────────────────┤
│MODELS & BENCH       17 2d │PI CLUSTER & COMPUTE 36 4d │HARDWARE & THERMAL      24 2d │
│Best:Tree 46/50; 27B T3    │Best:9B 3c@1.6GHz 2.32t/s  │Best:hung-pi hot; Biot 0.03   │
│[MEAS]Tree 46/50 v 27B SIM │[CORR]9B 3c@1.6 2.32t/s[C] │[MEAS]hung-pi 84.2C 45%   [C] │
│[MEAS]Voice 27B+veto91%[C] │[MEAS]Swift 27B 1.13t/s DRF│[CORR]Short therm->0C on   PI │
│[+15 more][Superseded(5)]  │[+34 more][Superseded(14)] │[+22 more][Superseded(6)]     │
├───────────────────────────┼───────────────────────────┼──────────────────────────────┤
│SAFETY & FAULT SIM   14 1d │VOICE & FLEET UI     14 1d │OPS, NET & METHOD       34 2d │
│Best:3 rules catch 20/20   │Best:base.en 2.9s; no leak │Best:eduroam MTU 1100; 1 Q    │
│[MEAS]3 rules 20/20    SIM │[GOTC]SPI fd leak->1.5h PI │[GOTC]eduroam>1200B->MTU1100  │
│[MEAS]Late heat->148C  SIM │[CORR]Warm base.en 2.9s PI │[CORR]Plateau <0.08C/8m  DRF  │
│[+12 more][Superseded(4)]  │[+12 more][Superseded(4)]  │[+32 more][Superseded(9)]     │
├───────────────────────────┴───────────────────────────┴──────────────────────────────┤
│[Talk][Pick FrED v][Type command or question...      ][Send]|Voice:Off|Speak:On [Open]│
└──────────────────────────────────────────────────────────────────────────────────────┘
```
*(Legend: `SIM` simulated, `DRF` violet draft, `[C]` chart, `2d` drafts.)*

**Expanded Inspector (pinned above grid on clicking `9B 3c@1.6 2.32t/s`):**
```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│[CORRECTION] 3c @ 1.6 GHz beats 4c wall-clock (2.32 tok/s)         [Prev][Next][Close]│
│Pi Cluster(+Thermal)·Pi measured·Current·DRAFT·Report:Data·Trigger: Hung 4 Dec 10:17  │
│REPLACES-> "4c @ 1.5 GHz fastest, 2.54 tok/s" (06:41; timer missed 70-110 ms/tok)     │
├─────────────────────────────────────────────────┬────────────────────────────────────┤
│CHART (iframe:/learnings/chart/clock-test.html)  │EVIDENCE & ACTIONS                  │
│ tok/s ^ 3c: --o-- 2.32 (1.6GHz)                 │[Open chart][clock-data.json 42KB]  │
│       | 4c: ..x.. 2.05 (1.5GHz)                 │jarvis:q9b/pi-results/clock-...md   │
│       +---------------------------> GHz         │[Copy]·Thread: Pi GPU (4 Dec)       │
│                                                 │Admin:[Keep][Flag][x Report pick]   │
└─────────────────────────────────────────────────┴────────────────────────────────────┘
```

## (d) Automation Table

|Step|Kind|Mode|Cost if wrong|Undo|Silent failure check|Approval|Last-run / Failure / Pause|
|---|---|---|---|---|---|---|---|
|Harvest (`harvest.py`)|Gather|Auto(Ph2)|Noisy draft|Delete/Flag|`harvest_ran_at`>1h→`Stale`; 0 diff|Tell after(`DRAFT`)|`meta.harvest_ran_at`·amber `Harvest failed`·`~/.config/fred-learnings/PAUSED`|
|Agent `inbox/`|Gather|Assist|Trivial/missed|Delete file|Active threads with 0 items|Tell after(`DRAFT`)|—|
|Sanitize (`sanitize.py`)|Analyse|Auto|**High:** leak|Revert|Hard build fail + regex tests|Silent(blocks)|`meta.sanitized_at`·red `Sanitizer blocked`·never paused|
|Chain (`build_bundle.py`)|Analyse|Auto|Dual numbers|Edit `replaces`|Conflict badge + tests|Tell after|`meta.built_at`·amber `Build failed`·`PAUSED`|
|Keep/Flag/Report|Decide|Manual|Wrong claim|Toggle(audited)|Draft count high; export warns|Ask first|—|
|Sync (`sync_learnings.sh`)|Act|Manual Ph1/Auto Ph2|Stale tab|Swap `.old`|`synced_at`>1h→`Stale`; `last_error`|Ask first(OK Ph2)|`meta.synced_at`·amber `Sync failed`·`systemctl --user stop`/`PAUSED`|
|Git commit/push|Act|Manual|Unwanted push|`git revert`|`git status`|**Never** auto|—|

## (e) Source-of-Truth Table

|Screen item|Source of truth|Freshness / fallback|
|---|---|---|
|Claim, metric, basis, chain|`/var/lib/fred-hub/learnings/bundle.json`|Built from `entries.json`; empty if absent|
|Review, Report tag, notes|SQLite `hub.sqlite` (`learning_reviews`,`learning_notes`)|Immediate on POST; merged in `/api/learnings`|
|Charts & raw data|`/var/lib/fred-hub/learnings/{charts,data}/`|Hashed per build; 404→"Not bundled"|
|`Synced`/`Stale`/`Paused`|`/var/lib/fred-hub/learnings/meta.json`|Polled 60s (`team-tab.js:4`, O); `Stale`>1h|
|Counts (active/draft/conflict)|`fleet/hub/learnings.py`|Computed per `/api/learnings` fetch|
|User & role| `hub.py` `identify()` + `roles.toml` (O)|Live `/api/state` 2s (`app.js:16`, O)|

## (f) What It Removes (LENS §5 Before → After)

|Before (LENS §5)|After (Learnings tab)|Removed|
|---|---|---|
|1. Recall thread/folder (O)|Open `#learnings`, pick 1 of 6 tracks|Memory recall|
|2–3. Search ~24 threads/ask model (A/O, 2–5m)|Scan top rows or search (<15s)|Model lookup, 2–5m|
|4. Open `REPORT.md` + broken chart (O, 1–2m)|Click row→self-contained chart inline|File hunt & theme fix|
|5. Check corrections (skipped, O)|Superseded hidden; `REPLACES` inline|Stale-number errors|
|6–7. Jarvis path in Doc; WhatsApp relay (A)|Export `.md`/`.zip`; teammates browse|Dead paths & relays|

## (g) Three Likeliest Ways Hung Stops Using It (+ Log Lines)

1. **Draft overload:** noise floods drafts. *Log:* `learning_reviews` stays 0 while `bundle.json` drafts >30 for 24h.
2. **Stale after sprint:** sync stalls while threads race ahead. *Log:* `learning_views` hits 0 opens/day after `meta.synced_at` age >6h.
3. **Charts faster on jarvis:** Inspector feels cramped/missing plots. *Log:* `learning_views` has `tab_open` with <10% `expand`/`chart_open` over 3d.

## (h) Open Points

1. **Hung-only notes:** Option A 100% team-safe hub (personal notes stay in Jarvis KB) / Option B admin-only lane. **I recommend Option A**—zero leak risk for ~2 jarvis-only notes (`threads-fleet.md:140`, O).
2. **Expanded view:** Option A full-width Inspector above grid / Option B 45% side drawer. **I recommend Option A**—charts (`thread-test-charts.html`, `olmicro/results.html`) need ~900+ px without horizontal scroll.
3. **Pre-9 Dec sync:** Option A manual `sync_learnings.sh` (plus `deploy_fleet.sh` hook) / Option B 15-min timer now. **I recommend Option A** for Phase 1 (`BRIEF.md:182`), switching to B with Hung's OK.
4. **Teammate input:** Option A inline **+ Note** in SQLite / Option B GitHub PRs. **I recommend Option A**—teammates haven't used the repo yet (`LENS.md:59`, O).

# Learning Log Tab — Round 2 (Neon)

Tags: **O** observed, **Q** Hung's words (dated), **A** assumed. Design only.

## (a) Votes on J2–J15

- **J2 Groups — Accept.** Six plain-English groups in Hung's words, ~8-finding floor, smaller parts as filters (139 items, O `LEDGER.md:16`). *Against:* Splits Pi and fiber cooling unless cross-tagged.
- **J3 Corrections — Amend.** *"One finding = one question, one current answer. Corrections append a version (date, claim, value, method, source, why changed, who noticed), newest first expanded, latest plus ↺N on the row. Kinds: measured, decision, gotcha, dead end, open question."* Keeps qualitative fixes like the shorted thermistor (O `BRIEF.md:154`). *Against:* Merging findings retires one L-id.
- **J4 Master copy — Accept.** One `docs/learnings/L-<nnn>.md` per finding (`tomllib` header) prevents clashes across ~20 threads (O `LENS.md:19`); no inbox. *Against:* Parallel threads can pick duplicate numbers until lint catches them.
- **J5 Field list — Amend.** *"Required: `id`, `title`, `group`, `tags`, `kind`, `claim` (≤90 characters, plain words with number), `method` (real FrED, Pi, jarvis, simulated, calculated, estimate, web), `date`, `status`, `evidence[]`, `thread`, `written_by`. Optional: `value`, `unit`, `state`, `noticed_by`, `report`, `history[]` (lint requires `value`/`unit` for `measured`). Marks stay on the hub (J9)."* *Against:* Writers may skip `state` or `noticed_by`.
- **J6 Harvest — Accept.** Daily T3 gap list (last run, failure chip, delete to pause); auto-draft only after a week of misses. *Against:* Waits on someone to fill gaps before 9 Dec (A).
- **J7 Charts — Accept.** Serve all 6 self-contained pages plus fixed voice chart (O `BRIEF.md:107`) on one isolated route in the expanded panel with "Open in tab", replacing policy in `Handler.send` (O C11); SVGs join the report pack. *Against:* Framed pages may scroll on small screens (A).
- **J8 Notes — Accept.** Operators and admin add notes via "+ Add note"; sync pulls them to jarvis as Unchecked files. *Against:* Two-way sync adds failure paths for unverified teammate use (O `LENS.md:59`).
- **J9 Marks — Accept.** Hub SQLite stores Keep, Flag, Pin with user, time, checksum ("Changed" after edits); sync pulls them via jarvis admin access (O C9) into `docs/learnings/marks.json`. *Against:* `marks.json` lags presses between syncs.
- **J10 Roles — Accept.** All tailnet roles see every entry with `Unchecked` shown; admin keeps/flags/pins; operators add notes/export; kiosk omits tab. *Against:* Non-team viewers may misread unchecked drafts (A).
- **J11 Phase 1 — Amend.** *"Phase 1 (before 9 Dec): files, linter, 139-item seed, short `AGENTS.md` rule, tab with groups and expanded panel, Keep/Flag/Pin, Report filter/export, chart pages, manual sync (`+ Add note` if time permits). Phase 2: 15-minute timer, gap list, deferred `+ Add note`, SVG figures."* *Against:* Tight 5-day scope if seeding slips (A).
- **J12 Staleness — Accept.** Manual sync shows "synced N hours ago" (`Stale` >24 hours); after Hung's approval, 15-minute sync (`Stale` >1 hour) to `/var/lib/fred-hub/learnings/` (O C10). *Against:* 24-hour window looks fresh on a 30-file sprint day (O `BRIEF.md:86`).
- **J13 Group top — Accept.** Header shows count, open count, pinned findings; drops my free-text summary so unsourced claims cannot drift. *Against:* Unpinned groups lack a top takeaway until Hung pins entries (A).
- **J14 Prediction — Accept.** By 8 Dec: ≥10 summary numbers cite an L-id, Hung opens the tab ≥3 of 4 days, ≥half of 16 report picks kept or flagged (logged in hub view/marks tables). *Against:* Google Doc L-ids need manual counting (O `LENS.md:25`).
- **J15 Builders — Amend.** *"Lead first: schema, 3 samples, linter, `/api/learnings` contract. Parallel: **A** `fleet/hub/learnings.py` + tests; **B** `learnings-tab.js` + `learnings.css`; **C** `docs/learnings/L-*.md` seed + `tools/learnings/` + `deploy/sync_learnings.sh` + voice chart colours. Lead wires `fleet/hub/hub.py` (routes, `Handler.send` policy-replace), `app.js`, `index.html`, `AGENTS.md`."* One `hub.py` editor. *Against:* Builder A waits on Lead's wiring for chart-header tests.

## (b) J1 Final Layout

**Layout:** **3-wide × 2-high grid** of six panels (~457 px at 1440 px, O C12), capped at 6 rows plus "N more", opening one full-width expanded panel above (A5). Under 900 px (`.cols`, O `BRIEF.md:68`), one column, inline expand, 44 px buttons (A6).

**Strongest point:** Double the width (~72 vs. ~34 characters/line, O C12) lets Hung scan plain words and full units without 3-line towers or shorthand—even at 2560 px (`#page` stays 92rem, O C5).

**Plain-word rows:**
- `Qwen 9B on 4 Pis: 3 cores at 1.6 GHz is fastest — 2.33 tokens per second (Pi, ↺5)`
- `Shorted thermistor reads 0 °C, drives heater full on (Simulated)`
- `Decision tree beats every Pi-sized model — 46 of 50 (Simulated, ↺1)`

## (c) Concerns with Fable's Plan and Fixes

1. **Six ~222 px columns (O C12):** 3-line cards, clipped headers (`round1-fable.md:96-106`, O). *Fix:* 3 × 2 grid.
2. **Syncing into `/opt/fred-fleet/docs` (`round1-fable.md:67`, O):** Wiped on deploy (O C10). *Fix:* `/var/lib/fred-hub/learnings/`.
3. **Deferring Keep and 7 charts (`round1-fable.md:62,84`, O):** Delays Hung's approval pattern (Q 2 Dec, `BRIEF.md:124`) and ~297 KB of charts (O C12). *Fix:* Ship both in Phase 1.
4. **18 required fields and value-only `history[]` (`round1-fable.md:26-31`, O):** Friction and lost wording. *Fix:* J3, J5 amendments.

## (d) Revised Plan & (e) Checks C10 and C11

Master files live in `docs/learnings/L-<nnn>.md` with history (J3–J5). `tools/learnings/` validates, fails closed on private details (A10), fixes voice-chart colours, and builds `bundle.json`, `meta.json`, charts, and small data files. `deploy/sync_learnings.sh` copies them atomically to `/var/lib/fred-hub/learnings/` without restart—required by **C10** because `copy_code` (`deploy/deploy_fleet.sh:432-453`, O) wipes `/opt/fred-fleet/{fleet,deploy,docs}` on every hub deploy—then pulls `marks.json` and notes via jarvis admin access (O C9).

`fleet/hub/learnings.py` serves `/api/learnings`, review/note/export routes, SQLite `learn_marks`/`learn_views`, and `/learnings/chart/<id>.html`. Under **C11** (O `LEDGER.md:12-15`), a second security-policy header cannot loosen `CSP` (`fleet/hub/hub.py:268`, O), so `Handler.send` (`fleet/hub/hub.py:281-291`, O) needs a `csp` option to **replace** the policy on the chart route. `learnings-tab.js` renders the 3 × 2 plain-word grid, pinned headers, Report filter, and expanded panel.

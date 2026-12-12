# Learning Log Tab — Round 3 (Neon)

Tags: **O** observed, **Q** Hung's words (dated), **A** assumed. Design only; no new topics. Layout J1 is agreed: 3 × 2 panels, plain-word rows (O `LEDGER.md:78-81`).

- **F1 — Accept.** One question per file with dated versions inside (wording, number, method, source, reason, who noticed) prevents conflicting current answers; **dead end** plus `replaced_by` retires dropped paths cleanly. *Against:* Editing an older file adds a lookup step over writing a new file (A).

- **F2 — Amend.** *Replace with:* "Required: `id`, `title`, `group`, `tags`, `kind`, `claim` (≤ 90 characters, plain words with the number), `method` (real FrED · Pi · jarvis · simulated · calculated · estimate · web), `date`, `status`, `evidence[]`, `thread`, `written_by`. Optional when they apply: `value`, `unit`, `state`, `noticed_by`, `report`, `history[]`, `replaced_by`; the checker requires `value` and `unit` for `measured`. Marks stay on the hub (F5)." Adds `replaced_by` required by F1 (O `LEDGER.md:86-87`). *Against:* Another optional field adds one more format case to keep consistent (A).

- **F3 — Accept.** Putting the daily gap list in Phase 2 keeps the five-day sprint focused, and requiring a week of missed findings before auto-drafting limits draft clutter (O `LEDGER.md:42`). *Against:* Before 9 Dec, nothing catches a session that skips the `AGENTS.md` rule (A).

- **F4 — Accept.** Copying the six self-contained charts unchanged—and the voice chart once `voice-models/eval/make_chart.py` defines its colours (O `AGENTS.md:79-80`)—on `/learnings/chart/<name>.html` with a replaced security policy (O C11) ships existing plots with data file and build date. *Against:* Seven standalone pages look less uniform than redrawn charts (A).

- **F5 — Accept.** Storing Keep, Flag, and Pin in the hub database (who, when, fingerprint, "Changed" on edit) plus `audit`, pulling them into `marks.json` beside the findings, and banning agent mark calls in `AGENTS.md` addresses jarvis acting as Hung (O C9). *Against:* A rule is not a technical lock against jarvis scripts (O C9).

- **F6 — Accept.** Moving "+ Add note" to Phase 2 keeps finding text one-way (jarvis to hub) while teammates still lack site access (O `round2-fable.md:15`), avoiding a write route and reverse sync before 9 Dec. *Against:* Hung cannot jot a thought directly on the page and must tell a thread instead (A).

- **F7 — Accept.** Splitting Phase 1a (files, checker, 139-item seed, `AGENTS.md` rule, report pack) from 1b (tab, Keep/Flag/Pin, Report filter, charts, manual sync, view log) delivers report data early and adds Flag cheaply beside Keep. *Against:* Two Phase-1 stages add an extra check-in during a five-day build (A).

- **F8 — Accept.** Tracking ≥ 10 summary L-ids (by hand), visits on ≥ 3 of 4 days, and ≥ half of 16 report picks kept or flagged tests real use; page-sent pings (`POST /api/learnings/view`) exclude jarvis scripts (O C9). *Against:* A view-log route adds hub code only for a four-day check (A).

- **F9 — Amend.** *Replace with:* "Lead first: file format, 3 sample findings, checker (`tools/learnings/lint.py`), the `/api/learnings` contract and the `hub.py` wiring (routes, the `Handler.send` policy option), so only the lead edits `hub.py`. Then at once: **A** `fleet/hub/learnings.py` + `fleet/tests/test_learnings.py`; **B** `fleet/hub/static/learnings-tab.js` + `learnings.css`; **C1** seed compute survey (`L-001`–`L-076`); **C2** seed fleet survey (`L-077`–`L-139`); **D** `tools/learnings/` (`new_finding.py`, bundle, report pack), `deploy/sync_learnings.sh`, the voice chart generator fix. Lead wires `app.js`, `index.html`, AGENTS.md." Removes duplicate `lint` ownership, assigns F10's `new_finding.py` to **D**, and splits IDs so **C1**/**C2** cannot clash (76 + 63 = 139, O `LEDGER.md:16,94`). *Against:* Five parallel builders risk style drift unless the lead's three samples are exact (A).

- **F10 — Accept (Option B).** Use one dedicated worktree on branch `hung/learnings` at a fixed path, with `new_finding.py` claiming the next L-number via exclusive file creation. Option B beats Option A by keeping one master copy in git (no two-copy drift), protecting `main`'s 15 uncommitted edits (O C14), preserving edit history when sessions append F1 versions, and committing or opening a pull request only when Hung asks (O `AGENTS.md:31`). *Against:* A dedicated worktree can lag behind `main` or be removed if placed in an auto-cleaned folder (A).

- **F11 — Accept.** Stepping from 3 panels wide (≥ ~1240 px) to 2 (from 900 px) to 1 below the site's 900 px cutoff (O `fleet/hub/static/fred.css:94`) keeps 60-character rows legible on narrower screens. *Against:* At 900–1239 px, a 2 × 3 stack needs scrolling and loses the all-six overview (A).

- **F12 — Accept.** Showing `<kept> kept of <total> · <open> open · synced <N> h ago` reports progress plainly without making a newly seeded log look broken, while `Unchecked` stays one press away as a filter. *Against:* Quick readers may miss unreviewed volume unless they compare `kept` to `total` (A).

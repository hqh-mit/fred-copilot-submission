# Learning log tab: round 2, Fable

Tags: **O** observed, **Q** Hung's words, **A** assumed. Read: `round1-neon.md`, `LEDGER.md`. Nothing built or run.

## (a) Votes on J2–J15

| ID | Vote | Exact words if amended, or reason | Best argument against my vote |
|---|---|---|---|
| J2 Groups | Accept | — | "FrED machine and safety" holds 31; Neon's separate safety group reads cleaner for the report. |
| J3 Corrections | Amend | Add: "When the question itself is dropped (e.g. Needle as the command model), the finding's status becomes **dead end** and it names the finding that took its place (`replaced_by`)." | An agent must read the old file before correcting it; a new linked entry is easier to write. |
| J4 Master copy | Accept | — | 139 small files are harder to check in bulk than one JSON file with a strict format. |
| J5 Fields | Accept | — | 18 fields is a lot for an agent to fill; half will be empty in the seed. |
| J6 Harvest | Accept | — | A gap list is one more list nobody reads. |
| J7 Charts | Amend | Replace "once it defines its own colours" with "after its own generator script on jarvis is fixed to define its colours; the bundle step never patches a chart". Add: "The panel names the data file and the date the chart was built." | Seven pages in seven styles sit badly in a calm panel; redrawn SVGs would match. I drop my round-1 SVG tool from phase 1: the pages exist and C11 proved the route. |
| J8 Notes | Reject for phase 1 | No teammate can open the site yet (O, fleet survey thread 8); TEAM.md is "?" for all four (O, LENS). It adds a write route, a second place where text starts, and a pull-back job, five days before the deadline. Phase 2. | Hung at the page has nowhere to put a thought. (He can say it to any thread, which then writes the file.) |
| J9 Marks | Amend | Add: "The pull is a read of the hub, done by the export step on jarvis. Agents never call the mark route (an AGENTS.md line): C9 shows any script on jarvis acts as Hung, so the hub cannot tell an agent's Keep from his. Every mark is written to `audit`." | A rule is not a lock; only a press on the page from another device would be. |
| J10 Who sees | Accept | — | A stranger on the tailnet reads unchecked model text. |
| J11 Scope | Amend | "Phase 1a (first): files, lint, seed, report pack. Phase 1b: the tab with groups, expanded panel, Keep and Pin, Report filter, chart pages, manual sync. Phase 2: Flag, notes, timer, gap list." | Splitting 1a from 1b costs a second round of checking. |
| J12 Staleness | Accept | — | A 15-minute copy puts unreviewed text on the shared page fast. |
| J13 Top line | Accept | — | A one-line "best answer" is what a visitor wants first. |
| J14 Prediction | Amend | Add: "Opens are logged by the page's own call (`POST /api/learnings/view`), so reads by scripts on jarvis (C9) are not counted." | More code for a log only the lead reads. |
| J15 Builders | Amend | Split C: "**C1** seed conversion, compute survey (76); **C2** seed conversion, fleet survey (63); **D** sync script and the voice chart fix." | Two seeders may fill fields differently; the lead's 3 samples must be exact. |

## (b) J1: my final layout

I change my vote to **Neon's 3 × 2 grid of six panels**, with my row format. Six narrow columns give about 34
characters a line (O, C12), so a plain-words claim wraps to three lines and the numbers land at different heights.
A 457 px panel fits the claim on one line with the number at the right edge.

**Strongest point:** every number sits in the same place, so the eye runs down the right edge of a panel.

A row has four parts: claim · number · where measured · times corrected. No bracket codes, no short forms:

```
┌ PI CLUSTER MODEL · 20 findings · 2 open ───────────────────────────┐
│ 9B model on 4 Pis: 3 threads is fastest     2.33 tokens/s  Pi   ↺5 │
│ 27B at 3.5 bits, with 2 guesses ahead       1.13 tokens/s  Pi   ↺2 │
│ First word after a 920-token prompt         3.8 min        Pi   ↺1 │
│ [17 more]                                                          │
└────────────────────────────────────────────────────────────────────┘
```
Hover on ↺5 reads "corrected 5 times; last on 4 Dec". "Simulated" is written in full. What Hung's "columns" (Q
4 Dec) loses: the six groups are no longer side by side in one row. If he prefers that, the lead's two screenshots
settle it.

## (c) Concerns with Neon's plan, each with a fix

1. **Corrections as separate linked entries.** The 9B speed would be six entries; one missing `replaces` link shows
   two "current" numbers, the worst outcome in the brief. Fix: J3.
2. **Rows like `[CORR]9B 3c@1.6 2.32t/s[C] DRF`.** Not plain words, and a violet chip adds a colour outside
   DESIGN.md's state colours (A, not checked against the palette). Fix: the row above; "Unchecked" as a word.
3. **"Best:" line per group.** A second, unsourced claim. Fix: J13.
4. **Export from the hub** (`GET /api/learnings/export`, a zip of data). host-pi holds only the copied small files;
   the full data is on jarvis. Fix: `tools/learn_report_pack.py` runs on jarvis and reads marks from the hub (J9).
5. **`harvest.py` drafting entries by itself** feeds Neon's own first risk, the draft flood. Fix: J6.
6. **Viewers see only checked entries.** That makes Keep a publishing gate and Hung the bottleneck. Fix: J10.
7. **"Unchecked 131" as the first number on the page** reads as "don't trust this". Fix: the header says
   "8 kept of 139"; Unchecked is a filter, and report picks are kept first.

## (d) Revised plan

- **Content:** `docs/learnings/L-<nnn>.md`, one finding each, versions inside (J3–J5). `tools/learnings_lint.py`
  fails closed. Seed from the two surveys.
- **Page:** `fleet/hub/static/learnings-tab.js` and `learnings.css`; 3 × 2 panels; six rows then "N more"; search
  box; filters All, Report, Changed this week, Open, Unchecked; one full-width panel above for the open finding,
  with its versions, chart frame and evidence rows.
- **Hub:** `fleet/hub/learnings.py` (`load_findings`, `learnings_payload`, chart and file routes, marks table, view
  log); `Handler.send` gains a replace-policy option (C11). Content is read from `/var/lib/fred-hub/learnings/` (C10).
- **Sync:** `deploy/sync_learnings.sh`, manual; header shows "synced N h ago" and Stale (J12).
- **Report:** `tools/learn_report_pack.py` on jarvis: pinned findings, data files, AI-use counts.
- **Not in phase 1:** notes, Flag, timer, gap list, kiosk, redrawn SVG figures.

## (e) Clarification

My round 1 contradicted itself: the phasing said Keep marks come "after", the sketch showed Keep and an Unchecked
count. The sketch showed the end state without saying so. I now mean: **Keep and Pin are in phase 1** (phase 1b
above). They are agreed (A7), and the AI-use counts in the report pack need them. Flag waits for phase 2.

# Learning log tab: user lens (big form)

Tags: **O** observed, **Q** Hung's words, **A** assumed. Local times. Design: [SYNTHESIS.md](SYNTHESIS.md); evidence: [BRIEF.md](BRIEF.md) §2.

## Top block
- **Real case:** 3 Dec 2026, 20:04–20:19: 11 chat transcripts and the WhatsApp chat were exported so Neon could write a
  progress report with ten "what we learned" sections. One-off, by hand, frozen at once (O, `~/.cache/fred-progress-report/`).
- **Why not already (best-supported):** learnings are written in about eight kinds of place on jarvis; only two files
  reach host-pi or teammates, and a correction in one place doesn't reach the others (O, cases 2–5).
- **How often + source:** 139 learnings in 24 threads, 28 corrections; 30 result files on 4 Dec alone (O, surveys,
  `find`). Lookups: no log.
- **Played through the mockup:** case 4 in `mockup.html`: Learnings tab → "Decision tree on the FrED action set" →
  versions, evidence, chart → Keep. Three presses instead of seven steps; click check PASS, kept after a reload (O).
- **Prediction + log:** by 8 Dec, at least 10 summary numbers cite an L-id, Hung opens the tab on 3 of 4 days, and 8
  of 16 report picks are kept or flagged. Log exists today: no (view log and marks table are new).

## Objective card
- **Job:** one place gives the current answer about a part, with its number and evidence, without file hunting (Q 28
  Nov 2026: "I don't want to go file hunting"; Q 4 Dec 2026: "I'm assuming we are documenting everything we are
  learning and hypothesising along the way?").
- **Surface it joins:** the fleet site's tabs, dark Jarvis Dash panels, voice bar at the bottom (O, `today-team-1440.png`
  in `~/.cache/fred-copilot-build/learning-log-shots/`).
- **Done looks like:** every summary number traces to a finding (A).
- **Non-goals:** chat copies, to-dos, activity feeds, anything public or driving hardware.
- **Worst outcome to avoid:** an old number shown as current.

## Evidence inventory
| Source | What it shows | What it never records |
|---|---|---|
| 24 threads, ~8,900 items (O) | every result and correction | which are still true |
| Thread surveys (O) | 139 learnings, 28 corrections; 31% lost without the chats | teammates' learnings |
| Models drive (O) | reports, notebooks, 7 charts | links between folders |
| Memory notes (O) | dated summaries | anything for people |
| Repo docs (O) | decisions, memos | 3–4 Dec model results |
| Hub (O, `hub.py`) | TEAM.md and TODO.md | page views; any result |

- **Gate 1:** pass.

## Case timelines
1. **3 Dec 2026**, the progress report (top block) (O).
2. **4 Dec 2026**: the CPU notebook corrected a figure at 00:20; a council brief kept the old one (O, LESSONS).
3. **4 Dec 2026**: "4 cores is fastest" became "3 cores win" after Hung questioned the table at 10:17 (O, Q).
4. **4 Dec 2026**: "does tier 2 need a language model?" is answered in three folders, none in the repo (O).
5. **3 Dec 2026**: the eduroam lesson sits in five places (O).

## Why it isn't happening already
| Rival reason | For | Against |
|---|---|---|
| Scattered | cases 2, 4, 5 (O) | MEMORY.md indexes, for models (O) |
| No time | ~20 threads in 39 h (O) | threads write reports unasked (O) |
| Invisible | the deploy copies two files (O) | teammates' interest unknown (A) |
| No shape | lessons inside TODO items (O) | the CPU notebook labels entries (O) |

- **Best-supported reason:** scattered and invisible, and corrections don't travel (cases 2–5).
- **What the design does about it:** one folder, findings with versions, agents write, Hung keeps.

## Step table
| # | Step today | Tag |
|---|---|---|
| 1 | Hung asks a thread "is this up to date?" | O (fleet survey) |
| 2 | The model reads notes and files, answers | O (surveys) |
| 3 | A result from another thread is missed | O (cases 2, 3) |
| 4 | Hung opens the report or chart | O (PERSON.md) |
| 5 | The check for a later correction is skipped | O (cases 2, 3) |
| 6 | A one-off harvest for the report | O (case 1) |
| 7 | Teammates learn results only through Hung | O (fleet survey) |

## What it removes
- **Steps:** 7 → 3 (tab, finding, Pin); steps 3 and 5 go, as corrections live inside the finding.
- **Places to look:** 8 → 1. **Added:** a tab, five filters, Keep (Hung's 2 Dec pattern), Pin (the report), Flag (wrong).

## Source of truth
| On screen | Comes from | Known or guessed |
|---|---|---|
| Claim, number, method, date | the latest version in the finding's file (e.g. `L-031.md`) | known |
| ↺N and the versions | the file's `history[]` | known |
| Unchecked, Kept, Changed | hub marks table against the file's checksum | known |
| "synced N h ago", Stale | the sync step's `meta.json` | known |
| "Simulated" | the `method` field | known; written in full |

## Walkthrough
- **Real case (4 Dec 2026, case 4):** a named tab; the row "Decision tree matches the 27B · 46 of 50 · Simulated
  · ↺1"; opened, versions (key v1 47 → v2 46), evidence, chart; Pin. Each step is visible and tied to his goal.
- **Failure case:** the copy failed: "Stale", findings still readable; the report pack still works.

## Adversarial pass
1. Stale after the seed. Log signal: `meta.json` over 24 h old while result files keep appearing.
2. He catches an old number shown as current. Log signal: a version noticed by Hung on the page, then 48 h of no opens.
3. Unchecked findings pile up. Log signal: no Keep or Flag for 24 h with over 30 unchecked.
- **Fresh-model review:** the seats reviewed each other's plans.

## Measurement plan
- **Baseline:** no lookup log (O). **Events:** opens (view log); Keep, Flag, Pin. **Use rate:** no log yet.
  **Attention:** zero interruptions. **Check dates:** 8 Dec 2026 (L-ids by hand), 18 Dec 2026.

## Build check
- **Every button:** `click_check.py mockup.html` on 4 Dec 2026: PASS; three CHECK lines are buttons already selected.
- **Journey:** row → Keep; "1 of 16 report picks kept" survives a reload.
- **Fits its surface:** `mockup-grid3-1440.png` beside `today-team-1440.png`: same look.

## Verdict
- **Evidence:** strong. **Worth building:** yes, phase 1a first. **Click-through of case 4:** PASS on the mockup.

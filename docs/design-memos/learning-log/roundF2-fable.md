# Learning log, follow-up round F2 (final): Fable

Tags: **O** observed, **Q** Hung's words, **A** assumed. Read: the follow-up ledger and `roundF1-neon.md`.
Nothing built or run. No new topics.

| ID | Vote | My final answer, in my words | Best argument against my vote |
|---|---|---|---|
| **G1** Names | Accept | Models · Pi cluster · Processors, heat · FrED and safety · Voice and UI · Pis and method. All fit on one line (O, C16). | "Pis and method" is vague; Neon's "Pis & setup" says more about what is inside. |
| **G2** Card order | Accept | The number leads: lamp, bold number with unit, where it was measured at the right; then the title on up to two lines, then ↺N. Numbers line up down each column. | A reader meets "8–9%" before knowing what it measures; title first reads like a sentence. |
| **G3** No number | Accept | One fixed word by kind fills the number slot: Decided, Trap, Dead end or Open. The title carries the verdict ("Voice control starts switched off"). Where it was measured still shows at the right, so "Open" or "Dead end" never hides it (Neon's point, O `mockup.html`). | "Decided" tells nothing at a glance; Neon's "Default off" tells the decision itself. |
| **G4** Which cards | Amend | Replace "up to 3 pinned" with "up to 3 report picks (pinned by Hung, or suggested by the survey until he pins), newest first". Otherwise as written: then the newest open question, then the newest changes; flagged findings leave the six. Reason: the page has one pin, "Pin for report" (O, `mockup-open-1440.png`); the text should not read as a second kind of pin. | Survey-suggested picks at the top of every column put a model's choice where Hung's should be. |
| **G5** Widths | Accept | Six columns from 1320 px, three columns in two rows from 900 px, one column below with group names as buttons. A 40-character title still fits two lines at about 28 characters a line. | Between 1320 and 1440 px a long word can push a title to three lines and the sixth card under the voice bar. |
| **G6** Big monitor | Accept | Keep 92rem for now; widening one tab makes the header and STOP ALL jump when tabs change (O, C17). | Hung's main screen is the 27-inch monitor (O, LENS), and 261 px columns leave half of it empty. |
| **G7** Marks | Accept | Four lamps: hollow grey for model-written and unchecked, hollow violet for a report pick waiting for Keep, filled for kept, amber for flagged. Violet already means "waiting for a button press" in DESIGN.md (O, line 27), so I withdraw my round-2 worry about it. | On the other tabs violet means a machine is armed; the same colour for "please review" could be misread. Grey and violet rings also differ by colour alone. |
| **G8** Capture tool | Accept | One tool, `log.py`, with `find`, `new` and `add-version`, which lints on every write and refuses a bad line. | It lives on the `hung/learnings` branch, so a fix to the tool waits on that one worktree. |
| **G9** The rule | Amend | Keep "at most 2 findings a turn", and add to the last-line rule: "if more are waiting, say how many: 'Learning log: 2 added, 3 more waiting'". Reason: one night of the CPU thread produced 27 notebook entries (O, BRIEF 2c); a silent cap would drop real results. | "More waiting" invites a backlog nobody clears. |
| **G10** Reach | Accept | The rule goes into AGENTS.md on `main`, each branch gets it when it next takes `main`, and the lead puts it in every brief meanwhile. | Three copies of one rule (AGENTS.md, briefs, the memory note) can drift apart, which is the problem this log exists to fix. |
| **G11** Lint failures | Accept | The tool refuses a bad line when it is written; the sync step holds back any file that still fails and the header says how many. Privacy checks stop the whole copy. | "2 findings held back" on a shared page without saying which is a warning nobody can act on from the page. |
| **G12** Before 9 Dec | Accept | The files, lint, tool, seed, rule and report pack come first and are enough for the report. The thin tab follows before 9 Dec only if Hung says it takes nothing from the experiments. | Hung asked for a tab (Q 4 Dec); files alone do not answer what he asked for. |

## The AGENTS.md rule as I would ship it

```
## Learning log (every model)
- If this turn measured, decided, corrected or ruled out something about FrED, record it before you reply, with
  `python3 ~/fred-learnings/tools/learnings/log.py`: run `find "<words>"` first; if a finding matches, `add-version
  L-<nnn>`; otherwise `new`. Never change an earlier number in place.
- At most 2 findings a turn. Status lines, plans and to-dos are not findings.
- Title: 40 characters at most, naming what was measured, without the number. Value: a number with its unit, or empty.
- The tool runs the lint. If it refuses, fix the line; never weaken the lint. Never call Keep, Flag or Pin.
- End your reply with "Learning log: L-<nnn> added", "… updated", "… 2 added, N more waiting", or "… nothing new".
```

## Where I end

Six columns with the number leading each card; one tool that every model uses to write and correct findings;
Hung's press asked only for the report picks; the files and report pack before the page.

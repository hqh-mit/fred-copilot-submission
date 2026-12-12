# Learning log tab: round 3 (final), Fable

Tags: **O** observed, **Q** Hung's words, **A** assumed. Read: the ledger's "After round 2" and `round2-neon.md`.
Nothing built or run. No new topics.

| ID | Vote | My final answer, in my words | Best argument against my vote |
|---|---|---|---|
| **F1** Corrections | Accept | One finding is one question with one current answer. A correction is a new version inside it, so the row can only show the latest. A dropped question becomes a dead end that names its replacement. | A session must read the old file before it corrects it; under time pressure it may write a new finding, which is the failure we fear. |
| **F2** Fields | Amend | Add one sentence: "The top-level fields are the latest version; `history[]` holds only the earlier versions, each with date, claim, method, source and why it changed; the lint refuses a finding whose `history[]` has a later date than its top-level `date`." Without this, two builders can store the current version in two different places. | One more lint rule to get wrong in a five-day build. |
| **F3** Gap list | Accept | Phase 2. Until then, nothing but Hung's own eye shows a result with no finding. I accept that, because the seed and the report pack matter more before 9 Dec. | Going stale is the top agreed risk (A17), and this puts its only detector after the deadline. |
| **F4** Charts | Accept | The existing pages are copied unchanged and shown from one isolated route whose response carries the sandbox policy in place of the hub's. `make_chart.py` exists in `voice-models/eval/` (O, `ls`), so the voice chart can be fixed at its source. | Seven pages in seven styles inside one calm panel; a redrawn figure would match the site. |
| **F5** Marks | Accept | Keep, Flag and Pin are stored on the hub with who, when and the file's checksum, and copied back to jarvis by a read. Agents are told never to press them. | A rule is not a lock: the hub cannot tell an agent on jarvis from Hung (O, C9), so one careless script could "keep" everything. The `audit` rows show it afterwards, not before. |
| **F6** Notes | Accept | Phase 2, and only once teammates can open the site. | Hung standing at the page has no place to type a thought. |
| **F7** Phases | Accept | 1a: files, lint, seed, the AGENTS.md rule, the report pack. 1b: the tab, marks, Report filter, chart pages, manual sync, view log. Phase 2: the rest. 1a alone already serves the report. | 1b is a lot for five days when AGENTS.md puts experiments and data before tooling; if the seed slips, 1b should be cut, not rushed. |
| **F8** Prediction | Accept | Ten summary numbers cite an L-id, Hung opens the tab on three of four days, and half the 16 report picks are kept or flagged, with opens logged by the page itself. | "Counted by hand" is the part most likely never to be done. |
| **F9** Builders | Amend | Add: "C1 takes ids L-001 to L-099 and C2 takes L-100 to L-199, so the two seeders never share a number. Each seeder folds every correction chain in its survey into one finding. The lead then merges the chains that cross both surveys (e.g. '27B is impractical on the Pis', fleet survey correction 20, with compute survey correction 17) and checks that the finding count is below 139." Also move "lint" out of D's list: the lead writes it first, as the same row says. | Fixed id ranges leave a gap in the numbering that someone will later read as missing findings. |
| **F10** One folder | Amend, Option B | See below. | See below. |
| **F11** Widths | Accept | Three panels across from about 1240 px, two from 900 px, one below. | Between 900 and 1240 px the page is three panels tall and needs scrolling to compare groups. |
| **F12** Header line | Accept | "8 kept of 139 · 13 open · synced 2 h ago"; Unchecked is a filter. | "8 kept of 139" can read as badly as "131 unchecked"; it is the same fact. |

## F10: which option and why

**Option B, with two changes.**

Why B over A: Option A makes a second copy that must later be carried into the repo by hand. Copies that drift apart
are the problem this tab exists to fix (O, LENS cases 2 and 5: the eduroam lesson in five places). With B the folder
the sessions write to *is* the folder that reaches GitHub, and the tools that check it sit in the same checkout.

Change 1, exact words to add: "The worktree sits at a fixed path outside `.claude/worktrees/` and `.t3/worktrees/`,
because those two folders are where tools create and remove agent checkouts (O, `git worktree list`: all 12 worktrees
are in them). Whether those tools ever remove a worktree they did not make is not checked (A); a fixed path elsewhere
avoids the question."

Change 2, exact words to add: "Until files are committed, B keeps no more history than A. So the sync step saves a
dated copy of the findings folder each time it runs (the last 20 kept), which gives an undo for a bad edit without
any commit. Local commits on that branch stay under the house rule: only when Hung asks."

`new_finding.py` with an exclusive create: accept as written.

Best argument against my vote: Option A is simpler for sessions. A plain folder has no branch to fall behind `main`
and no git state for an agent to disturb; with B, one session running a git command in that worktree by mistake can
affect every other session's findings.

## Where I end

The design I would put to Hung: six groups in a 3 × 2 grid, plain-word rows with the number at the right edge, one
file per finding with its corrections inside, one fixed folder that every session writes to, files and report pack
first, the tab second, and nothing copied to host-pi or pushed to GitHub until he says so.

# Follow-up F1: Six Columns and Practical Lines (Neon)

Hung chose six side-by-side columns and auto-capture (Q, 4 Dec). Sources: `mockup.html`, `mockup-six-1440.png`, `mockup-open-1440.png` (O), `BRIEF.md` §6a.

## 1. Six columns, properly

In `mockup-six-1440.png` (O), 4/6 headers clip beside `9 findings · 1 open`. Fix: six short names (≤12 characters, Hung's words) and counts on line 2 of `.gh`.

```
Header: 4/16 report picks checked · 48 total · 4 open · synced 2h ago
Filters: [All] [Report] [Changed] [Open] [Check] [Search]
MODELS         |PI CLUSTER  |PROCESSORS |FRED SAFETY|VOICE & UI |PIS & SETUP
8, 0 open      |8, 0 open   |9, 1 open  |9, 2 open  |6, 0 open  |8, 1 open
---------------+------------+-----------+-----------+-----------+-----------
● Tree vs 27B  |● Wait time |● Heat cost|● Shorted  |● Voice    |Wired switch
matches        |first word  |per token  |thermistor |round-trip |no addresses
46/50 Simulated|3.8min Pi ↺1|8-9% Pi ↺1 |0°C Pi ↺1  |4.0s/0.9sPi|Fixed Pi
(5 cards per column, then [N more])
```

**Card:** 2-line plain `title` (≤40 characters, never repeating the number) plus 1 flex footer: **bold `value`/verdict** (≤18 characters), `where`, `↺N`, optional `Open`/`Dead end`. CSS `gap` fixes the blank indent on `L-084`/`L-101` (`mockup-six-1440.png`, O).

**Cap & order:** 5 cards before `N more` (fits ~610px above voice bar at 1440×900, O BRIEF §6a): Pinned, Open/Flagged, newest change.

**Expanded & widths:** full-width above board ≥900px (`mockup-open-1440.png`, O), inline <900px. Breakpoints: **6 columns ≥1280px**, **3 at 900–1279px** (1240/1100), **1 <900px**. At **1920px+** (2560 monitor), widen Learnings `#page` from `92rem` (`base.css:24`, O) to `min(126rem, 96vw)` (~370px vs 261px). **Dropped:** 1-line rows, right-aligned numbers, 90-character card claims, one-line counts.

## 2. The learning line

Show `title`, bold `value` (number+unit or verdict), `where` (`Pi`, `jarvis`, `real FrED`, `Simulated`, `Calculated`, `web`, `Decided`), `↺N`. Fix `mockup.html:40` (O): **never let `Open`/`Dead end` hide `where`** (`AGENTS.md:81,92`, O). Use plain units (`tokens/s`, `°C`, `mm`), no jargon. Full `claim` (≤90 characters) lives in hover and expanded title.

**Six rewrites** (O, `mockup.html`):
1. `L-025` (:300): *Long prompts: first word in 3.8 min* → **Long prompt first-word wait** | **3.8 min** Pi ↺1
2. `L-044` (:333): *Piper on Pi GPU: don't port* (`1.4–1.7 GFLOPS dead end`) → **Voice synth on Pi GPU slow** | **15× slower** Pi Dead end
3. `L-065` (:372): *Fiber freezes above pulley* (`12–67 mm open`) → **Fiber freeze point** | **12–67 mm** Calculated Open
4. `L-080` (:386): *Speech on host-pi: 4 s in, 0.9 s out* → **Voice round-trip host-pi** | **4.0s / 0.9s** Pi ↺2
5. `L-084` (:404): *Voice changes are off by default* (`decided`) → **Voice control at start** | **Default off** Decided
6. `L-101` (:416): *The switch gives no addresses* (`Pi`) → **Wired switch: no addresses** | **Fixed addresses** Pi

## 3. Capture and review load

**Exact `AGENTS.md` rule (6 lines):**
```markdown
## Learning log (auto-capture)
- After any turn with a measurement, gotcha, decision, or correction, update `~/fred-learnings/` (max 2/turn).
- Run `python3 tools/learnings/new_finding.py --search "<words>"` first; append a version to existing `L-nnn.md` rather than duplicating.
- Plain words: `title` <=40 characters (no repeated number), `value` <=18 (number+unit or verdict), `claim` <=90, honest `where`.
- Run `python3 tools/learnings/lint.py ~/fred-learnings/` and fix errors before finishing.
- Never call Keep/Flag/Pin routes; never commit or push unless Hung asks.
```

Merge into `main` `AGENTS.md` and pull into worktrees so Neon/Luna load it (O, BRIEF §6a). **Lint** (`tools/learnings/lint.py`, fails closed) rejects secrets, addresses, emails, tailnet names, GPQA text, personal paths, duplicates, overlong fields, unitless `measured`, jargon units, missing `where`, and out-of-order `history[]`. `deploy/sync_learnings.sh` skips invalid files, writes `sync-errors.json`, and shows a warning chip.

**Review load (~30/day, O BRIEF §6a):** show violet dots **only on Report picks and edited Kept cards** (~3–5/day, A); other entries stay quiet (`model-written` when opened), with Keep/Flag/Pin still usable.

## 4. Implementation

Keep `SYNTHESIS.md` §2 phases/split, adding:
- **Lead:** split `#learnings/L-nnn` on `/` and toggle `body.tab-learnings` in `app.js` `showTab()` (`fleet/hub/static/app.js:159-161`, O); add `Handler.send` sandbox override in `fleet/hub/hub.py`; update `AGENTS.md`.
- **Builder B:** six-column `cardFor()`, 6/3/1 breakpoints, 1920px+ `#page` in `learnings-tab.js`/`learnings.css`.
- **Builder D:** `--search` in `new_finding.py`, stricter `lint.py`, skip-invalid in `sync_learnings.sh`.
- **Tests:** `fleet/tests/test_learnings.py`, `tools/learnings/test_learnings.py`. **Cut if tight** (`AGENTS.md:8-9`, O): chart iframes, tag buttons, view log.

## 5. Verdict and open points

**Verdict: Good with changes.** Ship Phase 1a first (seeded files, `lint.py`, `AGENTS.md`, `report_pack.py`) for 65/100 rubric points (O, `AGENTS.md:8`). **Smallest version:** Phase 1a + thin six-column tab (cards, expand, Keep/Flag/Pin, Report filter, manual sync).

1. **2560px width:** Option A keep `92rem` / Option B widen Learnings to `min(126rem, 96vw)` at 1920px+, I recommend Option B.
2. **Review dots:** Option A all ~30/day unchecked / Option B Report picks and edited Kept only, I recommend Option B.
3. **Non-numeric cards:** Option A blank `value` / Option B required ≤18-character bold verdict, I recommend Option B.

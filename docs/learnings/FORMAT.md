# Learning log: formats and routes (the contract every part follows)

Design: `docs/design-memos/learning-log/SYNTHESIS.md` (branch `hung/learning-log-design`). This folder holds one
file per **finding**: a question with its current answer, its number, where it was measured, and its earlier
versions. Agents write findings with `tools/learnings/log.py` (never by hand-editing an old number).

## 1. A finding file: `docs/learnings/L-<nnn>.md`
A TOML header between `+++` lines, then an optional markdown body (more detail, plain words).

| Field | Rule |
|---|---|
| `id` | `L-` and 3 digits; same as the file name. New ids come from `log.py new` (exclusive create). |
| `group` | `models` (Models) · `cluster` (Pi cluster) · `proc` (Processors, heat) · `fred` (FrED and safety) · `voice` (Voice and UI) · `pis` (Pis and method) |
| `kind` | `measured` · `decision` · `gotcha` · `dead end` · `open question` |
| `title` | ≤ 40 characters, plain words, names **what was measured or asked**; never contains the number. |
| `value` | ≤ 18 characters: a number with a unit from `tools/learnings/units.toml` (`2.32 tokens/s`, `84.2 °C`, `46 of 50`, `8–9%`), or one fixed word: `Decided` · `Trap` · `Dead end` · `Open` · `Works` · `Fails`. A `measured` finding needs a number (or Works / Fails). |
| `method` | where it was measured: `Pi` · `jarvis` · `real FrED` · `Simulated` · `Calculated` · `web` · `Decided` |
| `claim` | ≤ 90 characters: the full sentence, number included, shown when the finding is opened. |
| `date` | `YYYY-MM-DD HH:MM` (local time) of the current version. |
| `status` | `current` · `open` (kind open question) · `dead end` (kind dead end) |
| `tags` | any of `processors`, `function calling`, `headless`, `voice`, `ui` |
| `report` | optional: `rationale` · `evidence` · `data` = suggested for the 9 Dec report (Hung confirms with Keep) |
| `written_by` | the model and thread that wrote it, e.g. `Claude Opus 5.5 (Pi 4 CPU thread)` |
| `noticed_by`, `why`, `note`, `state`, `replaced_by` | optional: who caught the last change; why the current version differs from the previous; one extra line; e.g. `tested on the Pis, not in the live service`; the finding that replaced a dead end |
| `[thread]` | `title`, `date`: the T3 thread where it was found (title only; the link opens only on Hung's machines) |
| `[[evidence]]` | `label`, `path`: an absolute path on jarvis (`/mnt/models/...` or `~/...`), `repo:<path in the repo>`, or `thread:<title>` when it exists only in chat. Never a memory note (`~/.claude/...`): quote its numbers instead. |
| `[[history]]` | earlier versions, **oldest first**: `date`, `value` and/or `claim`, `method`, `why` it changed, optional `noticed_by`. The top-level fields are always the latest version. |
| `[chart]` | optional: `caption` (where the numbers come from), `unit`, `max`, `bars = [["label", 46, "hi"], ...]` ("hi" = this finding, "base" = a baseline), optional `page` = a self-contained chart page (≤ 200 KB) |

The lint (`tools/learnings/lint.py`) refuses: lengths over the limits, a title that repeats the number, a value with
no unit, short forms (`tok/s`, `w/`), missing evidence for a measured finding, an evidence file that doesn't exist, a
history entry dated after the current version, duplicate titles, and (fails closed) any IP address other than the
wired 10.0.0.1–5, emails, tailnet host names, keys or tokens, password labels, private paths (`~/.claude/`, personal
projects) and pasted test questions.

## 2. The bundle (built on jarvis by `tools/learnings/bundle.py`, copied to host-pi by `sync_learnings.sh`)
Folder `/var/lib/fred-hub/learnings/` on host-pi (env `FRED_LEARNINGS`), replaced in one swap:
- `bundle.json`: `{"built": "<ISO time>", "findings": [ ... ], "held_back": [{"id", "reason"}], "gaps": {...} | null}`.
  Each finding = the header fields above plus `checksum` (12 hex of the file's sha256), `body` (markdown text),
  `date_label` ("4 Dec 10:36"), and in `evidence[]` each item gains `where` = `copy` (with `file`: a name under
  `files/`) · `repo` (with `url`: the GitHub link) · `jarvis` (shown as plain path text) · `thread`. A `chart.page` that
  was copied gains `chart.page_file` (a name under `charts/`).
- `files/<name>`: copies of small evidence files (≤ 200 KB, text, passed the privacy check).
- `charts/<name>.html`: self-contained chart pages (≤ 200 KB, own colours, no outside links).
- `sync.json`: `{"synced": "<ISO>", "interval_s": 900 | 0, "paused": false, "error": null | "<text>", "held_back": n}`.
  `interval_s` 0 = a manual copy (Stale after 24 h); 900 = the 15-minute timer (Stale after 1 h).
- `gaps` (from `tools/learnings/gaps.py`): `{"run": "<ISO>", "files": [{"path", "mtime"}]}` result files changed
  recently with no finding pointing at them.

## 3. Hub routes (`fleet/hub/learnings.py`, wired in `fleet/hub/hub.py`)
- `GET /api/learnings` → `{"findings": [...], "marks": {id: {"keep", "flag", "pick", "changed", "by", "at"}},
  "sync": {"synced", "age_s", "stale", "paused", "error", "held_back", "interval_s"}, "notes": [...], "gaps",
  "can_mark": bool, "can_note": bool}`. `pick` is null until Hung decides (the `report` suggestion stands meanwhile).
- `POST /api/learnings/mark` `{"id", "mark": "keep"|"flag"|"pick", "on": bool}` (admin only; written to `audit`).
- `POST /api/learnings/view` `{"what": "tab"|"finding", "id"}` (the view log; only the page calls it).
- `POST /api/learnings/note` `{"text", "group"}` (operator and admin; ≤ 280 characters; privacy-checked).
- `GET /api/learnings/marks`, `GET /api/learnings/notes` (admin; the jarvis sync reads them back).
- `GET /learnings/file/<name>` (text/plain) and `GET /learnings/chart/<name>.html` (served with a sandbox security
  policy instead of the hub's, so it can be framed and run its own script but fetch nothing).

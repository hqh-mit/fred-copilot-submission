# Pi test queue: spec

Status: proposed and being built on branch `hung/test-queue` (4 Dec 2026). Not deployed.

## Why

On 4 Dec 2026, about 30 jobs that use the Pis were started from jarvis (O: `journalctl --user`, units `fred-llm-*`,
`fred-gpu-*`, `fred-plateau-queue`, `fred-cpu-win3-queue`). Thirteen scripts each wrote their own "wait until the
Pis are free" check, and they disagree on what free means (O: `/mnt/models/fred-llm/**/queue*.sh`, `pi_slices.sh`).
The same afternoon a copilot end-to-end test on host-pi and the Swift 27B slice test both used the four LLM Pis,
because the end-to-end test had no check at all (O: `ps` on jarvis and host-pi, 14:17). Hung asked twice in 30
minutes what was running (Q 4 Dec 2026: "what tests are running on the pi rn", "what tests now?").

## Parts

| Part | File | Runs on |
|---|---|---|
| Queue state, rules, API | `fleet/hub/test_queue.py` (class `TestQueue`) | host-pi, inside fred-hub |
| Command-line runner | `fleet/queue/fred_queue.py` (`python3 -m fleet.queue.fred_queue`) | wherever a test starts (mostly jarvis) |
| Tests tab | `fleet/hub/static/tests-tab.js`, `fleet/hub/static/tests.css` | the team site |
| Wiring | `fleet/hub/hub.py` routes, `index.html`, `app.js` | host-pi |

The hub only keeps the list. It never runs a test, never logs in to a Pi and never touches hardware.

## Resources

- A job names what it needs: `llm` and/or Pi names (`hung-pi`, `isaac-pi`, `baran-pi`, `yoon-pi`, `host-pi`).
- `llm` means the four Pis that run the shared model (hung-pi, isaac-pi, baran-pi, yoon-pi) **and** the 9B model
  service on them. It expands to those four Pi names when stored; the job also keeps `llm` in `needs` for display.
- Two jobs conflict if their expanded Pi sets overlap. Nothing is shared.
- Read-only checks (a status query, reading a file) don't need the queue.

## Job states

`waiting` → `running` → one of `done` (exit 0), `failed` (exit not 0), `stopped` (someone pressed Stop, or the
runner got Ctrl-C/SIGTERM), `lost` (the runner stopped reporting). A waiting job can also end as `cancelled`, or as
`lost` if its runner stops polling.

## Rules

- **Order.** Waiting jobs are kept in order (`pos`). A job starts when none of its Pis is held by a running job **and**
  no waiting job ahead of it needs any of the same Pis. So a small job can't overtake a big one that has waited
  longer, but jobs on different Pis run side by side.
- **Pause.** When the queue is paused, nothing new starts. Running jobs carry on.
- **Heartbeat.** The runner sends a beat every 5 s while waiting and every 15 s while running.
  - A waiting job with no beat for `WAIT_LOST_S = 60` s ends as `lost`, so a dead runner never blocks the queue.
  - A running job with no beat for `RUN_LOST_S = 180` s ends as `lost` and frees its Pis.
  - A beat from a `lost` running job whose Pis are still all free brings it back to `running` (a network blip).
    If the Pis were taken, the beat answers `status: "lost"`, and the runner warns loudly and keeps running its
    child (it can't know if killing it is safe), then reports its exit as usual.
- **Starting** happens inside `tick()`, which runs on every beat, every `view()`, and every join/finish/cancel.
  There is no background thread. `start_ts` is the moment the queue granted the Pis.
- **Stop.** Stopping a running job sets `stop_requested`. The runner sees `stop: true` in its next beat answer,
  sends SIGTERM to the child's process group, waits 30 s, then SIGKILL, runs the restore command, and reports
  `done` with the exit code. The final state is then `stopped`.
- **Restore.** A job can carry a restore command (e.g. start the 9B model service again). The runner runs it after
  the child ends, however it ends (exit, failure, Stop, Ctrl-C, SIGTERM). It reports `restored: true/false`. If a
  job is `lost` and has a restore command, the tab shows "Not restored" with the command, so a person can run it.
- **History.** Finished jobs are kept 30 days.

## Who may do what

The queue only coordinates; it drives no hardware. Identity comes from Tailscale as for the rest of the site.

| Action | Who |
|---|---|
| Join, beat, finish own job | anyone but `kiosk`. Requests from Pis and host-pi itself arrive with no identity ("viewer"). |
| Stop or cancel own job | the holder of the job's `key` (returned by join, kept only in the runner's memory) |
| Stop or cancel anyone's job, move a job first, pause/resume | `operator` and `admin` |
| See the tab | everyone, including the kiosk |

The `key` is a random 128-bit hex string made per job. It is not a credential for anything else and is never shown.

## HTTP API (hub)

All POSTs need the header `X-Fred: 1` and a JSON body, like the rest of the hub. All answers are JSON with `ok`.

| Method and path | Body or query | Answer |
|---|---|---|
| `POST /api/queue/join` | `{name, needs:[...], by?, host?, cmd?, log?, restore?, progress?}` | `{ok, id, key, status, pos}` |
| `POST /api/queue/beat` | `{id, key, progress?}` | `{ok, status, stop, pos, waiting_for:[names]}` |
| `POST /api/queue/finish` | `{id, key, exit_code, restored?, note?}` | `{ok, status}` |
| `POST /api/queue/cancel` | `{id, key?}` | `{ok, status}` (waiting: cancelled; running: stop requested) |
| `POST /api/queue/first` | `{id}` | `{ok}` (operator+) |
| `POST /api/queue/pause` | `{on: true/false}` | `{ok, paused}` (operator+) |
| `GET /api/queue/history` | `?days=7` (max 30) | `{ok, jobs:[...finished, newest first]}` |

`/api/state` gains `"queue": TestQueue.view(me)`:

```json
{
  "paused": false, "paused_by": null,
  "running": [job, ...],
  "waiting": [job, ...],                 // in queue order
  "recent": [job, ...],                  // last 12 h of finished jobs, newest first, for the timeline
  "can_manage": true,                    // me.role in (operator, admin)
  "lost_s": {"waiting": 60, "running": 180}
}
```

A job, as shown to the page (never includes `key`):

```json
{"id": "a1b2c3d4", "name": "Swift 27B per-Pi slices", "needs": ["llm"], "pis": ["hung-pi","isaac-pi","baran-pi","yoon-pi"],
 "by": "Claude: 27B thread", "user": "Hung", "host": "jarvis", "cmd": "/mnt/.../pi_slices.sh", "log": "/mnt/.../slices.log",
 "status": "running", "pos": null, "queued_ts": 1796400000.0, "start_ts": 1796400600.0, "end_ts": null,
 "beat_ts": 1796401000.0, "exit_code": null, "stop_requested": false, "stopped_by": null,
 "restore": "ssh yoon-pi-admin sudo systemctl start fred-llm-api", "restored": null,
 "progress": "split 2 of 4", "note": null,
 "waiting_for": [],                     // waiting jobs: names of the jobs (running or ahead) that hold or want its Pis
 "prev_took_s": [2140.0, 2465.0]}       // durations of the last 3 finished jobs with the same name that ran to done/failed
```

Validation: `name` 1–80 chars, `needs` non-empty and only known words, text fields capped at 400 chars, at most 50
waiting jobs. Unknown `id` or wrong `key` → `{ok: false, error}` with HTTP 400/403.

## Busy but not in the queue

The hub already gets each Pi's 1-minute load (`telemetry.load1`). In `view()`, a Pi with no running job and
`load1 >= 2.0` gets `"unqueued": {"pi": ..., "load1": ...}` in `queue.unqueued`. The tab shows it as amber
"Busy, not queued". The tab says what it is: CPU load, not a known test.

## The runner (`fred-queue`)

```
python3 -m fleet.queue.fred_queue run --needs llm[,host-pi] --name "Swift 27B per-Pi slices" \
    [--by "Claude: 27B thread"] [--log PATH] [--restore "CMD"] [--progress-file PATH] [--hub URL] -- CMD ARGS...
python3 -m fleet.queue.fred_queue list [--hub URL]
python3 -m fleet.queue.fred_queue cancel ID [--hub URL]
```

- Hub URL: `--hub`, else `$FRED_QUEUE_HUB`, else host-pi's name as Tailscale reports it (`tailscale status`), else `http://127.0.0.1:8080` (right on host-pi itself).
- Standard library only (urllib, subprocess, signal). Python 3.11+.
- `run` joins, prints its place and what it waits for whenever that changes, beats, starts the command in its own
  process group when granted, passes stdin/stdout/stderr through, and exits with the command's exit code.
- If the hub can't be reached at join, it exits 75 without running anything. If the hub goes away while the job is
  running, it keeps running the command and keeps trying to beat, and finishes it when the hub is back (or prints the
  final state if it never comes back).
- `--progress-file`: each beat sends the last non-empty line of that file (up to 120 chars) as `progress`.
- `host` is filled from the machine's hostname, `cmd` from the command line (shortened to 400 chars).
- Ctrl-C or SIGTERM while waiting: cancel and exit 130/143. While running: forward to the child, then as Stop.
- Pi logger (added 5 Dec 2026, Hung's go-ahead): from the grant until the command ends, `fleet/queue/pilog.py` streams
  `pilog.sh` over ssh to every Pi the job holds (`bash -s`, read-only, nothing copied) and keeps one log per Pi in
  `<log without .log>-pilog/`, plus `pilog-summary.json`. It stops before `--restore`, dies with the runner
  (parent-death signal), and runs at most 48 h. Unreachable Pis are a warning only. `--no-pilog` turns it off.

## The Tests tab

See `mockup.html` beside this file. Top to bottom: the Pi strip (who holds each Pi now), Running, Waiting, the last
12 hours as a timeline, and Finished (7 days, grouped by day). Stop and Cancel use the two-press confirm.

## Out of scope for this build

- Converting the 13 existing scripts: they keep working. New tests use `fred-queue`. The AGENTS.md rule says so.
- Jarvis Dash card: phase 2 (the Tests tab is the home).
- Hardware tests: the queue doesn't change the GPIO23 rule. A job that needs hardware still needs a person at the
  machine.

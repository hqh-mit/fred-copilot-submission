# FrED Copilot: rules for every model working in this repo

This file is for any model (Claude, Codex, Antigravity, others) that changes files here, on any teammate's computer.
`CLAUDE.md` loads it for Claude. Start with [README.md](README.md) for what the project is and where each document
lives, and [CONTRIBUTING.md](CONTRIBUTING.md) for how changes get into `main`.

The person you work for is one of the team: Hung, Isaac, Baran or Christian. The project is the MIT 2.sFrED final
project, due **2026-12-09**. The rubric puts 65 of 100 points on rationale, evidence and data, so experiments and
data come before tooling.

Each part has its own notes. Read them before you change that part:
- FrED app (stock code plus our patches): [fred-device/UPSTREAM.md](fred-device/UPSTREAM.md).
- Fleet agent and hub (dashboard, control, team site): [fleet/](fleet/), plus [PRODUCT.md](PRODUCT.md) and
  [DESIGN.md](DESIGN.md) for its screens.
- Fault simulator: [sim/README.md](sim/README.md).
- Wiring and bring-up: [docs/WIRING.md](docs/WIRING.md). Decisions since the proposal: [docs/DECISIONS.md](docs/DECISIONS.md).
- On jarvis only: Hung's shared knowledge base `~/projects/Jarvis/knowledge/` (problems already hit on these
  Pis and networks, e.g. eduroam dropping large packets). Search it before debugging; add to it after a hard fix.

## Hard rules (Hung, 3 Dec 2026)

- **Never start anything that powers the heater or the motors unless someone is confirmed to be at that machine.**
  The FrED app starts the fan and the spool motor as soon as it launches, and the stock code has no
  over-temperature cutoff. Start goes through `fred-core` on host-pi only (laptops cannot start a FrED, and never
  launch the stock FrED app unattended): either two presses on host-pi's touchscreen, or—with Talk on at host-pi—
  "start <name>" (or "start all") followed by a spoken "confirm" to the speaker's read-back of every FrED and part
  it will switch on (Hung, 7–8 Dec; no buttons on the FrEDs). Voice start only confirms someone is near host-pi, not
  at each FrED, so always look at the FrED before confirming. Stop is one press from anywhere. Any control that
  drives hardware needs that start rule and a working stop. The 12 V switch is the real e-stop.
- **No passwords, keys or tokens in the repo, on a published page or in chat.** If you need a credential, ask for it
  through a secure secret prompt (T3 `request_secret`), use it, and delete the temporary file.
- **Don't change a teammate's Pi in a way they haven't agreed to.** Ask Hung first.
- **Nothing that exposes Pi addresses or controls to the public internet.** Control stays tailnet-only
  (`tailscale serve`, never Funnel). A read-only status page goes wider only if Hung says so.
- **Commit or push only when the person asks.** Then use a branch and a pull request (CONTRIBUTING.md). Never force-push
  `main`.

## The folder

- Other model sessions may be working in the same folder right now. **Never run `git stash`, `git checkout --`,
  `git reset --hard` or `git restore`:** they sweep up other sessions' unsaved work. Don't switch branches while
  another session is editing here. When an agent needs its own checkout, start it with worktree isolation
  (T3 `delegate_task` with `isolation: "worktree"`, or the `Agent` tool's `isolation: "worktree"`).
- Re-read a file before a big edit rather than trusting what you remember of it.
- Everything committed here reaches GitHub and all four teammates. Keep secrets, personal notes, test screenshots and
  practice data out. Put scratch work in your session's temporary folder or under `~/.cache/`.
- Hung's personal MODULO material stays outside this repo (it lives in `~/projects/modulo/` on jarvis). Only FrED
  material goes in.
- Machine-local config is ignored on purpose (`roles.toml`, `.env`, `.claude/skills/`). Never commit it.

## The Pis

- Five Raspberry Pi 4s on Tailscale (tag:fred) and on a wired switch with no internet:
  hung-pi 10.0.0.1, isaac-pi .2, baran-pi .3, yoon-pi .4, host-pi .5 (the hub, with the 800×480 touchscreen).
- Logins: `<name>-pi` is the owner on their own Pi. `<name>-user` is a person's login on someone else's Pi.
  The hub is the exception: host-pi (renamed from client-pi on 3 Dec 2026) has the owner login `host-user`
  (touchscreen, voice, FrED software) and `copilot-ai-user` for the coding agent.
- Read-only checks (a status query, `pinctrl get`, reading a file) are fine. Anything that changes a Pi (installing,
  services, network, users) needs the person's OK, and a teammate's Pi also needs the owner's OK through Hung.
- **Before you copy, move or delete anything on a Pi, read the Storage list** (the hub's Storage tab, or
  `/api/storage` as JSON): free disk, what is where, labels, and which program has it open. **Label everything you
  put in a home folder or `/opt`**: a `.label` file inside a folder, `<name>.label` next to a file
  (format in [fleet/README.md](fleet/README.md), "Storage labels").
- The FrED app holds the ADC chip select (D8) and `/dev/video0` while it runs. Don't read the ADC or open the camera
  while it is running.

## Talking to the person

- Plain words, for an engineer who is not a software developer. The first time you use a planning or software term,
  explain it in one sentence.
- Keep replies short. After a change they can see, say what changed and tell them to reload the page.
- List every file you created or changed, with its path.
- Say exactly what state something is in: proposed, built, tested, deployed or running. A model's report isn't proof.
  Check it yourself before you call something done.
- They like research before building. Offer it and let them say go. For screen designs, show an HTML mockup first.
- Never make them copy a prompt into another tool. Start the work yourself.
- Ask before anything that leaves the machine or is hard to undo (messages, pushes, purchases, changing a Pi).
  Never put the person's name, paths or project names into web searches or requests to outside services.
- Report long results one point at a time. Put the full write-up in a file and link it.

## Screens the person will look at

- Follow [DESIGN.md](DESIGN.md): the Jarvis Dash look (dark instrument panel, colour only for state, nothing from the
  internet, no inline styles, two-press confirm instead of pop-up dialogs, 44 px touch targets).
- Compact and calm. Descriptions go in hover text. Warnings are one short word, like "Stale" or "Offline".
- Everything you can click is a button. Stop is always one press and always visible.
- **Every HTML page must be self-contained:** it defines its own colours, fonts and sizes, and never relies on the
  theme of the app it was written in.
- Show only what you know. For every number on screen, say where it comes from. Label guesses.

## Testing

- **Never test hardware actions on a real FrED unless someone is at the machine**, and the first time with the 12 V
  supply unplugged. Use the fake hardware in `fleet/tests/` instead.
- Test without a browser when that proves the point. Write the starting state instead of clicking to it. Wait for
  the thing itself, never a fixed time. Never drop a check for speed.
- Tests: `python3 -m unittest discover sim` and `python3 -m unittest discover -s fleet/tests -t .` (needs
  `paho-mqtt` and `markdown`). GitHub runs both on every pull request.
- A practice hub uses spare ports and a temporary database, never the live hub on host-pi.
- Simulated data is not evidence. Label any plot from `sim/` as simulated.

## Tests that use the Pis go through the queue

Every test that loads the Pis (a model run, a benchmark, the copilot end-to-end test, anything that stops or starts
a Pi service) runs through `fred-queue`, so tests never fight over the same Pis and the dashboard's Tests tab shows
what's running, waiting and finished:
```bash
python3 -m fleet.queue.fred_queue run --needs llm --name "Swift 27B per-Pi slices" --by "Claude: <thread name>" \
  --log <log file> --restore "<command that puts back any service you stop>" -- <command>
```
`--needs llm` means the four FrED Pis and the 9B model service on them; add `host-pi` (or any Pi name) when the test
uses it. Wrap the whole thing in `systemd-run --user` as below when it must outlive a chat turn. Read-only checks
don't need the queue. `python3 -m fleet.queue.fred_queue list` shows the queue from a terminal (`pause` / `resume`
pause or clear dirty-Pi holds). The runner logs the Pis' temperature, clocks, memory and load next to `--log` while
the test runs; don't add your own Pi logger.
- **Pre-copy large model files before joining the queue** so a test only holds the Pis while it measures.
- **Invoke remote test binaries by full path** (e.g. `$HOME/fred-llm/<test>/dllama`, never `cd ... && ./dllama`),
  run cleanup as the same SSH user that started them (or track PID files), and verify afterward that no
  non-`/opt/fred-llm/bin/` `dllama` remains.
- After `--restore`, `fred-queue` runs a hygiene check on held FrED Pis: it auto-kills leftover `dllama` processes
  (logging a warning and job note) and holds any Pi that stays dirty (stray `dllama` or CPU cap != 1.8 GHz) until
  an operator fixes it and runs `fred-queue resume` or clicks Resume on the Tests tab.
- **Temperature and clock go with every speed number** (Hung, 9 Dec 2026). A Pi near 80 °C throttles, so a speed read
  hot is not the same speed read cool. Every Pi test already logs temperature and clock through the queue's Pi logger
  (don't turn it off for a speed test). Every report that gives a speed (words/s, ms per step, load time) must give,
  next to it, the average clock and the peak temperature from that log, and the start temperature. When two
  runs are close (under about 5 %), run old, new, old and report all three; the two old runs show the heat drift.
- **Optional `--cool-to <°C>`** makes the queue wait for the Pis to cool before a short speed test (under about
  3 minutes) starts. Use 60: that is the resting floor with the 27B loaded, so a lower limit only waits out the timeout.
  It is off by default; long tests heat the Pis anyway and don't need it.

See [fleet/README.md](fleet/README.md#test-queue).

## Long-running jobs (on jarvis)

T3 Code runs each model session inside its own systemd scope, and idle cleanup kills everything inside it,
including `nohup` and `setsid` children.
- **Start jobs that must outlive a chat turn as a systemd user service:**
  ```bash
  systemd-run --user --unit=<name> --property=Restart=on-failure --property=RestartSec=15 \
    --property=StandardOutput=append:<log-file> --property=StandardError=append:<log-file> <command>
  ```
- Never rely on an in-session timer for checks across idle periods. Use T3's `schedule_task`
  (`bindToCurrentThread: true`) and delete it with `delete_scheduled_task` when the job finishes.
- On jarvis, list a long job on the Jarvis Dash so Hung can see it: `jarvis-dash watch <name>.service --label "<plain
  words>" --by <you>`. Before heavy work (browsers, whole test suites, builds), run `machine status`, and queue with
  `machine queue -- <cmd>` if a scored test holds the machine.
- **Avoid RAM/swap thrash on jarvis:** never start local multi-node `dllama` runs (`test2a`, `state-test`, `prefix-test`) while `fred-olmicro-bench` or `fred-q9b-gpqa` GPU sweeps are running, and pass `--property=MemoryMax=<cap> --property=MemorySwapMax=0B` to heavy `systemd-run` LLM jobs.

## Skills learn

- On jarvis, `.claude/skills/` links to Hung's skills (council, user-lens, impeccable, frontend-design). They are not
  in the repo. Each skill that has a `LESSONS.md`: **read its last 10 entries before you use the skill.**
- Add an entry only when the person corrected you, a prediction met what really happened, or a run went wrong. Write
  it in the same turn, in the format the file gives.

## Running a team of agents on a build

These rules came from timing Jarvis's Question Hub builds (27 November 2026). One build had 4 agents working at the
same time and took 63 minutes. Another had 7 agents working one after another and took 5 h 26 min. The agents spent
most of their time reading and writing; running tools took only 10–25% of it.

1. **Split the work by files, not by feature, and run the parts at the same time.** Give each agent its own files,
   so no two agents edit the same one. Set up any shared pieces yourself before starting them (in this repo:
   `fleet/common.py`, the MQTT topic names, the test fakes). Run agents one after another only when one truly needs
   another's finished code. If you do, say why in your plan.
2. **Agents run only the tests for their own part. You run the full test suite once at the end.** When the full
   run fails, sort the failures by cause, give each independent cause to its own fixer at the same time (each owns
   its files and re-runs only its failing tests), then run the full suite once more.
3. **Write small briefs that name the exact files and functions to read.** An agent that searches the whole repo
   piles up text it must re-read at every step, so each step gets slower. Give each agent the facts it needs in its
   brief, so it doesn't have to find them. Include the hard rules above in every brief.
4. **Start them together:** send all the agent calls in one message. Builders never commit, push, deploy to a Pi or
   touch hardware. The lead does that after checking their work.

What works for the lead:
- Write the spec first, then one shared brief every agent reads: the rules above, which files each agent owns, what
  "done" means, and a shared notes file (in the session's temporary folder) where each agent writes what it built,
  what it left out and why, and any traps for the others.
- When the agents finish, fix the loose ends between their parts yourself. Then run the full suite, and look at the
  real page or output.
- Ask agents for reports under about 250 words that end with the test summary line.

### Keep builds fast

After every build that used a team of agents (nobody needs to ask):
1. Write down the start and end time of each agent. On jarvis, Claude sessions can use
   `python3 ~/projects/Jarvis/tools/build_times.py <session id> --since "..." --until "..."`.
2. Add a row to [docs/BUILD_TIMES.md](docs/BUILD_TIMES.md).
3. Check the limits: no code file over 950 lines, a full test suite under 60 s, no single builder over 30 minutes of
   work, and agents running at the same time unless the plan said why not. Fix small overruns in the same build;
   otherwise add them to the "Waiting" list in `BUILD_TIMES.md` and tell the person in one line.

## Learning log (every model)
What the project learns goes into one log, without Hung asking (his request, 4 Dec 2026). Format and rules:
[docs/learnings/FORMAT.md](docs/learnings/FORMAT.md). The live folder is the worktree `~/fred-learnings` on jarvis.
- If this turn measured, decided, corrected or ruled out something about FrED, record it before you reply with
  `python3 ~/fred-learnings/tools/learnings/log.py`: `find "<words>"` first; if a finding matches, `add-version L-<nnn>`
  (never change an earlier number in place); otherwise `new`.
- At most 2 findings a turn. Status lines, plans, run logs and to-dos are not findings.
- Title ≤ 40 characters naming what was measured or asked, never the number; value = a number with a plain unit, or
  empty; claim ≤ 90 characters; say honestly where it was measured (Pi, jarvis, Simulated, ...).
- The tool runs the lint: if it refuses, fix the line, never the lint. Never press Keep, Flag or Pin (they are Hung's);
  never commit or push unless Hung asks.
- End replies to Hung with "Learning log: L-<nnn> added" or "… updated" (both if two; add "N more waiting" if you held
  some back), or "Learning log: nothing new". Not needed in a helper agent's or council seat's report.

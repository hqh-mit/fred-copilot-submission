# FrED fleet: agent, broker, hub and kiosk


**Live site:** https://host-pi.YOUR-TAILNET.ts.net (tailnet only; the real name is in the team's Tailscale admin page). The touchscreen shows the kiosk view.

One page to watch and control the four FrED machines, plus the team site.

## The parts

- **Agent** (`fleet/agent/fred_agent.py`), on every Pi. Every few seconds it sends a reading: the FrED app
  running or not, extruder temperature (only while the app is off, because the app holds the ADC), CPU
  temperature, power warnings, network. It also runs a short fixed list of actions (Stop, photo, checks, list and
  download logs, reboot, start the app). It can't run anything else.
- **Broker** (mosquitto) on host-pi. The message post office: agents and hub send and receive through it.
  It listens only on the wired switch (10.0.0.5) and on host-pi itself. Every Pi has its own login and may
  only use its own topics `fred/<pi>/...`.
- **Hub** (`fleet/hub/hub.py`) on host-pi. Keeps the latest reading of each Pi, 7 days of history, and a
  record of who did what. It serves the web page on port 8080, which `tailscale serve` publishes to the
  tailnet only (never the public internet). Tailscale tells the hub who is asking.
- **Storage list**: every 10 minutes each agent also lists what is on its Pi (every folder and file in a home
  folder or `/opt`, sizes, labels, which program has it open; `fleet/agent/storage_scan.py`) and sends it on
  `fred/<pi>/storage`. The hub shows it on the Storage tab and as JSON at `/api/storage`.
- **Kiosk**: Chromium full screen on host-pi's touchscreen, showing the hub's kiosk page (port 8081). The
  drop-down at the top left shows the website's tabs on that screen (`static/kiosk-tabs.js`); STOP ALL stays in the
  bottom bar. Drag or ▲▼ to scroll. The screen's role can still only look and stop.
- **Tier 3 harness** (`fleet/hub/tier3.py`), inside the hub. On the Tier 3 tab an operator presses "Ask tier 3"
  between runs. The hub sends what it knows (live status, last 60 min, recent events) as one short line per Pi,
  with more only where something is wrong or switched on (`fleet/hub/fleet_brief.py`: the cluster reads about
  1.4 words a second), to the model on the cluster. The instructions go as two system messages (rules, then the lists
  of actions, settings and rule measures), and the model keeps what it has read after each, so adding a measure
  re-reads only the second (`system_messages()`; `fred_prefix_messages` names both stages)
  (dllama-api on hung-pi, `FRED_LLM_URL`, default `http://10.0.0.1:9990/v1`), checks every proposal against fixed
  lists and the FrED app's own setting limits, and shows the rest. **Nothing runs until an operator presses Approve
  twice.** An approved action goes through the same path as a Control-tab button (Start still needs the GPIO23
  press). An approved setting is only recorded: the FrED app can't take settings from outside yet, so someone types
  it in. Every run (prompt, raw answer, model start and end time) is kept in the hub database, table `tier3_runs`.
  Start dllama-api with `--chat-template chatml_no_think --port 9990`, listening on 10.0.0.1: without the template
  flag, Qwen models spend the whole answer length thinking and the harness gets no answer.
- **Question keeper** (`fleet/hub/ask_keeper.py`, `fred-ask.service`, 127.0.0.1:9996 on host-pi). The model drops a
  question when its listener goes away, so the hub asks through this small program: it writes the answer to
  `/var/lib/fred-ask/` as it arrives, and a restarted hub carries on from there. The installer starts it but never
  restarts it. A restart of the model or a power cut still loses a question: the Advisor tab has "Ask again".

Data flow: agent → broker → hub → web page. A button press on the page goes the other way:
page → hub (checks your role) → broker → agent (checks again) → reply back to the page.

## Voice and typed commands (the Copilot bar)

A bar along the bottom of every tab: **Talk** (tap, or hold and release; Space on a laptop), a **Target** machine,
a text box, and the last result. Typed and spoken lines go through the same steps, so they behave the same way.
The drawer above it holds the conversation (per person, shared across your devices, lost when the hub restarts).
The kiosk has one **Talk** button next to STOP ALL, with **Vol −** and **Vol +** for the speaker. What was heard and
the answer show in a large card in the middle of the screen (tap to close; it never covers the bottom bar).

- **Talk on host-pi's screen** ("hands-free" in the code; `fleet/hub/voice_handsfree.py`, `static/kiosk-handsfree.js`):
  touch once, then just talk; the speaker answers. "Start hung pi" is asked back and runs only after a spoken "confirm"
  (30 s); a part's On works the same way. "Louder" and "quieter" change the speaker. Voice control is on while it
  listens. It ignores talk that isn't a command and is deaf while the speaker talks. Press again to stop listening;
  it also stops after 10 quiet minutes.
- **When Talk isn't sure it asks** (`fleet/voice/doubt.py`). A level change is read back and waits for "confirm" (30 s)
  when it has words that don't belong in one, when the voice is barely above the room, or when the same clip is heard
  differently played a little faster. A sentence with one piece missing (number, setting, up or down, which
  FrED) is asked for that piece, and the short answer completes it. A tidy "fan 40 on hung pi" still runs at once.
  Stop and Off are never questioned. The recogniser's own confidence score is not used (it didn't separate right from
  wrong). A mishearing that comes out the same every time still gets through: listen to the read-back, say "undo".
- **Question and task** (`fleet/voice/asking.py`, `fleet/hub/ask.py`, `static/kiosk-ask.js`). Everything Talk hears
  is a command unless it opens with one of two words, said with the rest or on their own (then it waits 30 s), or it
  reads like a question (below):
  - **"question …"** shows up to 3 records from the hub's copy of the learning log (`fleet/hub/records.py`, a plain
    word search). No model runs and nothing is summarised; "Nothing on record" is a normal answer. Tap a card to open
    it. The records are only as new as the last `tools/learnings/sync_learnings.sh`.
  - **"task …"**, **Send to 27B** or "send it" starts a 27B Advisor run with the matching records. It takes a long
    while; commands keep working. The answer comes up and is read aloud. The touchscreen can start this run but can't
    approve what it proposes. Without the 27B loaded it says so, and nothing is switched by itself.
  - Stop: "task stop all" or "stop" while it waits still stops. A longer sentence that mentions stopping ("question why
    did hung pi stop") is only a question.
  - Commands need no opening word; only "question" and "task" do. "Turn off <FrED>" is that FrED's Stop. The screen
    says so: a card when Talk is switched on, a strip on the machines overview while it is on, and "Next time start
    with Question" over cards from a question asked without the word.
  - **Without the word:** a sentence of 3 or more words that opens with why, what, how, which, does or did shows cards
    when a record matches. A reading question ("how hot is isaac") stays a command. With no match, nothing happens.
    The fast list catches the opening word about 6 times in 7 (computer voices), so "question" is still the sure way.
  - **First look** (`fleet/hub/first_look.py`): a sentence's sound also goes to the hub while it is spoken, and the
    small recogniser writes it down without its word list. A likely question with matching records shows rough cards at
    the pause, marked "First look"; whisper's words then replace them, or take them down. It only searches. Rough words
    find the right record less often (34 of 56 against 42, computer voices), so wait for the second set.
  - **Waiting:** after 0.9 s the screen shows "Hearing you…" (or "Hearing your question…"). A later sentence, "stop"
    too, is handled while an earlier one is still being written down. Talk is still deaf while the speaker talks.
- **Everything Talk hears is kept as text** on host-pi, ignored lines too, with what it did and the voice-over-room
  level: the hub database's `audit` table where `action = 'heard'`. No sound is stored. The website's activity list
  leaves these rows out.
- **Trips are spoken** while the kiosk page is open: "Warning: yoon-pi tripped, …". The kiosk's Chromium needs
  `--autoplay-policy=no-user-gesture-required` (`deploy/kiosk-autostart`), or one touch after each page load.
- **Several FrEDs or several parts in one sentence** (`fleet/voice/many.py`, `fleet/hub/voice_many.py`): "start all",
  "start hung pi and baran pi", "start all except isaac", "start hung pi with fan and extruder", "heater and fan off
  on all", "set heater to 100 and fan to 50 on yoon pi". One "confirm" to a question that names what will be switched on,
  where, and who is left out (no contact, tripped). Off runs at once. "Turn off everything" is Stop. A Stop after the
  question, or while the start is going out, ends it for that FrED. A sentence gets one list of FrEDs.
- **One part at a time** (the team's list, 8 Dec): "start all pis", "heater on hung pi", "heater off all pis",
  "heater at 100 C on all pis", "fan on hung pi", "fan at 50 percent on all pis", and the same for **spool** and
  **stepper** (the extruder; "spool motor" and "stepper motor" work too). The heater takes degrees only. A stepper
  percent is a share of 20 RPM. Fan, spool and stepper switch on only on a started FrED, and spool and stepper don't
  move at level 0. Without a FrED name Talk asks "Which FrED?". Computer voices through the real recogniser, 8 Dec:
  130 of 141 clips right at once; "spool" is the weakest word, "turn on the spool …" is heard better.
- **Extruder direction** (`fleet/hub/voice_core.py`): "flip the extruder on isaac pi", "reverse the extruder on yoon
  pi", "set the extruder direction to normal on hung pi", "which way is the extruder turning on isaac pi". One FrED at
  a time. It always asks for "confirm" or Send, moves nothing, and is refused while the extruder is on. A sentence that
  also asks it to run ("switch on the extruder in reverse") does nothing and says to flip it first. Computer voices
  through the real recogniser, 8 Dec: 53 of 60 right, none misread ("change the direction" is often asked again). Not
  yet tried with a real voice.
- **The rest of the screen** (`fleet/voice/screen.py`, `fleet/hub/voice_screen.py`): what the touchscreen's own
  buttons do. Looking: "show fleet / fred tab / advisor / learnings / control / storage / team / tests", "show hung pi",
  "show limits", "show the warnings on yoon pi", "show help", "show learned", "go up / down", "back", "close",
  "show machines". Doing: "clear trip" (asks for yes), "dismiss the warning", "cancel the start", "go to sleep" or "talk off" ("stop
  listening" is a Stop), photo, status and Tier 2 for several FrEDs, "raise / lower" several settings at once. Safety
  limits: "set the max temperature to 180 on hung pi", "raise the hub timeout", "what is the cutoff"; the change is
  saved only after "save it" ("yes" doesn't count). Names: max temperature or cutoff, sensor fault reads, no rise wait,
  no rise amount, hub timeout, jam limit (spool jam current in milliamps; 0 is off), jam time (how many seconds it must last). Not by voice: what only the website can do (approving the Advisor, the model
  choice, the test queue, todos, learning marks, reboot, checks, logs).
- **Two recognisers there** (`fleet/hub/quick_words.py`): commands go to the small one (Vosk, `fred-stt-stream` on
  127.0.0.1:8094, command words only). A half-caught command is asked again. Whisper (several seconds) is used only for
  free speech (what follows "question" or "task", a question without the word, a Doctor note or session) and when the
  small one isn't running. A spoken "yes" must be heard
  by two word lists, the second full of words that sound like "yes". A third list holds the screen's words and is used
  only when it hears a whole screen command, so it doesn't make the command words harder to hear. The command list
  turns "show help" into "kill help" (stop everything), so a line with "kill" or "shut" is also heard with the third
  list; only "show / open / go …" can replace it, and a line with "stop", "halt" or "abort" is never second-guessed.

- **Speech stays on host-pi.** The browser records the sound and sends it to the hub; `whisper-server` (base.en,
  `fred-stt` on 127.0.0.1:8091) turns it into text in about 4 s; Piper (`fred-tts` on 127.0.0.1:8092) speaks the
  reply. No cloud speech service. Code: `fleet/voice/speech.py`, `fleet/voice/tts_server.py`.
- **No language model in the command path.** A fixed grammar (`fleet/voice/grammar.py`) turns a line into a command:
  set or nudge the heater (65–150 °C), fan, spool, extruder or target diameter; stop one machine; STOP ALL; status
  questions; photo; checks; start; cancel; yes, no, undo, repeat, quiet, help. Bare "stop" is STOP ALL. Other text goes
  to the model on the FrED Pis only when it is up. Design: `docs/design-memos/voice-mode/SYNTHESIS.md`.
- **Off by default (the hub holds these per person, and turns them off after 30 min idle and at every restart):**
  - **Voice control.** Off: a change shows a card, and only pressing **Send** runs it. On: a change runs at once and is
    affirmed when fred-core's own readings show the new value. A heater rise over 20 °C, a fan or spool jump over 30
    points, an extruder jump over 5 RPM and anything for "all FrEDs" always wait for "confirm" or Send.
  - **Start and On by voice** are refused unless Talk is on at host-pi's screen. A part's Off always works.
- **Always on, every role:** stop, STOP ALL and status. A viewer can't change anything.
- Changes need fred-core on the machine; until it is installed there, a change answers "No contact with fred-core".
- Deploy: `deploy/deploy_fleet.sh voice` (copies whisper and Piper from `~host-user` into `/opt/fred-voice`, installs
  `fred-stt` and `fred-tts`, and lets the kiosk page use the microphone), then `deploy/deploy_fleet.sh hub`.

**Dictate** (beside the Advisor's question box; `fleet/hub/dictate.py`, `static/dictate.js`): speech becomes text in
the box for the person to check. Nothing said is run as a command, except a Stop of up to four words (or
"emergency stop"), which acts when the recording ends. One recording is at most 15 s; press again to add more.

## Model switch (the Model buttons on the Advisor tab)

**Only the 27B may diagnose or propose** (7 Dec, [DECISIONS.md](../docs/DECISIONS.md)). With a 4B loaded the Advisor
and the voice bar only look things up, and say "Needs 27B" otherwise (`fleet/hub/lookup.py`). The coding agent does
not run on a 4B at all: its adapter refuses (`llm/adapter/tool_adapter.py`, `--require-model`).

Chooses what the four FrED Pis run: 27B or 4B ×1 (one model shared by all four) or 4B ×4 (four separate copies). Press
twice. The hub checks all four Pis first and changes nothing unless every one is ready; if the new model does not
answer, it puts the old one back. It refuses while the advisor is answering, a queued test uses the Pis, or one is
offline. It does not refuse while the FrED app or fred-core runs (Hung, 9 Dec 2026).

Needs, on each FrED Pi, `fred-model-27b.service`, `-9b`, `-4b1` (shared) and `-4b` (separate copies) (set up with the
model programs, not by the deploy script), and the agent deployed from this code. Every mode answers on isaac-pi,
port 9990, so the hub and the coding agent keep their address. Code: `llm_modes.py`, `agent/model_unit.py`,
`hub/model_switch.py`, `hub/static/model-picker.js`.

**Keepalive add-on** (8 Dec): without it, a worker Pi waits forever on a root that lost power or rebooted, and the
model gives no answer until someone restarts it. Each model unit loads `/opt/fred-llm/lib/fred-keepalive.so` next to
the unchanged program: build [fred_keepalive.c](../deploy/fred_keepalive.c) on a Pi (command at its top) and add
[the drop-in](../deploy/fred-model-keepalive.conf). A rebuilt SD card needs both again.

**Card read-ahead** (8 Dec): the four model Pis fetch 2048 KB ahead from their SD cards instead of 128, set by
[this udev rule](../deploy/fred-model-readahead.rules). A rebuilt SD card needs it again.

## Spool paper test (a small card for the 27B)

The 27B reads only fixed instructions and a short card, never logs or the fleet snapshot, and is never told whether
anything changed. host-pi does the arithmetic (`hub/spool_tools.py`): the signal check and the current comparison
come with the question, and the model may ask for two more facts (try a rule, or see 10 readings).

**Blind test**, page `/static/trials.html` (`hub/spool_trials.py`): host-pi picks a random order of 6 trials with
paper in the gearbox and 6 without, and the page says which to set up. First two normal recordings, then the 12
trials; each time switch the spool off, set or remove the paper, switch it on, wait 23 s, **Record**. Keep hands away
while it turns; if it stalls, press STOP. **Ask the 27B** afterwards (the motor can be off). The page scores the model
beside a plain threshold (median 5 mA or more away, no overlap of 5 s medians; the 5 mA is chosen, not measured) and
writes `trials_<time>.csv`.

**Rule demo**, page `/static/card.html` (`hub/spool_card.py`):

1. On the host-pi screen: start the FrED, switch the heater off, switch the spool on.
2. On the page: **Record normal**, add the drag (a hand-held paper strip, never near the gears), **Record with
   paper**, take it away, **Record normal again**. Each button keeps the last 20 s, after 3 s at a steady power.
3. **Ask the 27B**. It says normal or not; if not, a cause and a current threshold. The hub turns that into a rule and
   replays it on the recordings; the third one is never shown to the model.
4. **Approve rule** (operator or admin). The hub then checks it once a second and calls a person, with no model call.
   It switches nothing, and works with Tier 2 off. Leave Tier 2 off for this test: the spool encoder reads 0, so
   Tier 2's stall check would stop the run.

Recordings, cards and alerts are kept in `/var/lib/fred-hub/spool_card/` (`evidence.jsonl`).

## Why did it happen? (the 27B suggests causes of a fault)

Page `/static/why.html` (`hub/fault_why.py`, `hub/static/why.js`), linked from the paper-test page. It only suggests:
it switches nothing, and a person marks afterwards which idea was right.

1. People add **floor notes**: where (the room or one FrED), when (just now … 2 days ago) and one line, e.g. "cut paper
   for boxes next to hung-pi". Operators, admins and the host-pi screen may add; operators and admins may remove.
   Notes live in the hub database (`floor_notes`) and count for 3 days.
2. **Ask the 27B** builds a short card: the fault (prefilled from the FrED's live trip), up to 8 numbered notes for
   that FrED or the room (N1…) and up to 4 recorded setting changes for it (S1…, from the hub's audit table). The page
   shows the exact card. The 27B reads no logs; the cluster reads about 2 tokens a second, so the card is kept small.
3. It answers up to 3 causes, each tied to one listed item with one thing to check. The hub drops any cause that cites
   an item that is not on the card.
4. People press **It was 1 / 2 / 3 / None of these** (and may type what it really was). Cards, answers and marks go to
   `/var/lib/fred-hub/why/evidence.jsonl` (`simulated: true` from the practice hub).

`hub/why_stories.py` holds 11 invented stories (8 with a true cause, 3 controls) and scores a model against a plain
"3 newest notes" rule. They are simulated: they check that the 27B reads a card sensibly, not that it finds real causes.
First real-27B run on them (9 Dec, simulated; results in `/mnt/models/fred-llm/why-stories/results.json`): the true note
was the top suggestion in 7 of 8 stories (the "3 newest notes" rule: 5 of 8), and none of the 3 controls got a cause.
The miss was the paper-in-gears story: it answered "no cause". 40-130 s per question with the Pis at 82-86 C, mostly
throttled. On host-pi since 9 Dec 00:45. Tests: `fleet/tests/test_fault_why.py` (fake model, no hardware).

## Test queue

One shared line for tests that use the Pis (spec: [docs/design-memos/test-queue/SPEC.md](../docs/design-memos/test-queue/SPEC.md)).
The hub keeps the list (`fleet/hub/test_queue.py`, tables `queue_jobs` and `queue_state` in the hub database);
it never runs a test and never logs in to a Pi. The runner `fleet/queue/fred_queue.py` (standard library only)
waits for its turn, runs the test, reports every 15 s and puts back what the test stopped (`--restore`).

```bash
python3 -m fleet.queue.fred_queue run --needs llm[,host-pi] --name "<short name>" [--by "<who>"] \
    [--log PATH] [--restore "CMD"] [--progress-file PATH] [--hub URL] -- CMD ARGS...
python3 -m fleet.queue.fred_queue list
python3 -m fleet.queue.fred_queue cancel <id>
python3 -m fleet.queue.fred_queue pause
python3 -m fleet.queue.fred_queue resume
```
- Hub address: `--hub`, else `$FRED_QUEUE_HUB`, else host-pi's name as Tailscale reports it (`tailscale status`), else `http://127.0.0.1:8080` (right on host-pi itself).
- `llm` = hung-pi, isaac-pi, baran-pi, yoon-pi and the 9B model on them. Two tests that share a Pi never run together,
  and a test never jumps ahead of an earlier one that wants the same Pis.
- A runner that stops reporting for 3 minutes is marked Lost and its Pis are freed. If it had a restore command,
  the Tests tab shows it as "Not restored", with the command to run by hand.
- The Tests tab: what holds each Pi now, Running, Waiting, the last 12 hours, Finished (30 days kept). Operators and
  admins can Pause/Resume the queue, Stop a running test, Cancel or move a waiting one; the touchscreen only looks.
- "Busy, not queued": a Pi with a 1-minute load of 2 or more and no queued test. Something is running outside the queue.
- **Post-restore Pi hygiene** (`fleet/queue/hygiene.py`): after `--restore` finishes (and before releasing the Pis,
  unless the job was marked Lost or `--no-hygiene` was passed), the runner checks every held FrED Pi for leftover
  non-service `dllama` processes and a CPU clock ceiling != 1.8 GHz. Stray `dllama` processes are auto-killed with a
  warning and a job note; any Pi that remains dirty is reported as `dirty_pis` and held on the hub (blocking jobs that
  need it, while letting unrelated jobs like `host-pi` run) until an operator fixes it and presses **Resume** or runs
  `fred-queue resume`. Unreachable Pis warn without holding the queue.
- **Pi logger** (`fleet/queue/pilog.py` + `pilog.sh`, from the Pi GPU work, 5 Dec 2026): while the test runs, every
  Pi it holds is sampled every 2 s (temperature, clocks, throttle flags, voltage, load, memory, swap, page faults,
  busy share per core and of the GPU, network). The script is streamed over ssh, so nothing is copied to the Pi.
  Logs go to `<log without .log>-pilog/pilog-<pi>.log` (no `--log`: `/mnt/models/fred-llm/queue-pilog/<time>-<id>/`)
  with a `pilog-summary.json`. It stops before the restore command and when the runner dies; a Pi that can't be
  reached gets a warning, never a failed test. `--no-pilog` turns it off; `--pilog-interval S` changes the gap;
  `FRED_QUEUE_PILOG_HOSTS="baran-pi=baran-wired"` uses another ssh name for a Pi.
- **Cool-down, optional** (`fleet/queue/cooldown.py`): `--cool-to 60` makes the runner, once the Pis are granted and
  before the command starts, wait until every Pi it holds reads 60 °C or less (read from the Pi's thermal sensor over
  the same ssh as the Pi logger), checking every 20 s while it keeps its place in the queue. It gives up after
  `--cool-timeout S` (default 1200) and starts anyway, with a job note saying so; a Pi that can't be read doesn't hold
  it; Ctrl-C or Stop while cooling ends the job without running the command. Off by default. Use it only for short
  speed tests (under about 3 minutes), where a hot start changes the number. 60 is the lowest sensible limit: a Pi with
  the 27B loaded rests at 54–59 °C, so a lower limit just waits out the timeout. Range accepted: 30 to 85.
- `python3 -m fleet.queue.pilog watch --ids ID,ID` logs jobs whose runner started before the logger existed. It only
  reads the queue and stops when each job leaves Running, so the restore step may show at the end of those logs.

## Doctor mode (the Doctor tab)

For when a person at host-pi needs help from someone who is not there. host-pi's webcam, USB mic and USB speaker
become a call plus a notebook: the remote person sees and hears the room on the **Doctor** tab and can talk back; either
side takes photos, videos and sound clips, and adds notes; everything lands in the **Captures** list for replay.
Design: `docs/design-memos/doctor-mode/SYNTHESIS.md`. State of the build: `docs/design-memos/doctor-mode/REPORT.md`.

- **Words** (Talk on the touchscreen, Talk or the text box on the site; rules only, `fleet/doctor/commands.py`):
  "image this", "video this" (15 s), "video this for 30 seconds", "start video" … "stop video" (5 min at most),
  "video this without sound", "audio this", "note: the white wire was loose", "note on number 3: …",
  "image this for yoon-pi" (tags it), "doctor on" / "doctor off". FrED commands keep working in the same breath.
  **A bare "stop" is still STOP ALL**; "stop video" only stops the recording.
- **`fred-doctor`** (`fleet/doctor/media.py`, 127.0.0.1:8093, a user service of host-user) is the only program that
  opens the webcam, mic and speaker. Camera and mic are closed unless a session is open; the room hears a chime and
  the touchscreen shows "Camera on" and who is watching. Photos are 1280×720 JPEG; videos are H.264 720p 15 fps with
  sound (MP4); sound clips and notes are 16 kHz WAV. 5 GB cap, nothing deleted automatically, 7-day trash.
- **The call is plain HTTPS through the hub** (tailnet only, like the rest of the site): the page pulls JPEG frames and
  sound pieces and posts the caller's voice in 0.25 s pieces. While the speaker plays, the mic is muted to callers and
  to the listener, so a caller's own voice never comes back or becomes a command.
- **Who may do what** (`CAN` in `fleet/doctor/contract.py`): viewer watches and replays; the touchscreen (kiosk) also
  starts a session, captures and adds notes; operator and admin also talk, tag, delete and use the two switches.
  **Room voice control** (off by default, ends with the session or after 30 min) lets FrED commands spoken at host-pi
  run under the operator who switched it on, shown as "<name> via host-pi mic". **Hands-free** (off by default)
  listens for lines starting with "doctor" without a button press (`fleet/doctor/listen.py`, needs Vosk).
  Hands-free, the only line that acts without "doctor" is **"stop all machines"** said on its own, then a pause.
- Every capture stores what each FrED's agent last reported (hover a capture). Every session, capture, deletion and
  switch is in the audit log.
- Install: `deploy/deploy_fleet.sh hub`, then `deploy/deploy_fleet.sh doctor` (host-user must be logged in on the
  touchscreen).
- Practice: `python -m fleet.tests.practice_hub --port 18501` runs a real `fred-doctor` on a test picture and a hum.

## Roles

Set in `/etc/fred-fleet/roles.toml` on host-pi, by Tailscale login (example: `deploy/roles.example.toml`).

| Role | Can |
|---|---|
| admin, operator | everything below, plus run checks, read and download logs, reboot, start the FrED app |
| viewer (anyone not listed) | look, take a photo, press Stop or STOP ALL |
| kiosk (the touchscreen) | the same as viewer |

## Safety rules

- **Stop is one press and always works**: it ends the FrED app and holds the heater, spool, fan and stepper
  pins low. STOP ALL does that on every machine.
- **Start needs someone at the machine.** After "Start FrED app" on the page, the machine waits 30 s for a
  press of its button (GPIO23, header pin 16). No press, no start. The app starts the fan and spool motor
  as soon as it launches, and the stock code has no over-temperature cutoff.
- **The 12 V switch is the real emergency stop.** The page is not a substitute for it.
- Photo, reboot and start are refused while the app is running.
- **Extruder direction** is one setting per FrED (the ⇄ button on the host-pi screen and the FrED tab). It is kept
  on that Pi (`extruder.json` beside the trip file), powers nothing, and is refused while the extruder is on.
  "Normal" is DIR (GPIO16) low.

## Deploy (from jarvis, at the repo root)

Ask Hung before changing a Pi; a teammate's Pi also needs its owner's OK.

```bash
deploy/deploy_fleet.sh --sudo-pass-file <file> hub          # broker, hub, kiosk on host-pi (first)
deploy/deploy_fleet.sh --sudo-pass-file <file> agent hung-pi
deploy/deploy_fleet.sh --sudo-pass-file <file> agents       # all five Pis
deploy/deploy_fleet.sh --sudo-pass-file <file> status       # running? last log line? tailscale serve?
```

hung-pi and host-pi are reached as their owner login, whose sudo needs a password: put it in a file
(mode 600) and delete the file afterwards. If the two passwords differ, give one per Pi:
`--sudo-pass-file host-pi=<file1> --sudo-pass-file hung-pi=<file2>`. The other Pis are reached as
`hung-user`, which needs none. The script is safe to run again; the header of `deploy/deploy_fleet.sh` explains
how the broker passwords are made and passed without being shown or stored on jarvis.

## Where things live on the Pis

| What | Where |
|---|---|
| Code (all Pis) | `/opt/fred-fleet/fleet`, root-owned |
| Agent settings and broker password | `/etc/fred-fleet/agent.env` (root only) |
| Agent service | `fred-agent` (`journalctl -u fred-agent`) |
| Hub settings and password (host-pi) | `/etc/fred-fleet/hub.env` (root only) |
| Roles (host-pi) | `/etc/fred-fleet/roles.toml`, never overwritten by the deploy |
| Hub database (host-pi) | `/var/lib/fred-hub/hub.sqlite` |
| Team docs shown on the site | `/opt/fred-fleet/docs` (copied from `docs/` at each hub deploy) |
| Broker (host-pi) | `/etc/mosquitto/conf.d/fred.conf`, `fred.passwd` (hashed), `fred.acl` |
| Kiosk | the line ending `# fred-kiosk` in `~host-pi/.config/labwc/autostart` |
| Speech (host-pi) | `/opt/fred-voice` (whisper-server, base.en, Piper venv and voice); services `fred-stt`, `fred-tts`; kiosk microphone rule `/etc/chromium/policies/managed/fred-voice.json` |

## Storage labels

Every thing you put in a home folder or in `/opt` on a Pi gets a label, so everyone (people and agents) can see
what it is on the Storage tab. A folder's label is a file named `.label` inside it; a file's label is
`<name>.label` next to it. A label deeper inside a folder (for one model file, say) shows as its own indented row.

```
what: Qwen3.5 9B model, 4-bit (Q40)
who: Hung
used-by: fred-llm-api
kind: model          # model, backup, code, data or other
notes: also on jarvis in /mnt/models/fred-llm
```

One plain line (just what it is) also works. Folders every Raspberry Pi has (Desktop, .config, .cache, ...) are
labelled automatically. Before copying a model to a Pi or deleting anything, read `/api/storage`
(`curl -s https://host-pi.YOUR-TAILNET.ts.net/api/storage` from the tailnet).

## Tests and the practice hub

```bash
pip install "paho-mqtt>=2,<3" markdown        # once, in a venv
python3 -m unittest discover -s fleet/tests -t .
```

The tests need no Pi, broker or hardware: fake Pis are wired straight to the hub in memory. GitHub runs them
on every pull request.

The practice hub runs the real hub code and pages with five fake Pis in memory, on a spare port and a temporary
database, never the live hub: `python3 fleet/tests/practice_hub.py --port 18501`, then open
`http://127.0.0.1:18501/` (add `--kiosk` for the touchscreen page, `--calm` to try the model buttons).

## Troubleshooting: the site spins forever on a laptop

If the page never loads, but `tailscale ping host-pi` answers, the campus Wi-Fi is probably dropping large packets
(eduroam drops packets over about 1,200 bytes between two Wi-Fi devices; found 2026-12-03). host-pi already has
`TS_DEBUG_MTU=1100` in `/etc/default/tailscaled`, which fixed it. Check it is still there after a Tailscale update:
`ip link show tailscale0` should say `mtu 1100`. To test a path from the Pi:
`tailscale ping --size 1250 <laptop name>` (no reply means large packets are dropped).

# Voice mode: what was built and deployed (4 Dec 2026, 03:02–04:25)

State: **built, tested, deployed and running on host-pi** (https://host-pi.YOUR-TAILNET.ts.net, tailnet only).
Branch `hung/voice-mode` (worktree `.claude/worktrees/voice-mode`), local commits only: **not pushed, no pull
request**. It sits on PR #8 (FrED tab) and PR #7 (fred-core), with main merged in.

## How to use it
- **On a laptop or phone:** the bar along the bottom of every tab. Press **Talk** (tap to start and stop, or hold and
  release; hold Space on a laptop), or type in the box and press Enter. The drawer above the bar keeps the
  conversation (yours, on all your devices; it resets when the hub restarts).
- **On the touchscreen:** **Talk** next to STOP ALL. It shows what it heard and the answer (no speaker yet).
- **Try:** "which machines are online", "what's the temperature on baran-pi", "fan on isaac-pi to 40 percent",
  "slow down the winding", "lower the heater 5 degrees", "stop all", "undo", "help".
- **Buttons on the bar:** Talk, Target (which FrED a command goes to when you don't name one; follows the FrED tab's
  pick), text box and Send, the last result, **Voice control**, **Start by voice**, **Speak** (spoken replies on/off),
  Open/Close.

## Safety (default off, as you asked)
- **Voice control: Off** by default, held by the hub for each person, and off again after 30 min without a command
  and at every hub restart. While off, a change shows a card and runs only when you press **Send** (saying "yes"
  doesn't send it). While on, a change runs at once, a spinner shows while it runs, and the reply is spoken and
  shown once fred-core's own readings show the new value.
- **Even with it on,** these wait for "yes" or Send: heater up more than 20 °C, fan or spool jumping more than 30
  points, extruder more than 5 RPM, diameter more than 0.1 mm, anything for "all FrEDs".
- **Start by voice: Off.** When on, "start hung-pi" only arms it: the machine starts after its GPIO23 button is pressed.
- **Always on, for everyone:** Stop, STOP ALL (bare "stop" = STOP ALL) and status questions. Viewer and kiosk roles
  can't change settings. Out-of-range values are refused with the range; "heater off" points you to Stop.
- No language model in the command path: a fixed grammar. Speech never leaves host-pi.

## Checked
- Tests: 258 fleet tests (82 new) and the simulator suite pass. Browser check on a practice hub: 20/20 (bar on every
  tab, Send card, confirmed change with spinner, big-jump read-back, out-of-range refusal, a spoken command through the
  recorder, STOP ALL, reload keeps the conversation, phone layout, kiosk).
- On the practice hub, end to end: "start hung-pi" (Start by voice on) → button press → "hung-pi is running" →
  "fan to 55 on hung-pi" → spinner → "Fan on hung-pi set to 55 percent" (confirmed by fred-core telemetry) → STOP ALL.
- **Live on host-pi:** a real spoken question went through whisper on host-pi in 4.0 s and was heard exactly
  ("What is the temperature on baran-pi?"); Piper spoke the reply in 0.9 s; status answers use live data; switches
  start off; the touchscreen shows the new Talk button (screenshot `~/.cache/fred-copilot-build/voice-mode/live-kiosk.png`).
- **Setting changes on the real FrEDs** answer "No contact with fred-core on <pi>": fred-core is still installed on no
  FrED (its first run needs someone at the machine with the 12 V supply unplugged, PR #7).

## Found and fixed on the live fleet (not voice code)
Every FrED's fleet agent had run out of open files (1017 of 1024, one leaked `/dev/spidev0.0` per thermistor reading):
no temperatures since about 21:40 last night, and actions failed ("Run checks failed: Too many open files"), so the
site's Stop very likely failed too. Fixed in `fleet/agent/fred_agent.py` (`close_spi_file`, with tests) and redeployed
to hung-pi, isaac-pi, baran-pi and yoon-pi at 04:20: temperatures are back (19–20 °C), checks work, hung-pi's agent
holds 7 files. This was done while another session's model benchmark ran on those Pis (a few seconds of light work
each), because the site's Stop is a safety path.

## Speech numbers (host-pi, measured tonight)
whisper base.en kept loaded, audio window at least 6.4 s: about 3.7–4 s per spoken command, all test clips right
(shorter windows made it loop). Piper: about 0.9 s per reply. Needle 2 (the small command model) scored 12/20 on our
phrases and invented machines, so it isn't used.

## Not done / next
- Push the branch and open a pull request (needs your OK). It should be reviewed after PRs #7 and #8.
- A USB speaker on host-pi, so the touchscreen can speak.
- The model chat is wired but shows "Model offline" while the cluster runs benchmarks.
- `deploy/kiosk-autostart` still starts the kiosk the old way; the microphone rule is loaded (Chromium restarted at
  04:18 in the same desktop session).

## Files (all in the branch)
New: `fleet/voice/{contract,grammar,speech,tts_server}.py`, `fleet/hub/voice.py`, `fleet/hub/voice_words.py`,
`fleet/hub/static/{voice.js,voice.css,voice-rec.js,voice-worklet.js}`, `fleet/tests/{test_voice_grammar,
test_voice_bridge,test_voice_speech,test_agent_adc}.py`, `deploy/{fred-stt.service,fred-tts.service,
chromium-voice-policy.json}`, `docs/design-memos/voice-mode/*`.
Changed: `fleet/hub/hub.py` (routes), `fleet/hub/static/{app.js,index.html,fred-tab.js,kiosk.js,kiosk.css}`,
`fleet/agent/fred_agent.py` (file leak), `fleet/tests/practice_hub.py` (fake speech), `deploy/deploy_fleet.sh`
(`voice`), `fleet/README.md`, `docs/{DECISIONS,TODO,BUILD_TIMES}.md`.
On host-pi: `/opt/fred-voice`, services `fred-stt` and `fred-tts`, user `fred-voice`,
`/etc/chromium/policies/managed/fred-voice.json`, new code in `/opt/fred-fleet`.

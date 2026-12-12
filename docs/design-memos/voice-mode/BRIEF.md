# Council brief: voice mode for the FrED Copilot site (4 Dec 2026)

Lead: Claude Opus (this session). Seats: Gemini Neon (Hung asked for Neon by name), Claude Fable, GPT-6 Luna.
Folder: `docs/design-memos/voice-mode/` in the worktree
`/home/hqh/.t3/projects/fred-copilot/.claude/worktrees/voice-mode` (branch `hung/voice-mode` = PR #8's FrED tab +
latest main). Read `LENS.md` here first: it holds the evidence, today's steps and the assumption log.

## 1. The person's ideas (Hung, 4 Dec 2026, 03:02, condensed)
1. Design and build a **voice mode** UI and UX with Neon. It should **unify chatting across voice and text** on the site.
2. Input by **speech-to-text**, output by **text-to-speech**, in an interface he can see and use easily, **with buttons
   that support the voice mode**.
3. He can **command any FrED to do anything by voice**, e.g. "fans at x %", "slow down FrED winding", "lower heater
   temp". This **skips any LLM**: use a small model "like Needle" to turn voice commands into functions that run the
   factory components.
4. If a **command backend** for the headless FrED is needed, write it.
5. In voice mode, **affirm the command once it has run successfully**, and **show a UI element while it is processing**.
6. Anything **safety-related ships default off**, with a switch he can turn on. Don't ask him anything.
7. Loop until it is fully built, works, and is **deployed on host-pi**. Use parallel agents.

## 2. What exists today (read these, don't guess)
- Screens (practice hub, fake Pis): `~/.cache/fred-copilot-build/voice-mode-shots/today-fleet.png`, `today-control.png`,
  `today-fred.png`, `today-kiosk.png` (800×480 touchscreen). Header: summary line, who you are, red **STOP ALL**.
- Page code (`fleet/hub/static/`): `app.js` (tabs, 2 s poll of `/api/state`, `keyed()` list helper, `ctx()`),
  `util.js` (`h()` DOM builder, `post()` adds `X-Fred: 1`, `toast()`), `fred-tab.js` (setpoints with −/+ and
  two-press confirm), `base.css` (Jarvis Dash tokens), `kiosk.js`/`kiosk.html` (touchscreen page, role "kiosk").
- Hub (`fleet/hub/hub.py`): stdlib `ThreadingHTTPServer`, site on 127.0.0.1:8080 (published tailnet-only by
  `tailscale serve --https=443`, so the site is **HTTPS**, which browsers need for the microphone), kiosk on 8081
  (localhost, also a secure context). POST bodies are capped at 64 KB and need `X-Fred: 1`. CSP: `default-src 'self';
  img-src 'self' data: blob:; style-src 'self'; script-src 'self'` (no inline styles or scripts; `media-src` falls back
  to `'self'`, so a `blob:` audio URL needs a CSP change). Roles from Tailscale login: admin, operator (change
  things), viewer, kiosk (look, photo, Stop). Every action is written to the `audit` table.
- Command paths that exist:
  - Fleet agent actions via `Hub.act(me, pi, action)`: `stop` (all roles), `snapshot`, `checks`, `list_logs`,
    `get_log`, `reboot`, `start_app` (arms; needs a GPIO23 press within 30 s), `cancel_arm`; `Hub.stop_all(me)`.
  - fred-core via `hub.core` (`fleet/hub/core_bridge.py`): `set_setpoints(me, pi, changes)` with keys and limits from
    `fleet/core/api.py` `LIMITS`: `temp_c` 65–150, `fan_pct` 0–100, `spool_pct` 0–100 (open-loop spool power),
    `extruder_rpm` 0–20, `target_diam_mm` 0.30–0.60, PID gains; `request(me, pi, action)` for `start`, `cancel`, `stop`,
    `clear_trip`; `set_mode`. Telemetry per machine in `hub.core.view()`: state (idle/armed/running/tripped), temp,
    heater %, fan %, spool rpm, diameter, setpoints in force, trip reason. fred-core ignores setpoints while idle.
  - **fred-core is not installed on any FrED** (PR #7: needs a human at the machine, 12 V unplugged, for its first
    run). So on the real fleet tonight, setting changes can only be tested against the practice hub's fake cores;
    on the live site they will answer "no contact with fred-core on <pi>". Status reads and Stop work for real.
- Speech on host-pi (Pi 4, 4 GB, 2.9 GB free): whisper.cpp in `/home/host-user/whisper.cpp/build/bin/`
  (`whisper-server` keeps a model loaded and takes `POST /inference` with a WAV), models `ggml-tiny.en.bin`,
  `ggml-base.en.bin`; Piper 1.8.0 venv `/home/host-user/piper-env`, voice `en_US-lessac-medium`; USB mic card 4; **no
  speaker plugged in** (03:12 today). Measured with model load: tiny.en 10.2 s for 11 s of audio (2.6 cores), base.en
  19.3 s; Piper 4.4 s of speech in 5.4 s. Short-command times with a loaded model are not measured yet (lead will).
- Needle (Cactus Compute, Apache-2.0): `pip install cactus-needle`, `needle.Needle(tools=[…]).complete(text)` →
  `function_calls[{name, arguments}]`; Needle 2 is 14 MB, 76–149 ms per call on a Pi 5, ~28 MB RAM; schema
  min/max are enforced while decoding; with more than 5 tools it pre-selects 5 and an unselected tool can't be called.
  "Whistle" (17 MB) turns audio straight into tool calls. No Pi 4 numbers; accuracy on our phrases unmeasured.
- LLM chat: a tool adapter (`llm/adapter/tool_adapter.py`) runs on host-pi as `copilot-adapter.service` in front of
  `dllama-api` on the FrED Pis; the model cluster is busy with benchmarks and often down. There is **no chat on the site
  today**.

## 3. House rules the plan must keep (AGENTS.md, DESIGN.md, PRODUCT.md)
- **Never start anything that powers the heater or motors unless someone is confirmed at that machine** (the GPIO23
  press). Stop is one press, always visible, for every role. The 12 V switch is the real e-stop. *(most at risk)*
- Control stays tailnet-only; nothing goes to the public internet; **no cloud speech services** (no internet resources
  at all on the page: system fonts, no libraries, CSP `'self'`). *(at risk: browser speech APIs that call Google)*
- Jarvis Dash look: dark instrument panel, colour only for state, a calm page is still, plain words, everything
  clickable is a button, descriptions in hover text, one-word warnings, no modal dialogs (two-press confirm instead),
  44 px touch targets, nothing under 12 px on a phone, motion stops with reduced motion, no inline styles. Pages
  self-contained. Show only what you know: say where every number comes from.
- Roles: only admin and operator may change settings or start; viewer and kiosk may look and Stop.
- Hung's choice tonight: safety-related features are **off by default** with a switch to turn them on.
- No code file over 950 lines; tests with fakes (`fleet/tests/`), never a real FrED.

## 4. Settle, with reasons
1. **Verdict on each idea in §1** (1–6): good, bad, or good with changes, one line each.
2. **Where it lives.** A Copilot tab, a panel docked on every tab, or a bar along the bottom? How the same
   conversation shows on a laptop (1440 wide), a phone, and the 800×480 kiosk. What the buttons are (mic, voice
   on/off, speak replies, stop speaking, repeat, target machine…) and which are always visible.
3. **Speech in.** Browser records → host-pi `whisper-server` (tiny.en or base.en, vocabulary prompt) vs the browser's
   own speech API vs the hub's USB mic. Push-to-talk (hold), tap to start/stop, or a wake word? How to end an utterance.
4. **Speech out.** Browser `speechSynthesis` with a local voice vs Piper on host-pi vs both; when the page speaks.
5. **Command understanding.** A fixed grammar (names, synonyms, numbers, relative steps), Needle, or grammar first and
   Needle as fallback? Write the **command catalogue**: each function, its arguments, limits, and what relative words
   mean ("slow down winding", "lower heater temp", "a bit", "all FrEDs"), plus status questions it answers from
   telemetry without any model. What happens with no machine named?
6. **Safety and confirmation.** What exactly is off by default; who may turn it on; per person or hub-wide; does it
   switch itself off? Stop by voice: always on? Act-at-once vs read-back-and-"yes" for changes (heater up vs down,
   fan, spool)? How a misheard number is caught. Kiosk and viewer roles.
7. **Feedback states** from mic press to spoken affirmation (listening, transcribing, understood, running, done,
   failed, refused). What the "processing" element looks like in this visual language, and what "success" means for
   each command (hub accepted? fred-core telemetry shows the new setpoint?).
8. **Chat that isn't a command.** Route to the LLM through the adapter when it's up; what the page says when it's down;
   which questions get answered from live data with no model at all.
9. **Build plan, phasing, cost and risks.** What ships tonight on host-pi, what waits. Architecture (new files, endpoints,
   services), failure modes (whisper down, mic denied, hub slow, fred-core absent), security (audio upload size, who can
   send, CSRF), and a builder split by files so parallel builders never edit the same file.

## 5. Rounds
- **Round 1** (parallel, independent, ≤1500 words): `round1-<seat>.md` in this folder. Answer §4 1–9 with reasons.
  Tag claims O (you read it: name the file), Q (Hung said it), A (assumption). Don't speak for Hung.
- After each round the lead writes `LEDGER.md` (points P1…, each seat's position, agreed/open/dropped).
- **Round 2** (≤900 words): read the ledger and the others' memos; (a) points you now agree with, by ID; (b) concerns
  with the others' plans, each with a fix; (c) your final answer on each open ID in your own words, as "Option A … /
  Option B …, I recommend …". Round 3 only if points stay open.
- Seats are read-only except their own memo. No servers except your own practice hub on a spare port 185xx; never the
  live site, never ssh to a Pi.

# Round 2: Fable seat, voice mode (4 Dec 2026)

Tags: **O** read it (file named), **A** my assumption.

## (a) Agreed
P1, P2, P4, P5, P6 (base.en, window sized per clip: C1), P7 (1.5 s quiet, 10 s max), P9, P10, P15, P20, P21, P23 (3 s), P26, P27 (512 KB), P28 (lead's contract file).

## (b) Concerns with Neon's plan, each with a fix
1. **The page tells the hub whether changes are allowed** (`allow_changes`, `confirm_first`, `confirmed` in the command body: O, `round1-neon.md` §9). Any page or script could send "allowed". *Fix:* the hub holds the switches per login. A read-back returns a one-use ticket tied to that exact command; "yes" sends the ticket back.
2. **Playing Piper through a `blob:` address needs a looser security policy.** *Fix:* decode the returned WAV with the browser's Web Audio and play that; the policy in `hub.py` line 264 stays as it is (A, standard browser behaviour).
3. **"The only running FrED" as a silent target.** The person can't see that rule, and it changes under them when a second machine starts. *Fix:* drop it; only the visible Target button decides.
4. **Clear trip and mode by voice.** A trip is a latched safety guard; mode changes what all four machines do when the link drops (O, `api.py` lines 12–14). *Fix:* keep both as two-press on screen.
5. **Builders B2 and B3 edit shared files** (`hub.py`, `app.js`, `index.html`). *Fix:* the lead adds routes and page hooks first; builders own new files only.
6. **Whisper and Piper each get their own lock**, so both can run at once on a Pi that hit 74 °C (C1). *Fix:* one shared lock for both.
7. **Needle later:** set `NEEDLE_TELEMETRY=0`, and throw away any machine name the person didn't say (C3).

## (c) Final answers on the open points
- **P3.** Option A: 360 px drawer on the right. Option B: bottom bar that opens upward. **I recommend B**: the FrED tab's three columns already fill 1440 px (O, `today-fred.png`), and the same bar serves laptop, phone and kiosk, so there is one layout to build.
- **P8.** Option A: browser voices first. Option B: Piper on host-pi first, local browser voice if Piper fails or takes over 4 s. **I recommend B.** C2 removes my speed objection, and Piper gives the same voice on every device without trusting each browser's "local" flag.
- **P11.** Option A: add clear trip, mode, photo, checks. Option B: add photo only. **I recommend B**: a photo changes nothing; the others stay on screen (concern 4), checks can wait.
- **P12.** Option A: three sizes per setting. Option B: the FrED tab's steps (C6); "a bit" or no word = 1 step, "a lot" = 3, "by N" = N. **I recommend B**: voice and the −/+ buttons then always give the same number.
- **P13.** Option A: picker, tab pick, only-running, ask. Option B: the Target button (set by the last machine named or picked on the FrED tab, whichever is newer), else ask with four buttons. **I recommend B**: one rule, always on screen, and every reply names the machine.
- **P14.** Option A: bare "stop" stops the target machine. Option B: bare "stop" = STOP ALL; "quiet" stops speech. **I recommend B**: a wrong guess costs a run, never safety.
- **P16.** Option A: switch off = changes refused. Option B: switch off = a card with Send / Cancel. **I recommend B**: nothing moves without a press, as on the FrED tab today, and the box is useful from the first minute.
- **P17.** Option A: browser `sessionStorage`. Option B: hub, per login, in memory; off after 30 min idle and at restart. **I recommend B**: a safety switch belongs where the command is run (concern 1).
- **P18.** Option A: start inside "Voice changes". Option B: its own switch, default off, arms only. **I recommend B**: start is the one command that leads to heat, so turning on "fan 40" shouldn't also turn it on.
- **P19.** Option A: a "Confirm first" switch, default off, with an amber warning after a big jump. Option B: that switch, plus a read-back that is always on for heater up more than 20 °C, jumps over 30 points or 5 RPM, and anything from Needle. **I recommend B**: a warning after the change doesn't catch a mishear, and C1 used clean machine-made clips, not a lab with motors. If the lead reads Hung's "default off" as covering this too, make it a third switch.
- **P22.** Option A: my moving line. Option B: `.spin` next to "Sending", `.fresh` on Done. **I recommend B**: both already exist with reduced-motion handling (C6), so no new look.
- **P24.** Option A: always forward unknown text to the model, 20 s wait. Option B: status from live data; forward only typed questions, only when a health check says the model is up; otherwise answer at once with "I didn't get that", three example buttons and a grey "Model offline" chip. **I recommend B**: the model is down now (C4), and a misheard command shouldn't wait 20 s.
- **P25.** Option A: "all FrEDs" changes act at once. Option B: always read back and wait for yes. **I recommend B**: one mishear lands on four machines.

# Voice mode: user lens (stages 0–2, written before the council)

Tags: **O** observed (source named), **Q** quoted from Hung (dated), **A** assumed.
Hung asked for this at 03:02 on 4 Dec 2026 and went to bed with "DO NOT ASK ME ANYTHING … run this to completion".
So stage 3 (questions) is replaced by the assumption log below, and gate 2 (approve the design before building) was
given in advance by that request. Anything safety-related ships **off by default** with a switch to turn it on (Q).

## Top block
1. **Real case.** 2 Dec 2026: a Piper text-to-speech terminal was open on the hub's touchscreen during a check, and on
   3 Dec Isaac posted the whisper settings that work best on the hub (`ggml-tiny.en`, `--step 0 --length 6000
   -vth 0.6 -ac 384`). The team has been trying voice by hand on host-pi, with no loop that does anything. (O, memory
   `fred-pi-access`, WhatsApp export 3 Dec.)
2. **Why it isn't happening already:** there is no way to change a FrED's fan, heater or spool from anywhere but the
   stock app's window (VNC into each Pi). The remote command path (fred-core, PR #7, and the FrED tab, PR #8) is built
   but not merged and not installed on any FrED. Voice has nothing to drive. (O, `gh pr list`, PR #7 body.)
3. **How often:** every extrusion run changes the fan, spool and heater several times (A: from the stock app's
   controls; no run log yet records setting changes). Demo day (9 Dec, 7–9 PM, 7-404) is a fixed showing. (O, memory.)
4. **The case through the design:** "isaac-pi, fan to forty percent" → page shows *Heard* → *Fan 40 % on isaac-pi* card
   with a spinner → fred-core confirms the new setpoint in its telemetry → card turns to *Done*, the page says "Fan on
   isaac-pi set to 40 percent". Today: open VNC, log in, find the slider, drag it: about 6 steps and a minute (A).
5. **Prediction:** in the first real runs after deploy, at least half of setting changes made during a run come by voice
   or the unified box rather than VNC, once fred-core runs on that machine. Log: the hub's audit table already records
   every `core_setpoints` with user and detail; voice adds `via: voice|text`. Today that log exists but has no `via`.

## Objective card
- **Job:** change or ask about a FrED while hands and eyes are on the fibre, from a laptop or the hub's screen.
- **Surface it joins:** the fleet site (`https://host-pi.YOUR-TAILNET.ts.net`, tabs Fleet, Control, FrED, Team) and the
  800×480 kiosk. Screenshots of today: `~/.cache/fred-copilot-build/voice-mode-shots/today-{fleet,control,fred,kiosk}.png`.
- **Non-goals:** no new way to *start* heating without the GPIO23 press; no voice on the public internet; no cloud speech
  service; no LLM in the command path; not a replacement for the 12 V switch.

## Evidence inventory
| Source | What it shows | What it never records |
|---|---|---|
| README tier table (O) | Planned voice: "Push-to-talk. Read commands act at once. Changes need a read-back and a 'yes'." | Whether that read-back is still wanted (today's ask says "affirm once executed") |
| Memory, settled design (O) | "Voice: read commands act at once, changes need a read-back and a 'yes', stop commands act at once." | — |
| host-pi check 4 Dec 03:12 (O) | whisper.cpp built with `whisper-server`, `whisper-cli`; models tiny.en, base.en; Piper 1.8.0 + `en_US-lessac-medium` in `/home/host-user`; USB mic = card 4; **no USB speaker listed** (only HDMI and headphone jack); 2.9 GB free RAM, load 0.26 | Whether the kiosk will have a speaker on demo day |
| Measured 4 Dec 01:45 (O, memory) | whisper `-t 4` on 11 s of audio, model load included: tiny.en 10.2 s, base.en 19.3 s; Piper 4.4 s of speech in 5.4 s | Times for a 2–3 s command with the model already loaded (to be measured) |
| fred-core API (O, `fleet/core/api.py`) | Settings and limits: temp 65–150 °C, fan 0–100 %, spool 0–100 %, extruder 0–20 RPM, diameter 0.30–0.60 mm; requests start/cancel/stop/clear_trip | — |
| Hub (O, `fleet/hub/core_bridge.py`, `hub.py`) | `set_setpoints`, `request`, `act`, `stop_all`; roles: only admin/operator change settings; every action audited | Which channel (voice or click) made the change |
| Needle research (O, 4 Dec, web) | `pip install cactus-needle`; Needle 2 14 MB, 76–149 ms per call on a Pi 5; above 5 tools it pre-selects 5; no Pi 4 numbers | Accuracy on our commands (to be measured) |

## Today's workflow: "turn isaac-pi's fan to 40 %" during a run
| # | Step | Effort | Tag |
|---|---|---|---|
| 1 | Leave the machine, go to a laptop | walk | A |
| 2 | Open the VNC viewer, connect to `isaac-pi:5900`, log in as the owner | ~20 s, a password | O (TODO.md, memory) |
| 3 | Find the stock FrED app window, the fan slider | ~10 s | O (stock app) |
| 4 | Drag to 40, check the number | ~5 s | O |
| 5 | Nothing records who changed it or when | — | O (stock app has no audit) |
With fred-core and the FrED tab (not deployed): open the site → FrED tab → pick isaac-pi → press + on Fan four times
→ confirm. ~15 s, hands on a mouse. (O, `fred-tab.js`.)

## Assumption log (answers I would have asked for)
- A1. Voice is mainly a laptop feature now; the kiosk has a mic but no speaker, so it shows text only until one is plugged in.
- A2. Hung wants commands to act without a "yes" once he has turned voice control on (his words: "affirm the command once
  it is successfully executed"), so the old read-back rule becomes an option, not the default — except for start, which
  still needs the GPIO23 press.
- A3. "Any FrED" means any of the four FrED machines; host-pi has no FrED hardware.
- A4. Typed commands in the same box should behave exactly like spoken ones (unified).

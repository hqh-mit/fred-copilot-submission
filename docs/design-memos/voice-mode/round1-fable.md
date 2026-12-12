# Round 1: Fable seat, voice mode (4 Dec 2026)

Tags: **O** read it (file named), **Q** Hung said it (BRIEF §1), **A** my assumption.

## 1. Verdicts on Hung's ideas
1. **Unified voice and text: good.** One box, one log, one code path. A typed line and a spoken line become the same text before anything else happens (A).
2. **Speech in, speech out, with buttons: good with changes.** Speech must stay on host-pi or in the browser's *local* voices. Chrome's built-in speech recognition sends audio to Google, which breaks the no-cloud rule (O, BRIEF §3).
3. **Any FrED, any command, no LLM: good with changes.** A fixed grammar first, Needle only as a fallback that proposes and never acts by itself until its accuracy on our phrases is measured (O, BRIEF §2: unmeasured). "Anything" excludes start-without-button, clearing a trip, mode and PID gains.
4. **Command backend: good, and mostly exists.** `set_setpoints` and `request` already check role, limits and write the audit row (O, `core_bridge.py` 226–299). Voice needs a thin layer on top, not a new backend.
5. **Affirm after success, show processing: good.** I define "success" as fred-core reporting the new value, not the hub accepting it (§7).
6. **Safety default off: good, but the sentence can be read two ways.** I read it as "anything that could move hardware by voice is off until switched on". The other reading ("safety checks are off") I reject. Flagged as A for the lead.

## 2. Where it lives
**A bar along the bottom of every tab, which opens upward into a conversation drawer.** Reasons: the FrED tab already fills 1440 px with three columns (O, `today-fred.png`), so a side dock would squeeze the setpoints; a separate Copilot tab would hide the machine you are talking about. The drawer is not a pop-up: it pushes nothing, covers only the lower part of the page, and never covers STOP ALL, which stays in the header (O, `app.js` `stopAll`).

```
LAPTOP, bar closed (always visible, 56 px)
+--------------------------------------------------------------------------------+
| [ MIC ]  [isaac-pi v]  [ Type or say a command...                    ] [Send]  |
|  Fan on isaac-pi 30 -> 40 %  . Done 03:41          [Speak: on] [Voice ctl: OFF]|
+--------------------------------------------------------------------------------+

Drawer open (press the last line, or it opens by itself while a command runs)
+-- COPILOT ------------------------------------------ voice control OFF --[Close]+
| You (voice)  "isaac pi fan to forty percent"                             03:41 |
| +- FAN . isaac-pi ------------------------------------------------- Sending -+ |
| |  30 %  ->  40 %         =====------  waiting for fred-core        [Undo]  | |
| +--------------------------------------------------------------------------+ |
| You (typed)  what's the temperature on baran                             03:42 |
| baran-pi: no reading, thermistor open or shorted (fred-core, 1 s ago)          |
+--------------------------------------------------------------------------------+
| [ MIC ]  [isaac-pi v]  [ ...                                       ] [Send]    |

KIOSK 800x480: the existing bottom strip (O, today-kiosk.png, kiosk.html "kbar")
| [ MIC 64px ]  "which are online" -> 5 of 5 online           [   STOP ALL   ]  |
```

- **Always visible:** Mic, target-machine button, text box, the last result line, and the two switches' state.
- **In the drawer:** Repeat (re-speak last reply), Quiet (stop speaking), Undo on a done change for 10 s, Clear log.
- **Target button** shows the machine a command with no name will go to. It follows the last machine named, or the one picked on the FrED tab. Pressing it lists the four FrEDs (A: host-pi has no FrED hardware, LENS A3).
- **Phone:** same bar, target button and switches fold under the text box; mic stays 44 px.
- **Kiosk:** mic button and one result line only. No text box (no keyboard), no drawer. The kiosk role may look and Stop only (O, `hub.py` line 7), so kiosk voice answers status questions and stops; it can't change a setting.

## 3. Speech in
**Browser records, hub passes the sound to `whisper-server` on host-pi, bound to 127.0.0.1.** Start with `tiny.en` plus a vocabulary prompt (machine names, "fan", "spool", "extruder", "percent"); `base.en` took twice as long (O, BRIEF §2).
- The page encodes 16 kHz mono WAV itself, so the hub needs no audio converter (A).
- **Tap to start; it ends on 1.2 s of quiet, a second tap, or 8 s.** On a laptop, holding Space also works. No wake word: an always-open mic next to motors and visitors is a mishear source, and continuous listening costs CPU on the Pi that also runs the hub (A).
- The hub's own USB mic is not used directly: the kiosk's browser can record from it through the same page code (A, untested).

## 4. Speech out
**Tonight: the browser's `speechSynthesis`, restricted to voices marked local** (`voice.localService`). Some Chrome voices are network voices; those must be filtered out or the no-cloud rule breaks (A, to verify per browser). No local voice: the page stays text-only and says "No voice on this device" in hover text.
**Later: Piper on host-pi** for the kiosk, with fixed phrases cached, since Piper is slower than real time (O, BRIEF §2) and the kiosk has no speaker today (O, LENS).
The page speaks only when the input was spoken and "Speak" is on. Typed input gets text only. Replies are one short sentence.

## 5. Command understanding
**Grammar first, on the hub, in Python.** It is instant, testable with plain unit tests, and can't invent a function. **Needle is a fallback, shipped off**, and its output goes through the same checker and always needs a press. Keep the catalogue at five functions so Needle's "pre-selects 5" limit never hides one (O, BRIEF §2).

| Function | Arguments | Limits (O, `api.py` LIMITS) | Example phrases |
|---|---|---|---|
| `stop` | machine or all | none; every role | "stop", "stop isaac", "everything off" |
| `set` | machine, setting, value | temp 65–150 °C, fan 0–100 %, spool 0–100 %, extruder 0–20 RPM, diameter 0.30–0.60 mm | "fans at 40 percent", "baran heater to one twenty", "fan off" (=0), "fan full" (=100) |
| `nudge` | machine, setting, up/down, size | same, clamped at the limit and said so | "slow down winding", "lower heater temp", "fan up a bit", "extruder up by 2" |
| `status` | machine or all, what | read-only | "temperature on hung", "is baran running", "which are online", "any trips" |
| `request` | machine, cancel or start | start still needs GPIO23 | "cancel isaac", "start hung" |

- **Relative steps** are the FrED tab's own −/+ steps, so voice and buttons agree: temp 5 °C, fan 5 %, spool 5 %, extruder 0.5 RPM, diameter 0.01 mm (O, `fred-tab.js` 38–42). "A bit" = 1 step, no word = 1 step, "a lot" = 3 steps, "by N" = exactly N. The base is the hub's desired setting, not the measured value.
- **Synonyms:** winding/spool/winder → `spool_pct`; heater/temp/hot end → `temp_c`; fan/fans/cooling → `fan_pct`.
- **"Heater off"** has no setting (minimum is 65). Reply: "The heater can't be set to off. Say stop isaac-pi."
- **Out of range** is refused with the range, never clamped silently.
- **"All FrEDs":** fine for stop and status. For a change, always read back and wait for a yes, because one mishear lands on four machines.
- **No machine named:** use the target button. If it is empty, ask "Which FrED?" with four buttons. Exception: bare "stop" means STOP ALL. "Quiet" is the word for stopping speech, so the two never collide.
- **Not by voice:** clear trip, mode, PID gains. These stay two-press on screen.

## 6. Safety and confirmation
- **Always on, every role, no switch:** stop by voice or text, and status questions. Stop is never refused (O, `core_bridge.py` line 12).
- **Switch 1, "Voice control", default OFF.** Off: a change is understood and shown as a card with **Send / Cancel**; nothing moves until a press. On: changes act at once (LENS A2), except the read-back cases below.
- **Switch 2, "Start by voice", default OFF.** Even on, it only arms; the page says "Press the button on hung-pi within 30 s" (O, `api.py` states).
- **Who:** admin and operator only. **Held by the hub per login**, not in the page, so the hub enforces it. It switches itself off after 30 minutes without a command and at hub restart (A).
- **Read-back and "yes" (or a press) even when on:** "all FrEDs"; heater up by more than 20 °C; fan, spool or extruder jumping more than 30 points or 5 RPM; anything from Needle. This is the catch for fifteen/fifty mishears.
- **Other catches:** the heard text is shown before the card; the card shows old → new; Undo for 10 s restores the old value.
- **Viewer and kiosk:** status and stop only; a change is answered "Not allowed" (hub already refuses: O, `core_bridge.py` 229–231).

## 7. Feedback states
| State | On screen | Spoken |
|---|---|---|
| Listening | mic button lit, live level bar | none |
| Transcribing | "Hearing…" on the result line | none |
| Understood | card: setting, machine, old → new | read-back only when a yes is needed |
| Sending | **card's top edge carries a thin moving line**, word "Sending" | none |
| Done | line stops, teal dot, "Done", time | "Fan on isaac-pi, 40 percent." |
| Not confirmed | grey dashed chip "Unconfirmed" | "Sent, but isaac-pi hasn't confirmed." |
| Failed | red ring, "Failed", reason in plain words | "Not done: no contact with fred-core on isaac-pi." |
| Refused | grey chip "Not allowed" or "Off" | one sentence why |

The moving line is the only motion and only while something is pending; with reduced motion it becomes a still dashed line (O, `DESIGN.md`).
**Success means:** for a change, fred-core's telemetry shows the new value in `setpoints` with a newer `seq` within 3 s (O, `api.py` TELEMETRY_FIELDS). If the machine is idle, fred-core ignores setpoints (O, BRIEF §2), so the reply is "Saved. isaac-pi is idle, so nothing moves until it starts." For stop: the agent's reply; otherwise "use the 12 V switch" as today (O, `app.js`).

## 8. Chat that isn't a command
Tonight there is no model behind it. Unrecognised text gets "I didn't get that" plus three example phrases as buttons. Later it goes to the adapter when it answers, with a grey "Model down" chip when it doesn't. The model never gets to call the five functions.

## 9. Build plan
**Tonight on host-pi:** bar and drawer, typed commands, whisper input, browser speech out, stop and status for real. **Setting changes work only on the practice hub**, because fred-core is on no FrED (O, BRIEF §2); on the live site the target button should show "no fred-core" so this doesn't look like a bug. **Waits:** Needle, Piper, LLM chat, kiosk speaker.

| Builder | Owns |
|---|---|
| Lead (first) | `fleet/voice/catalogue.py` (settings, synonyms, steps), routes in `hub.py`, `index.html`, `kiosk.html` |
| A | `fleet/voice/grammar.py`, `fleet/tests/test_voice_grammar.py` |
| B | `fleet/hub/voice_bridge.py` (run intents, switches, audit `via`), `fleet/hub/speech.py` (whisper pass-through), its tests |
| C | `static/voice-bar.js`, `static/voice.css` |
| D | `static/voice-rec.js` (record, WAV), kiosk mic in `kiosk.js` |

Endpoints: `POST /api/voice/text`, `/api/voice/audio`, `/api/voice/switch`; switch state inside `/api/state`.
**Security:** the audio route needs its own size cap (8 s of WAV is about 256 KB; today's cap is 64 KB: O, `hub.py` 336), a WAV header check, the `X-Fred` header, one transcription at a time, and no audio kept on disk; the audit row stores the text and `via`.
**Risks:** short-command whisper time on a Pi 4 is unmeasured; whisper invents words on silence (the grammar refuses them harmlessly); motor noise; a microphone permission header may be needed (A, not checked).

# Voice mode: synthesis (4 Dec 2026, 03:38)

Council: Gemini Neon and Claude Fable, two rounds (`round1-*.md`, `round2-*.md`, `LEDGER.md`). GPT-6 Luna was out of
quota (codex limit until 16 Dec) and was left out. Evidence and assumptions: `LENS.md`. Hung asked for it to be built
and deployed without questions, so his choices (section 5) are the defaults below until he says otherwise.

## 1. Verdicts on Hung's ideas
1. **One box for voice and text: good.** Typed and spoken lines become the same text, go through one parser, one set
   of checks and one audit trail.
2. **Speech in, speech out, buttons: good with changes.** All speech stays on host-pi: whisper (base.en) in, Piper
   out. Browser speech recognition is out, because Chrome sends the audio to Google.
3. **Command any FrED with no LLM, via a small model like Needle: good with changes.** A fixed grammar does it
   (instant, testable, can't invent a machine). Needle 2 scored 12/20 on our phrases and invented machines (lead's
   check C3), so it may only *propose* a command for a press, later, switched off by default.
4. **Command backend: good, and it exists.** fred-core (PR #7) and the hub's bridge (PR #8) already take setpoints with
   limits, roles and an audit row. Voice adds a thin layer (`fleet/hub/voice.py`), not a new backend.
5. **Processing element, affirm after success: good.** The card spins while it runs and says "Done" only when
   fred-core's own telemetry shows the new value.
6. **Safety default off: good.** Read as: anything that could move hardware by voice is off until switched on.

## 2. Agreed (a builder can follow this)
1. **Place:** a bar along the bottom of every tab (Talk, Target, text box, Send, last result, switch chips) that opens
   upward into a conversation drawer. STOP ALL stays in the header, never covered. Phone: the same bar, folded.
   Kiosk (800×480): a Talk button in the bottom strip and a 2-line result; no keyboard, no drawer.
2. **Talk:** tap to start and tap to stop, or hold (more than 0.4 s) and release; Space held on a laptop (outside a
   text box). Ends after 1.5 s of quiet or 10 s. No wake word.
3. **Speech in:** the browser records 16 kHz mono WAV (no libraries), posts it to the hub (cap 512 KB, one job at a
   time), the hub sends it to `whisper-server` (base.en, kept loaded, 127.0.0.1:8091) with a vocabulary prompt and an
   audio window sized to the clip but never under 6.4 s (lead's checks: about 3.7 s for a 2 s command, all test clips right; shorter windows made whisper loop). No audio is kept.
4. **Speech out:** Piper on host-pi (kept loaded, 127.0.0.1:8092; about 0.7 s for a short sentence). The page plays it
   through Web Audio, so the security policy doesn't change. If Piper fails or takes over 4 s, a browser voice marked
   local is used; with none, the page stays silent and says so in hover text. The page speaks only spoken turns, only
   with Speak on; the kiosk has no speaker, so Speak is off there.
5. **Commands** (`fleet/voice/contract.py`): set and nudge (heater temperature 65–150 °C, fan 0–100 %, spool
   0–100 %, extruder 0–20 RPM, target diameter 0.30–0.60 mm), stop one, STOP ALL, status, photo, checks, start (own
   switch), cancel a start, yes/no, undo, repeat, quiet, help. **Not by voice:** clear trip, mode, PID gains.
6. **Steps:** the FrED tab's own −/+ steps (5 °C, 5 %, 5 %, 0.5 RPM, 0.01 mm). No size word or "a bit" = 1 step,
   "a lot" = 3 steps, "by N" = exactly N. Out of range is refused with the range, never clamped silently. "Heater off"
   is not a setting: the reply points to Stop.
7. **Target:** a visible Target button: the machine picked on it or on the FrED tab. A machine named in a command
   applies to that command only. No target and none named: the card asks "Which FrED?" with four buttons.
8. **Stop:** bare "stop", "stop all", "everything off" = STOP ALL. "Quiet" stops speech. Stop and STOP ALL by voice work
   for every role, always, behind no switch.
9. **Switches, held by the hub per login, all OFF at hub start and after 30 min without a command:**
   - **Voice control** OFF: a change becomes a card with Send / Cancel; only a press sends it (a spoken "yes" doesn't).
     ON: a change runs at once and is affirmed when fred-core confirms it.
   - **Start by voice** OFF: start is refused. ON: start only arms; the GPIO23 press still starts the machine.
   - Only admin and operator may turn them on. Viewer and kiosk: status, photo and Stop only.
10. **Read-back, even with Voice control ON:** "all FrEDs", heater up more than 20 °C, fan or spool jumping more than 30
    points, extruder more than 5 RPM, diameter more than 0.1 mm, and anything Needle proposes. The card waits for
    "yes" or Send (60 s, then it expires).
11. **Undo** for 10 s after a change (button or "undo"): puts the old value back.
12. **States:** listening (lit Talk, level bar) → transcribing (`.spin`, "Hearing…") → understood (heard text in quotes,
    then the card: setting, machine, old → new) → running (`.spin`, "Sending") → done (`.fresh` glow, "Done", spoken
    affirmation) / unconfirmed ("Sent, not confirmed": grey dashed) / failed (reason) / refused (why, e.g. "Voice
    control is off") / expired.
13. **Done means:** for a setpoint, fred-core telemetry shows the new value (`seq` at least the one sent) within 3 s; if
    the machine is idle, "Saved; it applies when isaac-pi starts". For stop, photo and checks: the agent's reply.
    For start: armed, then the reply says "Press the button on hung-pi within 30 s".
14. **Not a command:** status questions are answered from live data with no model, naming the source. Other text goes
    to the model through `copilot-adapter` only when its health check says it is up (it is down now); otherwise "I
    didn't get that" with three example phrases as buttons and a grey "Model offline" chip.
15. **Security:** the hub enforces roles and switches; the page only shows them. POSTs keep `X-Fred: 1`. The audio route
    has its own size cap and a WAV header check. whisper and Piper run as their own services under `/opt`, on
    127.0.0.1, as a user with no home access.

## 3. Options left
None between the seats. Two small differences were settled by the lead:
| Point | Neon | Fable | Lead |
|---|---|---|---|
| P11 checks by voice | allow (read-only) | can wait | **allow** for admin/operator: it can't move hardware |
| P13 does naming a machine move the Target? | no | yes, newest of last-named and FrED tab pick | **no**: a status question could silently re-aim the next change |
| P24 spoken questions to the model | — | typed only | **typed, and spoken lines that are questions**, only while the model is up (Hung asked for one chat across voice and text) |

## 4. Phasing and risks
- **Tonight (deployed on host-pi):** the bar, drawer and kiosk Talk; whisper and Piper services; the grammar; status,
  stop, STOP ALL, photo and checks working on the real fleet; setting changes working end to end on the practice hub.
  On the live site they answer "No contact with fred-core on <pi>" until fred-core is installed on a FrED (that needs
  a person at the machine and the 12 V supply unplugged, PR #7).
- **Later:** Needle proposals (with `NEEDLE_TELEMETRY=0`), a USB speaker on host-pi, the model chat when the cluster
  is up.
- **Risks:** (1) motor noise in the lab makes whisper mishear: the card always shows what was heard, and big jumps read
  back; (2) host-pi heats up (74 °C during back-to-back tests, no heatsink): one speech job at a time; (3) browsers
  block the microphone on plain http: the site is https, the kiosk is localhost (both allowed).

## 5. The person's choices
(Hung hasn't answered yet; the build uses the agreed defaults above.)

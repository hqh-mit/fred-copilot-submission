# Ledger: voice mode council (round 1 at 03:30, round 2 at 03:36, 4 Dec 2026)

Seats: Neon (`round1-neon.md`), Fable (`round1-fable.md`). **Luna: out of quota until 16 Dec (codex usage limit), left
out per the council rule.**

## Lead's checks (measured on host-pi and jarvis, 4 Dec 03:20–03:33; O)
- **C1. Speech-to-text, short commands, model kept loaded (`whisper-server -t 4`, vocabulary prompt, 4 Piper-made
  clips of 1.9–2.4 s):**
  - full 30 s window: tiny.en 5.6 s per clip, base.en 13.4 s;
  - **base.en with a 5 s window (`audio_ctx` 256): 2.9–3.0 s, all 4 right** ("isaac-pi set the fan to 40%",
    "slow down the winding on hung-pi", "lower the heater temperature by 5 degrees", "What is the temperature on baran-pi?");
  - base.en, 7.7 s window (`audio_ctx` 384): 3.8–4.0 s, all 4 right;
  - **tiny.en with a short window is unusable**: 1.5–2 s, but it heard "I-sik-pi" for isaac-pi and "here" for
    heater, and 3 of 8 clips repeated the sentence 2–3 times and took 13–19 s.
  - `whisper-server` takes `audio_ctx` **per request** (multipart field, `examples/server/server.cpp` line 515), and
    keeps the last value for later requests, so the hub must send it every time: about `ceil(seconds × 50) + 32`.
  - `--convert` works (ffmpeg is on host-pi): a WebM/Opus upload gave the same text in the same time.
  - Peak RSS: tiny.en 166 MB, base.en 256 MB. The Pi reached 74 °C during the back-to-back runs (no heatsink).
- **C1b (04:10, after deploying fred-stt, audio window sent per request):** 256 was not safe after all: one clip took 20 s of whisper's internal retries, 224 timed out, 150 looped "lower lower…" for 56 s. 320 (6.4 s): all 4 right in 3.7 s; 384: all 4 right in 4.2 s. The contract now never sends less than 320 (margin 128).
- **C2. Piper with the voice kept loaded:** 0.64–0.78 s to make 1.9–2.4 s of speech (3.3 s to load the voice once).
  So Piper is about 3× faster than real time once loaded; the "slower than real time" figure in the brief included
  the load.
- **C3. Needle 2 (`cactus-needle` 3.2.10, generation 2, on jarvis, telemetry off), our 5 tools, 20 phrases: 12/20
  right.** Median 476 ms on a desktop CPU; one phrase took 23 s ("wind faster on baran"). It filled in **hung-pi
  when no machine was named** (3 of 3 such phrases), turned "more fan" into fan **down**, "wind faster" into fan up,
  and "drop the heater 10 degrees" into "set heater to 10". The Needle 3 engine isn't published for Linux x86-64
  (404). The package sends usage counts to the internet unless `NEEDLE_TELEMETRY=0`.
- **C4. LLM:** `copilot-adapter` on host-pi answers on 127.0.0.1:9991 but its upstream (dllama-api on yoon-pi
  10.0.0.4:9990) refused the connection at 03:34; the model cluster is busy with benchmarks.
- **C5. Hub service** runs as user `fred-hub` with `ProtectHome=yes`, `PrivateDevices=yes`, `MemoryMax=300M`
  (`deploy/fred-hub.service`): it can't read `/home/host-user`, so whisper and Piper must run as their own services
  on 127.0.0.1, with copies under `/opt`. Piper's venv has no Flask, so its HTTP wrapper is ours (stdlib).
- **C6. FrED tab steps** (`fred-tab.js` `SETS`): temp 5 °C, diameter 0.01 mm, spool 5 %, extruder 0.5 RPM, fan 5 %.
  (Neon's "10 % fan/spool" was a misread.) `base.css` has `.spin` (2.6 s turn, solid dot under reduced motion) and
  `.fresh` (0.6 s glow).

## Points
| ID | Point | Neon | Fable | State |
|---|---|---|---|---|
| P1 | One box, one parser, one audit for typed and spoken | yes | yes | agreed |
| P2 | No browser SpeechRecognition (cloud) | yes | yes | agreed |
| P3 | Where it lives on a laptop | 360 px drawer docked right on every tab; Talk + Copilot toggle at the tab row | 56 px bar along the bottom of every tab, opening upward into a drawer | **open** |
| P4 | Phone | 56 px bottom bar opening upward | same bar, folded | agreed |
| P5 | Kiosk | Talk button in `.kbar` + 2-line result, no keyboard or drawer | mic + one result line in the bottom strip | agreed |
| P6 | Speech in: browser records 16 kHz WAV → hub → `whisper-server` on 127.0.0.1 | yes (tiny.en) | yes (tiny.en) | agreed; **model settled by lead (C1): base.en, `audio_ctx` sized per clip, vocabulary prompt** |
| P7 | Talk: tap to start/stop, hold to talk (>400 ms), Space hold; ends on silence or max | 1.5 s silence, 12 s max | 1.2 s silence, 8 s max, no wake word | nearly agreed; **lead: 1.5 s silence, 10 s max** unless someone objects |
| P8 | Speech out | Piper on host-pi first, browser local voice if Piper fails or > 4 s | browser local voices tonight, Piper later ("slower than real time") | **open**; C2 removes Fable's reason |
| P9 | When it speaks | Speak switch; on for voice turns, off for typed, off on kiosk | only spoken input + Speak on | agreed |
| P10 | Parser: fixed grammar first; Needle off, Phase 2, ≤5 tools | yes | yes, and Needle only proposes, needs a press | agreed; C3 supports "propose only" |
| P11 | Commands by voice beyond set/nudge/stop/status/start/cancel | + clear trip, mode, photo, checks | not clear trip, mode, PID | **open** |
| P12 | Relative step sizes | bit/std/lot: temp 2/5/10, fan & spool 5/10/20, extruder 0.5/1/2, diam 0.01/0.02/0.05 | the FrED tab's own steps (C6); "a bit"/none = 1 step, "a lot" = 3 | **open** |
| P13 | No machine named | Target picker → FrED tab pick (if online) → the only running FrED → ask | Target button (follows last machine named or FrED tab pick) → ask with 4 buttons | **open** (follow last named? the "only running" rule?) |
| P14 | Bare "stop" | not stated ("stop all"/"emergency stop" = STOP ALL) | bare "stop" = STOP ALL | **open** |
| P15 | Stop by voice always on, every role | yes | yes | agreed |
| P16 | Switch semantics when OFF | "Voice changes" OFF = changes refused | "Voice control" OFF = change shown as a card with Send/Cancel; a press sends it | **open** |
| P17 | Where switches live | per person, `sessionStorage` in the browser; off after 30 min idle or tab close | held by the hub per login; off after 30 min idle and at hub restart | **open** (server vs browser) |
| P18 | Start by voice | inside "Voice changes" | its own switch, default off; only arms (GPIO23) | **open** |
| P19 | Confirm before acting when switched on | "Confirm first" switch, default off; amber warning + Undo on jumps > 15 °C or > 35 % | read-back + yes for all FrEDs, heater up > 20 °C, jumps > 30 points or 5 RPM, anything from Needle | **open** |
| P20 | Undo for 10 s after a change (button or "undo") | yes | yes | agreed |
| P21 | States: listening, transcribing, understood, running, done, unconfirmed, failed, refused | yes | yes | agreed |
| P22 | The processing element | `.spin` while running, `.fresh` on done | thin moving line on the card's top edge, still dashed with reduced motion | **open** (visual) |
| P23 | "Done" = fred-core telemetry shows the new setpoint with `seq` ≥ sent; idle → "Saved; applies on start"; stop → agent reply | ≤2 s | ≤3 s | agreed; **lead: 3 s** (telemetry is 2 Hz) |
| P24 | Chat that isn't a command | live-data answers with no model + forward to the adapter (read-only, no tools, 20 s), grey card when down | tonight: "I didn't get that" + 3 example buttons; adapter later | **open** (C4: model down now) |
| P25 | "All FrEDs" for changes | allowed on cores in contact | allowed, but always read back + yes | **open** (part of P19) |
| P26 | Kiosk and viewer: status and Stop only; changes refused by the hub | yes | yes | agreed |
| P27 | Audio upload cap, one transcription at a time, no audio kept | 2 MB, Semaphore(1) | ~256 KB, one at a time | agreed in principle; **lead: 512 KB (16 s of 16 kHz WAV)** |
| P28 | Endpoints and builder split | `/api/voice/{health,transcribe,command,speak}`; 4 builders | `/api/voice/{text,audio,switch}`; 4 builders + lead's catalogue | lead writes the contract file (settled by lead) |

## After round 2 (03:36)
Both seats gave final answers in their own words (`round2-neon.md`, `round2-fable.md`). No swaps.
| ID | Final | How |
|---|---|---|
| P3 | bottom bar on every tab, opening upward | agreed (both B) |
| P8 | Piper on host-pi first, a local browser voice as fallback, played through Web Audio (no CSP change) | agreed (both B; Fable's concern 2 on `blob:` adopted) |
| P11 | photo and checks by voice; clear trip, mode, PID on screen only | lead: checks allowed (read-only; Fable only said "can wait") |
| P12 | the FrED tab's steps; none/"a bit" = 1, "a lot" = 3, "by N" = N | agreed |
| P13 | Target = manual pick or FrED tab pick; a named machine applies to that line only; else ask | lead: Neon's version (a status question must not re-aim the next change) |
| P14 | bare "stop" = STOP ALL; "quiet" stops speech | agreed |
| P16 | switch OFF = Send/Cancel card; only a press sends it, never a spoken "yes" | agreed (Neon's concern 4 adopted) |
| P17 | switches held by the hub per login, in memory; off after 30 min idle and at restart | agreed |
| P18 | separate "Start by voice" switch, default off; start only arms | agreed |
| P19 | with Voice control ON: act at once, except read-back for heater up > 20 °C, fan/spool > 30 points, extruder > 5 RPM, diameter > 0.1 mm, all FrEDs, Needle | agreed (no third switch) |
| P22 | `.spin` while pending, `.fresh` on done | agreed |
| P24 | live-data answers; model only when its health check is up, for typed lines and spoken questions | lead: spoken questions included (Hung asked for one chat across voice and text) |
| P25 | "all FrEDs" changes always read back | agreed |

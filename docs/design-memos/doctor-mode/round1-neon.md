# Doctor mode — Round 1 (Neon)

Tags: **O** observed (file named), **A** assumed. Screenshots (`~/.cache`) and `stt-streaming/FINDINGS.md` were outside the sandbox; hardware/Vosk numbers cite `BRIEF.md`/`LENS.md`.

## 1. Verdicts (ideas 1–7)
1. **Host-pi mic/speaker/camera for diagnosis — Good.** Replaces WhatsApp with machine-linked evidence (`O: LENS.md`).
2. **Remote Doctor tab (live video + two-way audio) — Good with changes.** Relay over HTTPS in v1, not WebRTC (ACL blocks host-pi→member; MTU 1100, `O: BRIEF.md`).
3. **Pi voice commands — Good with changes.** Require `"doctor"` wake prefix hands-free; parse `"stop video"` before bare `"stop"` (`O: grammar.py`).
4. **Replayable segments — Good.** Universal formats (JPEG, H.264+AAC MP4, WAV) with telemetry.
5. **Voice notes — Good.** Store WAV plus whisper text; allow typed notes and inline edits.
6. **FrED voice commands alongside — Good with changes.** `kiosk` cannot change settings (`O: hub.py`); require operator session claim (30-min auto-off).
7. **UI — Good.** Add `Doctor` tab and kiosk recording strip; keep `STOP ALL` and voice bar untouched (`O: DESIGN.md`, `index.html`).

## 2. Live call (idea 2)
**Pick (b)+(c): local host-pi media service (`fleet/doctor/media_server.py`, `127.0.0.1:8093`, matching `fred-stt :8091`/`fred-tts :8092`) relayed by `fred-hub` over HTTPS (`tailscale serve`).**

- **Why not (a) WebRTC in v1:** ACL blocks host-pi→member, `tailscale0` MTU is 1100 vs ~1200 B browser packets, DERP relay, no TURN allowed, Chromium VP8 takes 0.78–1.35 cores vs 0.39–0.59 for `h264_v4l2m2m`, Chromium fights `ffmpeg` for `/dev/video0`, and kiosk lacks `VideoCaptureAllowedUrls` (`O: BRIEF.md`).
- **HTTPS transport:**
  - **Video:** `GET /api/doctor/live.mjpg` (`multipart/x-mixed-replace` JPEG, 640×480@5–8 fps, ~1.5–2 Mbit/s); native `<img>`, zero JS decode, obeys TCP MSS.
  - **Pi→Caller audio:** `GET /api/doctor/call/audio` streams 200 ms 16 kHz mono PCM chunks (32 KB/s; streaming on `tailscale serve` proven in `O: FAST-REPLIES.md`), played via Web Audio in `doctor-call.js` (CSP `default-src 'self'`).
  - **Caller→Pi audio:** `voice-rec.js` posts 250 ms WAV/PCM chunks to `POST /api/doctor/call/talk` during **Hold to talk** (Space; optional **Open mic** VAD) → `:8093/call/play` → PipeWire speaker card 3 (`O: BRIEF.md`).
- **Ownership & echo:** `fred-doctor` runs as desktop user (PipeWire owner, `A`), sole opener of `/dev/video0`. One `ffmpeg` reads 720p@15 MJPEG copy (~0.1 core) into an in-memory fan-out for 640×480 live JPEGs, instant 720p stills, and `h264_v4l2m2m` recording; `/dev/video0` closes 5 s after idle (LED off). PipeWire shares USB mic card 4 with kiosk `Talk` (`A`). During speaker playback +350 ms tail, `fred-doctor`'s **speaker gate** mutes mic frames to `/call/audio` and the listener—zero echo, zero AEC tuning.
- **Delays:** Video <500 ms (≤1 s); Pi→Caller 300–500 ms (≤800 ms); Caller→Pi 400–600 ms (≤1 s).

## 3. Capture (ideas 3–4)
- **Recorder & formats:** `ffmpeg` in `fred-doctor`. Photo: JPEG (1080p ~46 KB idle / 720p in call, `O: BRIEF.md`). Video: MP4 (`h264_v4l2m2m` + AAC 64k + `-movflags +faststart`). Audio: 16 kHz mono WAV (32 KB/s, ~0 CPU, plays everywhere, feeds whisper directly).
- **Limits:** Video **720p@15, 1 Mbit/s** (0.59 core, ~7.5 MB/min; steps to 640×480@15, 0.39 core >76 °C). `"video/audio this"` = 15 s (or `"for N seconds"`); `"start video/audio"` caps at **120 s** (~15 MB / ~3.8 MB) with 15 s warning.
- **"Layered with sound":** Video records room mic ON by default, plus `"silent"` toggle (`"doctor start silent video"`/UI); voice notes layer commentary onto any item.
- **Storage & metadata:** `/var/lib/fred-hub/doctor/<id>.<ext>` (45 GB free, `O: BRIEF.md`); `doctor_items` and `doctor_notes` in `hub.sqlite` (`O: hub.py`). Cap **5 GB**/30 days (auto-prunes oldest unpinned items, audited). Metadata: `#seq`, `ts`, `kind`, `machine` (4 Pis/`room`), `who`, `role`, `source` (`host-webcam`/`fred-camera`/`host-mic`), `duration_s`, `size_bytes`, `has_audio`, `telemetry_json` (`Hub.view()`/`CoreBridge.view()` + 60 s temp/diameter trace via `Hub.history()`/`CoreBridge.history()`).

## 4. Listening on the Pi (ideas 3, 5, 6)
- **Trigger:** Kiosk `Talk` stays unchanged when Doctor is OFF (`O: kiosk.js`). With **Hands-free** ON (30-min auto-off), `fleet/doctor/listener.py` runs **Vosk small** (6.5% core, `O: BRIEF.md`) as wake-phrase spotter; without Vosk, falls back to Talk + UI buttons.
- **Commands vs chat:** Hands-free requires **`"doctor ..."`** (`"hey doctor"`), except `"stop video/recording/audio"` while recording and `"emergency stop"`. On wake, `fred-doctor` chimes, buffers audio (0.3 s pre-roll, ≤10 s; ≤30 s notes), runs `whisper-server` + `grammar.py`, confirms via Piper.
- **Bare `"stop"` safety:** Push-to-talk keeps bare `"stop"` = `STOP ALL` (`O: SYNTHESIS.md`). Hands-free (`via="handsfree"`) **ignores bare `"stop"`**; use `"doctor stop all"`, `"doctor stop <pi>"`, or `"emergency stop"`. **Grammar fix:** match `"stop video/recording/audio"` **before** `_STOP_WORDS` (`O: grammar.py:332`).
- **Target of `"this"`:** `"image/video/audio this"` uses host-pi webcam/mic, tagged with active Doctor machine (`room` default; `"for baran-pi"` tags `baran-pi`). `"photo of yoon-pi"` calls FrED `do_snapshot` (`O: fred_agent.py:426`) and saves a `doctor_items` copy (`source="fred-camera"`).
- **Identity & role:** `kiosk` (`O: hub.py:62`) may capture, add voice notes, check status, Stop/STOP ALL. FrED changes/checks/starts via host-pi mic require `admin`/`operator` to enable **"Host-pi FrED control"** on Doctor tab (audited `<user> (host-pi mic)`, 30-min auto-off, obeying `Voice control`/`Start by voice` and read-back, `O: voice.py`).
- **Caller isolation:** Speaker gate drops mic frames during speaker playback +350 ms tail.

## 5. Voice notes (idea 5)
- **Attach:** `"doctor note <text>"` attaches to newest item (or standalone note item if none in 30 min); `"doctor note on number 4 <text>"` attaches to `#4`. Cards also offer `[+ Voice note]` (`voice-rec.js`, ≤30 s) and typed notes.
- **Audio + text:** Keep 16 kHz WAV (≤960 KB) **and** transcribe asynchronously via `whisper-server` (`speech.LOCK`); audio plays immediately while `.spin` shows `"Transcribing…"`.
- **Edit & delete:** `admin`/`operator` edit inline (`edited_ts`) or delete via two-press confirm (`DESIGN.md`), soft-deleting rows, removing files, auditing. `kiosk` adds notes only.

## 6. Screens (idea 7)
Follows `DESIGN.md` (`#04090b`, `.pnl`, `.hb`, 44 px targets, no inline styles/modals); `STOP ALL` stays in header and `voice.js` bar at bottom (`O: index.html`, `voice.css`).

- **Laptop `Doctor` tab (`#doctor` in `app.js`, between `FrED` and `Team`):**
  - **Left (Live & Call):** Lamp + state (`Standby`, `Live`, `On call · <who>`, `Recording · 0:14` amber, `Camera off` grey); `<img src="/api/doctor/live.mjpg">` (pauses when hidden + **Pause**); live telemetry + machine tags (`Room`, 4 Pis). Controls: **Join/Leave call**, **Hold to talk** (Space) + **Open mic**, **Room audio On/Mute**, **Hands-free**, **Host-pi FrED control** (two-press, amber); **Photo**, **FrED photo**, **Start/Stop video** + **Sound On/Off**, **Start/Stop audio**.
  - **Right (Captures & Notes):** Machine filters + disk meter; newest-first cards (`#seq`, kind, machine, time, who, duration) expanding inline to `<img>`/`<video>`/`<audio>`, telemetry + 60 s SVG temp trace, notes (`<audio>`, text, **Edit**, two-press **Delete**), `[+ Voice note]` + typed note, **Re-tag**, **Download**, two-press **Delete item**.
- **Phone (`<700 px`):** Single column: 16:9 live view, 44 px bar (`Join call`, `Hold to talk`, `Photo`, `Video`), tags, list; folded voice bar unchanged (`O: voice.css`).
- **Kiosk (800×480, `kiosk.html`/`kiosk.js`):** Header adds `Doctor` toggle; `STOP ALL`, `Talk`, and 4 FrED tiles + `Stop` stay visible. When camera/mic/call/recording is active, a 46 px **Doctor strip** under header shows state (`CAMERA ON · Hung`, `ON CALL · Hung`, `REC VIDEO 0:14`, `LISTENING`) + 44 px **Photo**, **Rec/Stop**, **Mute**, **End**; last capture shows in `msgArea`.

## 7. Safety, privacy, and security
- **Demo-day indicator (7-404):** Kiosk Doctor strip shows active camera/mic/recording and caller; `/dev/video0` closes 5 s after idle (LED off); kiosk **Mute/End** cuts call/camera/mic immediately.
- **Hub-enforced roles (`hub.py`, `fleet/hub/doctor.py`):** `viewer` = watch video, replay items/notes, `STOP`/`STOP ALL` only. `kiosk` = capture, add notes, hands-free toggle, Mute/End, Stop (no delete; FrED changes need operator claim). `operator`/`admin` = all controls + delete + claim.
- **Audit & caps:** Audit calls, watches, captures, edits/deletes, hands-free, claims (`via: doctor`). Require `X-Fred: 1` (`O: hub.py:338`), hex IDs `^[0-9a-f]{12}$`, CSP adds `media-src 'self'`. Caps: `/call/talk` ≤64 KB/chunk + single speaker lock (10 s timeout); voice note ≤1 MB (30 s WAV, `speech.wav_info()`); text note ≤1000 chars; max 4 MJPEG viewers.

## 8. Phasing, cost, and risks
- **v1 (by 9 Dec):** All 7 ideas — `fred-doctor`, `DoctorBridge`, SQLite, HTTPS live/intercom, capture+telemetry+notes, grammar fixes, Vosk hands-free (Talk fallback), operator claim, laptop/phone/kiosk UI, fake tests.
- **v2:** PipeWire `module-echo-cancel` full-duplex, caller-voice mix in video, streaming Piper (`FAST-REPLIES.md`), report export.
- **CPU (4 cores, no heatsink, 74 °C `O: SYNTHESIS.md`):** Steady call + 720p15 H.264 + Vosk ≈ hub/kiosk 0.25 (`A`) + H.264/MJPEG 0.65 (`O: BRIEF.md`) + audio 0.05 (`O`) + Vosk 0.065 (`O`) = **~1.02 cores** (~150 MB of 2.5 GB RAM). Whisper spike (+3.0 cores, 3.7 s, `speech.LOCK`) drops MJPEG to 2 fps; >76 °C steps video to 480p15 (0.39 core).
- **Risks & kill tests:** (1) *`tailscale serve` buffers streams* → `curl -N` MJPEG/PCM, first chunk <0.5 s. (2) *Speaker triggers commands/echo* → play `"doctor stop all"` at vol 0.60, hands-free ON; 0 triggers. (3) *`"stop video"`/chat `"stop"` fires `STOP ALL`* → grammar/bridge tests. (4) *Thermal throttle* → 5-min soak (`vcgencmd get_throttled` + 480p fallback). (5) *PipeWire/`/dev/video0` conflict* → concurrent `fred-doctor` + kiosk `Talk` + live + MP4.

## 9. Builder split
- **Lead first:** `fleet/doctor/contract.py` (schema, limits, `MediaClient`), `fleet/voice/contract.py` (`doc_*` intents), `fleet/hub/hub.py` (`DoctorBridge`, `/api/doctor/*`, `media-src 'self'`), `index.html`/`app.js`, `practice_hub.py`.
- **Builder A:** `fleet/voice/grammar.py`, `fleet/hub/voice.py`, `fleet/tests/test_doctor_grammar.py`.
- **Builder B:** `fleet/hub/doctor.py`, `fleet/tests/test_doctor_bridge.py` (in-memory SQLite + `FakeMediaClient` + fake `stt`).
- **Builder C:** `fleet/doctor/media_server.py`, `client.py`, `listener.py`, `deploy/fred-doctor.service`, `fleet/tests/test_doctor_media.py` (`--fake` `testsrc`/`sine` + speaker-gate test).
- **Builder D:** `fleet/hub/static/doctor-tab.js`, `doctor-call.js`, `doctor.css`, `kiosk.js`, `kiosk.css`, `fleet/tests/test_doctor_e2e.py` (headless browser, `:18600+`).
- **Done:** tests <60 s, zero hardware/live-hub calls, files <950 lines, zero CSP/console errors, `STOP ALL` visible, practice hub verified before deploy OK.

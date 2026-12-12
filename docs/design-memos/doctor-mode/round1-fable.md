# Doctor mode: round 1, Fable (4 Dec 2026)

Tags: **O** read (file named), **A** assumed. No server run, no Pi touched.

## 1. Verdicts
1. **Doctor mode: good.** It answers the real case in LENS.md.
2. **Remote caller, live and two-way: good with changes.** Picture and sound go through the hub over the existing HTTPS, not a browser-to-browser call; talk is one side at a time in v1.
3. **Voice capture commands: good with changes.** Always-on listening needs the word "doctor" in front. `grammar.parse()` already turns "image/picture/camera" into a FrED photo (O `fleet/voice/grammar.py` step 2b), so doctor commands must be parsed first.
4. **Replayable items: good.** The report can cite them, so they are built first.
5. **Voice notes: good.** Sound and whisper text both kept.
6. **FrED commands at the same time: good with changes.** Room-mic commands have no login, so setting changes need a new switch or a press by a signed-in person (section 4).
7. **UI: good.** One new tab, one kiosk layout.

## 2. The live call
**Choice: (c) + (b).** A new service on host-pi, `fred-doctor` (`fleet/doctor/media.py`, 127.0.0.1:8093, same pattern as whisper :8091 and Piper :8092, O `fleet/voice/contract.py`), is the only owner of `/dev/video0`, the mic and the speaker. The hub relays. A separate process, so a camera fault can't slow the hub's Stop path.

**Why not WebRTC in v1:** untried here, with host-pi unable to open connections to members and MTU 1100 against ~1200-byte packets (O BRIEF §2); the kiosk Chromium would own the camera, so ffmpeg could not record; VP8 720p15 costs 1.35 cores (O BRIEF). Try it after 9 Dec.

**Picture.** One ffmpeg reads the camera at 1280×720, 15 fps, MJPEG copied as is (≤0.17 core, O) into Python, which splits frames and keeps the newest plus a 10 s ring (one frame per 0.5 s). Only while someone watches, a second ffmpeg shrinks every third frame to 640×360 JPEG (~25 KB, A). The page **pulls** `GET /api/doctor/frame` again as soon as the last one arrived (as `fred-tab.js` does with `/api/core/frame`, O). A slow link gets fewer frames, never growing lag. About 5 fps, ~1 Mbit/s (A).

**Sound, room → caller.** The service reads the mic (16 kHz mono) through PipeWire, so the kiosk's Talk can still use it (A: PipeWire shares a source; first test). The page long-polls `GET /api/doctor/sound?after=<n>` and plays the pieces with Web Audio (O `voice-rec.js` `playWav`).
**Sound, caller → room.** The page posts 250 ms pieces of 16 kHz sound (existing `voice-worklet.js`) to `POST /api/doctor/say-to-room`; the service plays them on the speaker.

**Echo.** No echo canceller without WebRTC, so v1 is **one side at a time**: the caller holds "Speak to room" (or Space). While their sound plays, plus 0.4 s, the service (a) mutes room → caller and (b) feeds silence to the command listener. The service knows when it is playing, so this is a rule, not a guess. Later: PipeWire's echo-cancel module for open two-way talk (A).

**Delays.** Picture ≤1 s (accept 1.5 s); sound ≤0.6 s each way (accept 1 s).

## 3. Capture
- **Who records:** ffmpeg inside `fred-doctor`, not the browser (WebM replays badly in Safari, A).
- **Photo:** the camera's own 720p JPEG, copied. "Image this" saves the frame from **when the command began** (from the ring), since recognition takes 0.5–4 s and hands move.
- **Video:** frames piped to a third ffmpeg: hardware H.264, 720p15, 1 Mbit/s (0.59 core, O), AAC sound, MP4: plays in every browser. "Video this" = 10 s; "start video" … "stop video" up to 5 min, then it stops itself with a tone.
- **"Layered with the sound":** room sound is recorded with video by default (motor noise is evidence; replay can mute); "video without sound" drops it. Voice notes are the second layer: a note spoken during a clip is pinned to its second and shown as a mark on the replay bar.
- **Audio:** "audio this" = 10 s, "start/stop audio" up to 5 min; AAC `.m4a`.
- **Storage:** `/var/lib/fred-hub/doctor/<date>/<id>.*`, tables `doctor_items` and `doctor_notes` in the hub's SQLite. Cap 5 GB (45 GB free, O). When full, captures are refused ("Storage full"); nothing deletes itself.
- **Each item:** number in the session (#3), kind, start, length, size, machine (named in the command, else the session Target, else "untagged", editable), who (login, or "host-pi mic"), how (voice / button / typed), session id, who was on the call, and the machine's telemetry at that moment (`Hub.view()`). Replay draws the temperature trace for the clip's span from `/api/history` (O `hub.py`).
- **Serving:** `GET /api/doctor/file?id=` with byte ranges (Safari video needs them, A); the hub finds the path by id.

## 4. Listening on the Pi
- **Phase 1:** doctor commands through Talk and the typed bar (whisper, as today).
- **Phase 2:** always-on Vosk with the command word list (6.5 % of a core, 75/84, O FINDINGS.md) while a session is on, behind a **Listen** switch, off until a real-voice test passes.
- **Commands vs conversation:** always-on acts only on "doctor, …". Without it nothing happens, with one exception: "stop all", "stop everything", "emergency stop", or the single word "stop" with quiet on both sides = STOP ALL (Hung's 4 Dec stop rule, O FINDINGS.md). "Stop" inside a sentence, and "stop video", don't.
- **"This"** = host-pi's webcam. "Image yoon-pi" = that FrED's own photo (existing `snapshot`), also saved as an item.
- **Identity:** room-mic commands run as `{"user": "host-pi mic", "role": "kiosk"}`: capture, notes, status, photo, stop. A setting change heard in the room becomes a card a signed-in operator sends from their page. A new switch **Room voice control** (off; admin or operator; ends with the session) runs it under that person's role, audited "Hung via host-pi mic", read-back unchanged. Start by room voice: refused.
- **Caller's voice as a command:** blocked by the gate in section 2. The caller commands through their own voice bar, under their own login.
- **Answers for busy hands:** speaker tones (shutter, rising, falling, buzz).

## 5. Voice notes
"Doctor, note …" records until 1.5 s of quiet or 30 s. It attaches to the clip being recorded, else the newest item of the session if under 10 min old, else it stands alone. "Note on two …" picks by number. Kept as **both**: WAV (the truth) and whisper text (labelled "heard by whisper"). Text is editable by its author, operators and admin; sound never. While a clip records, transcription waits ("Text pending") so whisper doesn't starve the encoder.

## 6. Screens
**Laptop Doctor tab.** Left: live picture with chips (Live / Off / Stale, "0.6 s behind", "host-pi webcam"). Below: `Start session`/`End`, `Listen: On/Off`, `Speak to room` (hold), level bar, `Photo`, `Video` (timer while recording), `Audio`, `Note`, Target chip. Right: items by session, newest first: number, thumbnail, kind, machine, who, time, length, note count. Pressing one puts replay in the left panel (`Back to live`): player, telemetry at that time with its source, notes (play, text, edit), machine tag, Download, Delete (two-press).
States: off, starting, live, stale, recording, on call (names), speaking, room speaking, storage full, service down. STOP ALL stays in the header and the voice bar at the bottom (its Talk = commands; "Speak to room" = conversation).
**Phone.** One column: picture, call and capture buttons, list; replay full width.
**Kiosk, session on.** Tiles shrink to 2×2 on the left 480 px. Right 320 px: self-view at 2 fps (so the person can aim), "On call: Hung", last heard line, last capture ("#3 Photo · baran-pi"). Header lamp: "Camera on" (amber) / "REC 0:12" (red). Bottom: `End doctor`, `Photo`, `Video`, `Talk`, `STOP ALL`. Session off: a `Doctor` button.

## 7. Safety, privacy, security
- The camera and mic are open only during a session. Either side may start one; a remote start plays a chime and lights the kiosk lamp; anyone at the kiosk can end it. It ends after 30 min unused.
- Viewer: watch, listen, replay. Operator and admin: also talk, capture, note, tag. Delete: admin, or the author within the session; trash kept 7 days.
- Audited (`Hub._audit`, "doctor"): session start/end, join/leave, capture, note, edit, delete, switches.
- Caps: sound piece ≤32 KB, 8 per second, one speaker at a time; note ≤1 MB; one clip at a time; 4 watchers; photos 1 per second. POSTs keep `X-Fred: 1`. The service listens on 127.0.0.1 only.

## 8. Phasing, cost, risks
**v1 by 9 Dec, in this order:** (a) service, items, Doctor tab, live picture, capture by button / Talk / typed, notes; (b) two-way sound with the gate; (c) always-on "doctor …". **Later:** H.264 live, echo cancelling, WebRTC trial, "save the last 30 s".
**CPU (cores):** camera 0.1 + live 0.2 (A) + Vosk 0.07 + clip 0.6 while recording ≈ 1 of 4; whisper bursts take 3.
**Risks and the test that kills each:**
1. The service can't share the mic with the kiosk's PipeWire session → record from both at once on host-pi.
2. The gate leaks echo → a real call: the caller hears no echo, and "doctor image this" said by the caller fires nothing.
3. Vosk false fires in real talk → 10 min of real conversation: ≤1 false capture, ≥8 of 10 commands right; else Listen stays off.
4. Picture lag through the relay → film a stopwatch; over 1.5 s → smaller frames.
5. Piped frames lose sync with sound → clap test, ≤0.2 s.
6. Heat (74 °C seen, O SYNTHESIS) → 5 min of everything at once under 80 °C.

## 9. Builder split
**Lead first:** `fleet/doctor/contract.py` (commands, limits, item fields, routes, service API); route hooks in `hub.py` calling a new `fleet/hub/doctor_routes.py`; a `say()` hook in `voice.py` that tries doctor commands first; the tab entry in `app.js`/`index.html`; `fleet/tests/fake_media.py`; `practice_hub.py` flags.
- **A, media:** `fleet/doctor/media.py`, `fleet/doctor/pipes.py`. Tests: ffmpeg `testsrc` and `sine` as devices.
- **B, hub:** `fleet/hub/doctor.py` (`DoctorBridge`: session, roles, caps, audit), `fleet/hub/doctor_store.py`, `fleet/doctor/client.py`. Tests against the fake service.
- **C, words:** `fleet/doctor/commands.py` (`parse_doctor()`), `fleet/doctor/listen.py` (Vosk, "doctor" rule, stop rule). Tests: phrase tables, the 84 clips.
- **D, site:** `static/doctor-tab.js`, `doctor-call.js`, `doctor.css`.
- **E, kiosk:** `kiosk.js`, `kiosk.css`, new `kiosk-doctor.js`.

**Done:** both suites pass in under 60 s; on a practice hub (port 18600+) "image this" makes a JPEG item, start/stop video makes an MP4 a headless browser plays, a note attaches, a viewer is refused capture, STOP ALL is still one press.

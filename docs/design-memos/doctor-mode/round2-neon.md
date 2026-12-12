# Doctor mode — Round 2 (Neon)

## (a) Ledger IDs I now agree with
- **Still agreed:** P1, P7, P10, P13, P16, P17, P23, P24, P26, P27, P29.
- **Newly agreed:** P2 (HTTPS relay in v1 after C1), P3 (`host-user`, C2), P4 (pull JPEG), P5 (long-poll audio), P6 (hold-to-talk only), P8 (720p ring copy), P12 (5 GB refuse, no auto-delete), P14 (v1 step c, `Listen` gated on real-voice test), P15 (C5 bare `"stop"`), P19 (10 min), P20 (`offset_s` marks), P21 (left replay, fixed below), P28 (new files + 1-line hooks, C4).

## (b) Concerns with Fable's plan (and fixes)
1. **No service user (P3, C2):** Running as `fred-voice` breaks PipeWire sharing. **Fix:** Run `deploy/fred-doctor.service` as a `host-user` user service.
2. **Kiosk 800×480 crowding (P22):** A 2×2 grid in 480 px gives ~230 px per tile (clipping readings/`Stop`); adding `End doctor`/`Photo`/`Video` to the bottom bar squeezes `Talk`, `STOP ALL`, `msgArea` (`kiosk.css`). **Fix:** Stack the 4 FrED tiles as 4 rows left (480 px); put `Photo`/`Rec`/`End` in the right 320 px pane below self-view; keep the bottom bar unchanged.
3. **Heard-change card clashes with C4 (P18):** `VoiceBridge` (`voice.py`) stores turns per login; showing a `kiosk` card to an operator edits `voice.py`/`voice.js`, clashing with `hung/voice-fast-replies`. **Fix:** Refuse room-mic setting changes while `Room voice control` is OFF in v1 (speak/show hint); if added later, keep it in `DoctorBridge`/`doctor-tab.js`.
4. **Author-only delete blocks hands-free cleanup (P25):** `"host-pi mic"` items have no login author, so operators cannot delete blurry shots. **Fix:** Let `operator`/`admin` two-press soft-delete into 7-day trash.
5. **AAC audio, seeking, heat (P9, P11):** Audio-only AAC spends CPU and needs transcoding for whisper; MP4 without `-movflags +faststart` delays Safari seeking; 720p15 without a heat guard risks throttling (74 °C seen). **Fix:** Save audio-only as 16 kHz WAV, add `-movflags +faststart`, step to 480p15 >76 °C.
6. **Replay hides live call state (P21):** Replacing live video obscures call status. **Fix:** Keep call audio live, pin `On call · Back to live` above replay, mute replay while holding `Speak to room`.

## (c) Revised plan
- **Media (`host-user`, `127.0.0.1:8093`):** `fleet/doctor/{media,pipes}.py` own `/dev/video0`, PipeWire mic, speaker. One `ffmpeg` feeds a 10 s 720p15 MJPEG ring; watcher-gated resizer serves 640×360 JPEGs (5 s idle stop); capture writes `h264_v4l2m2m` 720p15 MP4 (`+faststart`, 480p15 >76 °C) + AAC or 16 kHz WAV. Speaker gate mutes room→caller and Vosk during playback +0.4 s.
- **Hub & words:** New `fleet/doctor/{contract,commands,listen,client}.py` and `fleet/hub/{doctor,doctor_store,doctor_routes}.py`; 1-line hooks in `hub.py`, `voice.py`, `app.js`, `index.html`; `grammar.py`/`voice.js`/`voice-rec.js` untouched. SQLite + `/var/lib/fred-hub/doctor/` (5 GB cap, 80% warn, 7-day trash).
- **UI & build order:** `doctor-tab.js`, `doctor-call.js`, `doctor.css` (pull JPEG, long-poll audio, hold-to-talk, left replay + `offset_s`, voice/typed notes); `kiosk-doctor.js` (4 left rows, 320 px right pane). Order: (a) service/items/tab/capture/notes → (b) gated audio → (c) Vosk `Listen`.

## (d) Open points
- **P2:** Option A keeps `fred-doctor` (:8093) + HTTPS relay in v1 (WebRTC v2) / Option B uses kiosk WebRTC in v1 after C1. I recommend Option A: Windows on eduroam is untested, and browser WebRTC breaks `/dev/video0` single ownership, burns 0.78–1.35 cores on VP8 vs 0.59 on hardware H.264, and needs kiosk camera policy.
- **P4:** Option A pulls one JPEG per request / Option B streams MJPEG. I recommend Option A: self-paces over relays without lag buildup or pinned threads.
- **P5:** Option A long-polls sequenced audio chunks / Option B streams PCM. I recommend Option A: avoids proxy buffering, recovers cleanly, drops stale audio.
- **P6:** Option A ships hold-to-talk only / Option B adds Open mic VAD. I recommend Option A: under a speaker gate, caller noise mutes the room and blocks commands.
- **P8:** Option A copies a 720p ring frame from speech start / Option B takes a post-parse still. I recommend Option A: whisper takes ~3.7 s, so hands move first.
- **P9:** Option A uses 10 s / 5 min / Option B uses 15 s / 120 s plus `+faststart` and >76 °C 480p fallback. I recommend Option A's limits with Option B's `+faststart` and 76 °C fallback.
- **P11:** Option A saves AAC `.m4a` (10 s / 5 min) / Option B saves 16 kHz WAV (15 s / 120 s). I recommend Option B's WAV with Option A's 10 s / 5 min (~0 CPU, universal replay, whisper-ready).
- **P12:** Option A caps at 5 GB and refuses full / Option B auto-prunes at 5 GB or 30 days. I recommend Option A (plus 80% warn) so evidence never auto-deletes.
- **P14:** Option A builds Vosk in v1 step (c), `Listen` off until real-voice tests pass / Option B ships Hands-free on with 30-min auto-off. I recommend Option A plus 30-min auto-off once enabled.
- **P15:** Option A runs STOP ALL on lone `"stop"` surrounded by silence (C5), excluding `"stop video"` and mid-sentence `"stop"` / Option B ignores bare `"stop"`. I recommend Option A for C5.
- **P18:** Option A names it `Room voice control` (session) with an OFF-state card / Option B names it `Host-pi FrED control` (30 min) and refuses when OFF. I recommend Option A's name (session/30 min) with Option B's v1 refusal to avoid C4 edits to `voice.py`/`voice.js`.
- **P19:** Option A attaches notes within 10 min / Option B uses 30 min. I recommend Option A (10 min) to avoid mis-attaching across tasks.
- **P20:** Option A pins mid-clip notes to `offset_s` on the replay bar / Option B attaches notes only to the item. I recommend Option A: cheap to store, useful on long clips.
- **P22:** Option A adds a 320 px right pane with 2 fps self-view / Option B uses a 46 px strip without self-view. I recommend Option A for aiming, with 4 left rows and right-pane controls keeping `Talk`/`STOP ALL` untouched.
- **P25:** Option A limits delete to admin or in-session author with 7-day trash / Option B lets operator/admin immediate soft-delete. I recommend Option B's operator/admin two-press delete with Option A's 7-day trash.
- **P28:** Option A isolates doctor code in new files with 1-line hooks / Option B edits `grammar.py` and `voice.py`. I recommend Option A to minimize C4 conflicts.

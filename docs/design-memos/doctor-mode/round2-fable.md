# Doctor mode: round 2, Fable (4 Dec 2026)

Tags: **O** read (file named), **A** assumed. No server run, no Pi touched.

## (a) Agreed
P1, P3 (run as host-user, settled by C2), P7, P10, P13, P16, P17, P23, P24, P26, P27, P29. I also give way to Neon on P5, P11, P19 and P25 (details in d).

For the lead (P3): the service writes the files and the hub, another user, serves them, so the capture folder needs a shared group.

## (b) Concerns with Neon's plan, each with a fix
1. **Whisper after every wake word.** Each "doctor …" would cost ~3.7 s and 3 cores (O BRIEF §2), so "stop video" lands 4 s late and fights the video encoder. **Fix:** Vosk decides the fixed capture commands and the stops itself. Whisper runs only for notes and for FrED lines with numbers.
2. **Photo mode switch (1080p idle, 720p in a call).** Changing mode means reopening the camera (~1 s, O BRIEF table) and two code paths. **Fix:** one mode, 720p, always; the still is copied from the ring. A 1080p "detail photo" later.
3. **Stream for the picture.** On a slow link a stream queues frames, so the picture falls behind and stays behind; it also depends on `tailscale serve` not buffering (Neon's kill test 1). **Fix:** pull (P4).
4. **Auto-prune at 30 days.** Evidence should never delete itself. **Fix:** refuse at the cap, keep Neon's disk meter.
5. **Bare "stop" ignored.** This contradicts Hung's rule C5. **Fix:** P15 below.
6. **Edits to `grammar.py`, `voice.py`, `fleet/voice/contract.py`.** Conflicts with two other branches (C4). **Fix:** P28 below.
7. **One builder for site, kiosk and browser tests.** Too much for one builder (30-minute limit, O AGENTS.md). **Fix:** site and kiosk are separate builders; the lead runs the browser check at the end.
8. **Adding `media-src 'self'`.** Not needed: `default-src 'self'` already covers video and audio (O `hub.py` `CSP`). **Fix:** leave the policy alone.

## (c) Revised plan
`fred-doctor` (host-user, 127.0.0.1:8093) owns camera (720p15, copied), mic and speaker, only during a session. Picture pulled as JPEGs; room sound streamed; caller sound posted while "Speak to room" is held or latched; speaker gate, 0.4 s tail. Photo from the ring, H.264 MP4 video with sound, WAV audio, 5 GB cap. Vosk "doctor, …" built in v1 but off at deploy until the real-voice test passes. Room mic = kiosk role plus the "Room voice control" switch. Kiosk: Neon's strip plus a way to see the frame. All new files with one-line hooks. Order: items and capture, then two-way sound, then hands-free.

## (d) Open points
- **P2 transport after C1.** Option A: keep the service + hub relay for v1. Option B: WebRTC call through the kiosk Chromium. **I recommend A.** C1 removes only the network doubt, and the laptop through the relay is still untested. The kiosk would own `/dev/video0`, so ffmpeg could not record or take stills, and VP8 costs 0.78–1.35 cores against 0.39–0.59 (O BRIEF). After 9 Dec, try WebRTC for **sound only** through the kiosk (it already has mic permission), which would bring real echo cancelling without touching the camera.
- **P4 picture.** Option A: pull one JPEG per request. Option B: `multipart` stream. **I recommend A** (concern 3); `fred-tab.js` already works this way (O).
- **P5 room sound.** Option A: long-poll. Option B: streamed GET. **I recommend B** (Neon's): less overhead. The page drops anything queued beyond 0.6 s. If the stream test fails, fall back to A.
- **P6 Open mic.** Option A: hold, plus tap to latch on and tap to release. Option B: open mic that sends when it hears sound. **I recommend A.** With the gate, any noise at the caller's end would mute the room for them. B waits for echo cancelling.
- **P8 photo.** Option A: 720p always, frame from the command's start. Option B: 1080p idle / 720p in a call. **I recommend A** (concern 2).
- **P9 video numbers.** Option A: 10 s / 5 min. Option B: 15 s / 120 s. **I recommend 15 s, a 5-minute cap** with a warning tone 15 s before the end, and Neon's step down to 480p above 76 °C. Two minutes is short for watching a temperature settle; 5 min is ~38 MB (A).
- **P11 audio.** Option A: AAC. Option B: WAV. **I recommend B** (Neon's): no CPU, feeds whisper directly, 5 min is under 10 MB.
- **P12 storage.** Option A: refuse at 5 GB, nothing deletes itself. Option B: auto-prune at 30 days. **I recommend A**, with the disk meter.
- **P14 hands-free.** Option A: built in v1, off at deploy until the real-voice test passes. Option B: on from the first deploy. **I recommend A**, with Vosk deciding fixed commands (concern 1).
- **P15 bare "stop".** Option A: Hung's rule C5: the word "stop" alone, then a short pause, = STOP ALL; "stop all" and "stop everything" act at once; "stop <machine>" when the name is heard. Option B: ignored. **I recommend A.** My one refinement, for Hung to accept or drop: "alone" means quiet for 0.5 s before it too, so "…then I stop." in a sentence does not fire.
- **P18 name and card.** Name: **"Room voice control"** (pairs with the existing "Voice control" chip, O `contract.py` `SWITCH_LABELS`). It ends with the session or after 30 min unused. Heard change while it is off: Option A: refused, with the reason on the kiosk strip and the tab. Option B: a card operators on the call can send. **I recommend A for v1.** B needs real edits to `voice.py` (C4). I withdraw my round-1 card.
- **P19 window.** **30 min** (Neon's), same session only. The reply names the item ("Note on #3").
- **P20 pin.** Option A: store the second, show "at 0:12" as a button that seeks. Option B: no pin. **I recommend A**: one column.
- **P22 kiosk.** Option A: tiles shrink, self-view always. Option B: strip only, no self-view. **I recommend B plus two things:** each capture's thumbnail shows over the strip area for 4 s, and a `View` button on the strip swaps the tiles for the camera picture (2 fps, from 127.0.0.1) until pressed again or 20 s. STOP ALL and Talk never move.
- **P25 delete.** **Operator or admin, two-press** (Neon's), but the file goes to a trash folder for 7 days instead of being removed.
- **P28 split, against C4.** Option A: new files with hooks. Option B: edit `grammar.py` and `voice.py`. **I recommend A.** Lead's hooks, one or two lines each: `Hub.__init__` (`self.doctor = DoctorBridge(self)`); `hub.py` `do_GET` and `do_POST` (paths under `/api/doctor/` go to `fleet/hub/doctor_routes.py`; the POST hook sits beside `/api/voice/audio`, before the JSON read); `VoiceBridge.say()` (try `fleet/doctor/commands.py` `parse_doctor()` first); `app.js` `TABS`; `index.html`; `kiosk.js` (mount `kiosk-doctor.js`). Builders: A `fleet/doctor/media.py`, `pipes.py`; B `fleet/hub/doctor.py`, `doctor_store.py`, `doctor_routes.py`, `fleet/doctor/client.py`; C `fleet/doctor/commands.py`, `listen.py`; D `doctor-tab.js`, `doctor-call.js`, `doctor.css`; E `kiosk-doctor.js`, `kiosk-doctor.css`.

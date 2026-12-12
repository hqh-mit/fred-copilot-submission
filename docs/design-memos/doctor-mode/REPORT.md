# Doctor mode: what was built and what state it is in (5 Dec 2026)

Design: [SYNTHESIS.md](SYNTHESIS.md) (council of Fable and Neon, two rounds; Luna had no quota and was left out).
Branch `hung/doctor-mode`, cut from `hung/voice-mode`. **Nothing is committed, pushed or on host-pi.**

## State, part by part

| Part | Files | State |
|---|---|---|
| Words ("image this", "start video", "note: …") | `fleet/doctor/commands.py` | Built, tested (5 tests) |
| Hub: sessions, roles, captures, notes, audit, routes | `fleet/hub/doctor.py`, `doctor_store.py`, `doctor_routes.py`; hooks in `hub.py`, `voice.py` | Built, tested with a fake media service (40 tests) |
| `fred-doctor`: camera, mic, speaker, files | `fleet/doctor/media.py`, `pipes.py`, `client.py` | Built, tested on jarvis with a generated picture and hum, real ffmpeg, real HTTP (15 tests). **Never run on host-pi's real webcam, mic or speaker.** |
| Doctor tab | `fleet/hub/static/doctor-tab.js`, `doctor-call.js`, `doctor.css` | Built; looked at in headless Chromium against a practice hub: live picture, photo, video replay, notes, phone width. No console errors. |
| Touchscreen | `fleet/hub/static/kiosk-doctor.js`, `kiosk-doctor.css` | Built; looked at 800×480: fits, no scrolling. |
| Hands-free "doctor, …" | `fleet/doctor/listen.py` | Built, tested with a scripted recogniser (5 tests). **Vosk is not installed anywhere and no real voice has been tried.** Ships off. |
| Install | `deploy/fred-doctor.service` | `deploy_fleet.sh doctor` added 7 Dec. Not run yet. |

Full suite: 323 tests pass in 17 s (16 skipped: the camera-diameter tests that need numpy and OpenCV, as before).

## Not proven yet (needs host-pi and a person)

1. The real webcam through `ffmpeg -f v4l2 -input_format mjpeg` at 1280×720, keeping every second frame.
2. `pw-record` / `pw-play` from a user service (the commands were only checked with `--help`).
3. The hardware H.264 encoder (`h264_v4l2m2m`) fed from JPEG frames. Measured on 4 Dec as a plain camera-to-file
   run (0.59 of one core at 720p 15 fps), not through this code path. If it fails, `FRED_DOCTOR_ENCODER=libx264`.
4. Sound through a real browser: hearing the room, hold-to-talk, and whether the speaker gate (mic muted to callers
   while the speaker plays, plus 0.4 s) really stops echo with this speaker and mic.
5. Picture and sound delay over the tailnet (frames are pulled one at a time; sound runs about 0.3–0.5 s behind).
6. Hands-free listening with real voices and FrED motor noise.
7. host-pi's load while a model run is going (one camera reader plus one encoder while recording).

## Differences from the synthesis

- Capture numbers (#1, #2, …) never repeat across sessions, so "note on number 3" always means one thing.
- The touchscreen's own view uses the same 640×360 picture as callers, pulled twice a second.
- A caller hears the room only after pressing "Hear the room" (browsers will not play sound without a press).
- A caller replaying a capture drops off the "watching" list after 10 s (they are no longer pulling live frames).

## Hung's answer on the stop rule (5 Dec 2026)

"The stop rule is when I say stop all machines, followed by a pause." Built and tested with fakes: hands-free, only
the whole line "stop all machines" plus a pause is STOP ALL; a lone "stop" does nothing. The Talk button and typed
bar keep voice mode's rule (bare "stop" is STOP ALL). Details: SYNTHESIS.md section 5.

## To try it without any hardware

    python -m fleet.tests.practice_hub --port 18501      # then open http://127.0.0.1:18501/#doctor and /kiosk

Screenshots from this build (not in the repo): `~/.cache/fred-copilot-build/doctor-mode/` on jarvis.

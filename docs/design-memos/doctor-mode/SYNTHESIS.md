# Doctor mode: synthesis (4 Dec 2026, ~15:00)

Council: Claude Fable and Gemini Neon, two rounds (`round1-*.md`, `round2-*.md`, `LEDGER.md`). GPT-6 Luna was out of
quota (Codex limit until 16 Dec) and was left out. Evidence and assumptions: `LENS.md`. After round 2 nothing was
open except four points where the seats swapped sides; the lead settled those (LEDGER "After round 2").

## 1. Verdicts on Hung's ideas
1. **Doctor mode (host-pi's mic, speaker, camera to diagnose at the machines): good.** It replaces phone photos in
   WhatsApp with evidence tied to a machine, a time and its temperature trace.
2. **Remote caller on a Doctor tab, two-way: good with changes.** Picture and sound go through the hub over the
   site's own HTTPS; talk is one side at a time (hold to talk) because there is no echo canceller in v1.
3. **"Image this / video this / start-stop video / audio this" by voice: good with changes.** Parsed before the FrED
   grammar (which already reads "picture" as a FrED photo and bare "stop" as STOP ALL). Hands-free listening needs the
   word "doctor" first and ships switched off until a real-voice test passes.
4. **Replayable items on the site: good.** They are the report's evidence, so they come first.
5. **Voice notes on items: good.** Both the sound and whisper's text are kept.
6. **FrED commands at the same time: good with changes.** The room mic has no login, so it runs as the kiosk
   (capture, notes, status, Stop); setting changes need an operator to turn on "Room voice control".
7. **UI, then build: good.** One new tab, one kiosk layout, no change to STOP ALL or the voice bar.

## 2. Agreed plan (builders follow this)
**Media service `fred-doctor`** (`fleet/doctor/media.py` + `pipes.py`), stdlib HTTP on 127.0.0.1:8093, run as
**host-user** (a user service in the desktop session, so it shares the mic and speaker with the kiosk through
PipeWire; lead's check C2). Only it opens `/dev/video0`, the mic and the speaker, and only while a session is open;
the camera closes 5 s after the session ends. `--fake` uses generated picture and sound, for tests.
1. Camera: one ffmpeg reads MJPEG 1280×720 at 15 fps, copied (≈0.17 core, O); Python splits frames and keeps the last
   10 s in a ring. The live picture is a 640×360 JPEG made only while someone watches.
2. Mic: `pw-record` 16 kHz mono 16-bit, in 100 ms pieces, numbered. Speaker: `pw-play` from 16 kHz pieces.
3. **Speaker gate:** while the speaker plays and 0.4 s after, mic pieces are not sent to the caller and not given to
   the listener (no echo, and the caller's voice can never become a room command).
4. Photo: the 720p frame from **when the command began** (from the ring), saved as is.
5. Video: frames piped into hardware H.264 (`h264_v4l2m2m`, libx264 when absent) 720p15 1 Mbit/s, sound recorded
   beside it as WAV and joined into MP4 (AAC, `+faststart`) at the end. Sound on by default; "without sound" drops
   it. "Video this" = 15 s; "start video" … "stop video" up to 5 min, with a tone 15 s before the end. Above 76 °C
   new clips are 640×480.
6. Audio: WAV 16 kHz; "audio this" = 15 s; "start audio" … "stop audio" up to 5 min.
7. Files live in the service's folder and are served by it (byte ranges); the hub passes them on. 5 GB cap: warning
   at 80 %, new captures refused when full; **nothing deletes itself**. Deleted items go to a trash folder for 7 days.

**Hub** (`fleet/hub/doctor.py` `DoctorBridge`, `doctor_store.py`, `doctor_routes.py`; `fleet/doctor/client.py`):
8. One session at a time. Anyone allowed can start it (tab, kiosk button, or a capture command); a start from the
   site chimes on host-pi's speaker and lights the kiosk lamp; the kiosk can end it. It ends after 30 min unused.
9. Live picture: the page **pulls** `/api/doctor/frame`, asking again when the last arrived (no growing lag).
   Room sound: **long-poll** `/api/doctor/sound?after=n`. Caller sound: **hold to talk** (button or Space), 250 ms
   pieces posted to `/api/doctor/talk`; one talker at a time.
10. Items in the hub's SQLite (`doctor_items`, `doctor_notes`): number in the session (#3), kind, start, length,
    size, machine tag (named, else the voice Target, else "room"; editable), who, how (voice/button/typed/room),
    source (host webcam / FrED camera / host mic), session, who was on the call, and the telemetry at that moment.
    Replay draws the temperature trace for the item's minutes from `/api/history`.
11. Roles (enforced in the hub): **viewer** watches, listens and replays; **operator/admin** also talk, capture,
    note, tag, delete (two-press) and switch Room voice control; **kiosk** captures, notes, starts and ends the
    session, and stops. Every start/end, join, capture, note, edit, delete and switch is audited (`doctor`).
12. Caps: talk piece ≤ 32 KB, ≤ 8 per second; note ≤ 1 MB (30 s); typed note ≤ 1000 characters; ≤ 4 watchers; one
    capture at a time. POSTs need `X-Fred: 1`. The service listens on 127.0.0.1 only.

**Words** (`fleet/doctor/commands.py` `parse_doctor()`, `fleet/doctor/listen.py`):
13. Tried **before** the FrED grammar, from Talk, the typed bar or the room listener: "image/photo/picture this",
    "take a picture"; "video this" (+ "for N seconds", "without sound"); "start/stop video", "start/stop recording";
    "audio this", "start/stop audio"; "note …"; "note on number 3 …"; "photo of yoon-pi" (that FrED's own camera,
    saved as an item); "doctor on/off". "stop video/audio/recording" never reaches the stop words.
14. A note attaches to the clip being recorded (pinned to its second, shown "at 0:12" as a seek button), else to
    the newest item of the session if under 10 min old, else it stands alone. The reply names the item.
15. **Stop (Hung's rule):** "stop all"/"stop everything" act at once; "stop <machine>" when the name is heard; bare
    "stop" followed by a short pause = STOP ALL. Unchanged by doctor mode.
16. Hands-free (phase c): Vosk small with the command words, only while a session is open and **Listen** is on
    (off at deploy until a real-voice test passes; 30-min auto-off). It acts only on "doctor, …" (and the stop rule).
    Vosk decides the fixed capture commands itself; whisper runs only for notes and lines with numbers.
17. Room-mic identity: kiosk ("host-pi mic"). **Room voice control** (operator/admin, from the Doctor tab, off by
    default, ends with the session or after 30 min) runs room-mic FrED lines as that person, through their own Voice
    control and read-back rules, audited "<name> via host-pi mic". While it is off, a heard setting change is refused
    with the reason. Start by room voice: never.

**Screens:**
18. **Doctor tab** (laptop, between FrED and Team): left, the live picture (chips: Live / Stale / Off, "0.6 s
    behind", "host-pi webcam") and below it the controls: Start/End session, Hold to talk, Room sound on/off, Photo,
    Video (timer while recording), Audio, Note, Room voice control, Listen. Right: items by session, newest first
    (number, thumbnail, kind, machine, who, time, length, note count) with a disk meter. Pressing an item replays it
    in the left panel ("Back to live"): player, telemetry and trace with their source, notes (play, text, "at 0:12",
    edit), machine tag, Download, Delete (two-press). STOP ALL stays in the header and the voice bar at the bottom.
19. **Phone:** one column: picture, buttons, list; replay full width.
20. **Kiosk while a session is open:** the four tiles become four rows in the left 480 px; the right 320 px shows
    the camera's own picture (2 fps, to aim), "On call: Hung", the last line heard, the last capture ("#3 Photo ·
    baran-pi"), and Photo, Rec/Stop, End. The header shows a lamp: "Camera on" (amber) / "REC 0:12" (red). Talk and
    STOP ALL do not move. With no session: a Doctor button in the bottom bar.

## 3. Options left
None between the seats. The lead settled four swaps: room sound by long-poll (P5), "video this" 15 s (P9), note
window 10 min (P19), kiosk right pane with the camera picture (P22). One refinement for Hung (P15): should a lone
"stop" also need a short quiet **before** it, so "…and then I stop." in a sentence doesn't fire STOP ALL?

## 4. Phasing and risks
Order of the build (all of it before 9 Dec): (a) service, items, tab, capture by button / Talk / typed, notes;
(b) two-way sound with the gate; (c) hands-free "doctor, …" (built, switched off).
After 9 Dec: WebRTC for sound only through the kiosk Chromium (real echo cancelling), H.264 live picture, "save
the last 30 s".
Risks and the test that would show each: (1) mic sharing with the kiosk → record from both at once on host-pi;
(2) gate leaks → a real call: no echo, the caller saying "doctor image this" fires nothing; (3) Vosk false fires →
10 min of real talk, ≤ 1 false capture, ≥ 8/10 right, else Listen stays off; (4) picture lag → film a stopwatch,
over 1.5 s means smaller frames; (5) sound and picture out of step → clap test, ≤ 0.2 s; (6) heat → 5 min of
everything at once under 80 °C.

## 5. Hung's choices
- **P15, the stop rule with hands-free on (Hung, 5 Dec 2026):** "the stop rule is when I say stop all machines,
  followed by a pause." Built: the always-on listener acts without a wake word on exactly one line, "stop all
  machines" (or "stop all the machines") said on its own and ended by a pause. A lone "stop", "stop all" or
  "stop hung-pi" heard hands-free does nothing. "doctor, stop" still works. The Talk button and the typed bar are
  unchanged (there a bare "stop" is STOP ALL): that grammar belongs to voice mode and was not part of this answer.

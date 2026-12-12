"""Doctor mode: the shared contract between the media service, the hub, the words and the pages.

Design: docs/design-memos/doctor-mode/SYNTHESIS.md. Every builder reads this file; only the lead changes it.

Three parts:
- fred-doctor (fleet/doctor/media.py): runs on host-pi as host-user, 127.0.0.1:MEDIA_PORT. The only process that
  opens the webcam, the mic and the speaker. Stores capture files and serves them.
- the hub (fleet/hub/doctor.py DoctorBridge, doctor_store.py, doctor_routes.py): sessions, roles, items and notes in
  the hub's SQLite, audit, and the /api/doctor/* routes. Talks to fred-doctor through fleet/doctor/client.py
  (MediaClient), or a fake in tests (fleet/tests/fake_doctor.py FakeMedia, same methods).
- the words (fleet/doctor/commands.py parse_doctor): turn one line into a DoctorIntent, tried before the FrED grammar.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

# ------------------------------------------------------------------ the media service
MEDIA_HOST = "127.0.0.1"
MEDIA_PORT = 8093
MEDIA_URL = f"http://{MEDIA_HOST}:{MEDIA_PORT}"      # the hub reads FRED_DOCTOR_URL first

CAMERA_SIZE = (1280, 720)        # MJPEG from /dev/video0, copied as is
CAMERA_FPS = 15
HOT_SIZE = (640, 480)            # new clips use this above HOT_C
HOT_C = 76.0                     # host-pi CPU temperature, /sys/class/thermal/thermal_zone0/temp
LIVE_SIZE = (640, 360)           # the live picture for callers, made only while someone watches
KIOSK_FPS = 2                    # the kiosk's own view, to aim the camera
RING_S = 10.0                    # frames kept for "the frame from when the command began"
VIDEO_BITRATE = "1M"

SOUND_RATE = 16000               # mic, speaker, notes, audio captures: 16 kHz mono signed 16-bit little-endian
PIECE_S = 0.1                    # mic pieces, numbered from 1 (seq); 3200 bytes each
PIECE_BYTES = int(SOUND_RATE * PIECE_S) * 2
SOUND_KEEP_S = 5.0               # pieces kept for callers who long-poll
SOUND_WAIT_S = 1.0               # longest a /sound long-poll waits for a new piece
GATE_TAIL_S = 0.4                # after the speaker stops, mic pieces stay gated this long

SHORT_S = 15.0                   # "video this" / "audio this"
MAX_CLIP_S = 300.0               # "start video" ... "stop video" stops itself here
WARN_BEFORE_S = 15.0             # a warning tone this long before MAX_CLIP_S
CLOSE_AFTER_S = 5.0              # camera and mic close this long after the session ends

CAP_BYTES = 5_000_000_000        # all capture files together; refuse new captures when full
WARN_FRAC = 0.8                  # "Disk 80 %" warning
TRASH_DAYS = 7

TONES = ("chime", "shutter", "start", "stop", "warn", "buzz")   # short sounds the service makes itself

# fred-doctor HTTP API (all JSON unless said; POSTs only from 127.0.0.1, no other auth: it binds to 127.0.0.1)
#   GET  /status                  -> {"ok", "open": bool, "camera": CAMERA_STATES, "mic": bool, "speaker": bool,
#                                     "speaking": bool, "recording": {"id","kind","started","max_s","sound"}|None,
#                                     "done": [CaptureResult...] (newest last, last 20), "bytes_used", "bytes_cap",
#                                     "temp_c": float|None, "listen": bool, "listen_why": str|None, "error": str|None, "fake": bool}
#   POST /open   {}               -> {"ok"}           camera + mic on (session started)
#   POST /close  {}               -> {"ok"}           off after CLOSE_AFTER_S (stops any recording first)
#   GET  /frame?size=live|full    -> image/jpeg        newest frame (live = LIVE_SIZE, full = CAMERA_SIZE); 404 if off
#   GET  /sound?after=N&wait=S    -> audio/L16 body (raw pieces after seq N, gated pieces left out),
#                                    headers X-Seq: last seq included (N if none), X-Rate: 16000
#   POST /speak  raw PCM body     -> {"ok", "playing_s"}   plays on the speaker; gates the mic (GATE_TAIL_S)
#   POST /capture {"id","kind":"photo"|"video"|"audio","seconds":float|None,"sound":bool,"at":epoch|None}
#                                 -> photo: {"ok","file","bytes"}; video/audio: {"ok","started"} (ends by itself
#                                    after seconds or MAX_CLIP_S, or on /capture/stop; the result goes to "done")
#   POST /capture/stop {"id"}     -> CaptureResult
#   POST /store?name=<file>       raw body -> {"ok","bytes"}   keep a note's WAV (counts toward CAP_BYTES)
#   GET  /files/<file>            -> the file; honours Range (206); 404 if missing
#   POST /delete {"file"}         -> {"ok"}           moved to trash/, removed after TRASH_DAYS
#   POST /tone {"name": TONES}    -> {"ok"}
#   POST /listen {"on": bool}     -> {"ok","listen"}  hands-free listener (phase c)
# CaptureResult = {"id","ok","file","bytes","duration_s","has_sound","error"}
# File names: <id>.jpg | <id>.mp4 | <id>.wav, where id is ID_RE; nothing else is accepted.
CAMERA_STATES = ("off", "starting", "on", "error")
ID_RE = r"^[0-9a-f]{12}$"
EXT = {"photo": "jpg", "video": "mp4", "audio": "wav", "note": "wav"}
MIME = {"jpg": "image/jpeg", "mp4": "video/mp4", "wav": "audio/wav"}

# The hands-free listener (fleet/doctor/listen.py, inside fred-doctor) posts what it heard to the hub's kiosk door:
#   POST http://127.0.0.1:8081/api/doctor/heard  {"text", "note_file": <file>|None}  header X-Fred: 1
HUB_KIOSK_URL = "http://127.0.0.1:8081"
WAKE_WORDS = ("doctor", "hey doctor", "ok doctor", "okay doctor")
# Hands-free only (Hung, 5 Dec 2026): the one line that acts without a wake word is "stop all machines" said on its
# own, followed by a pause. A lone "stop" heard by the always-on listener does nothing. ("doctor, stop" still works,
# and the Talk button's grammar is unchanged: there a bare "stop" is STOP ALL.)
ROOM_STOP_LINES = ("stop all machines", "stop all the machines")

# ------------------------------------------------------------------ sessions, items, roles (the hub)
SESSION_IDLE_S = 1800.0          # a session with no capture, call or command for this long ends
ROOM_VOICE_S = 1800.0            # "Room voice control" turns itself off (and at session end)
LISTEN_S = 1800.0                # hands-free "Listen" turns itself off (and at session end)
NOTE_ATTACH_S = 600.0            # a note with no item named goes to the newest item younger than this
TALKER_IDLE_S = 2.0              # the talk lock is free again this long after a caller's last piece
CALLER_IDLE_S = 10.0             # a caller who hasn't polled sound or frames for this long has left

TALK_PIECE_MAX = 32768           # bytes per POST /api/doctor/talk
TALK_PER_S = 8                   # pieces per second per caller
NOTE_MAX_BYTES = 1_000_000       # a note's WAV (30 s at 16 kHz)
NOTE_MAX_S = 30.0
NOTE_TEXT_MAX = 1000
MAX_WATCHERS = 4                 # callers pulling frames or sound at once

KINDS = ("photo", "video", "audio", "note")         # "note" = a note with no item
SOURCES = ("host_webcam", "fred_camera", "host_mic")
HOW = ("voice", "button", "typed", "room")           # Talk, a page button, the typed bar, the room listener
ROOM = "room"                                        # machine tag when no machine applies
SWITCHES = ("room_voice", "listen", "room_sound")    # room_sound: the caller hears the room (per caller, default on)
SWITCH_LABELS = {"room_voice": "Room voice control", "listen": "Listen", "room_sound": "Room sound"}

# What each role may do (the hub checks; pages only hide buttons).
CAN = {
    "viewer":   {"watch", "listen", "replay"},
    "kiosk":    {"watch", "listen", "replay", "session", "capture", "note"},
    "operator": {"watch", "listen", "replay", "session", "capture", "note", "talk", "edit", "delete", "switch"},
    "admin":    {"watch", "listen", "replay", "session", "capture", "note", "talk", "edit", "delete", "switch"},
}
ROOM_USER = {"user": "host-pi mic", "login": None, "role": "kiosk"}

# Hub routes (both doors; the kiosk door is role "kiosk"):
#   GET  /api/doctor/state                -> DoctorState (below)
#   GET  /api/doctor/frame?size=live|kiosk -> image/jpeg (watch)
#   GET  /api/doctor/sound?after=N        -> audio/L16, X-Seq, X-Rate (listen; also marks the caller present)
#   GET  /api/doctor/file?id=<item or note id> -> the file, Range honoured (replay)
#   POST /api/doctor/session {"on": bool}                               (session)
#   POST /api/doctor/talk    raw 16 kHz mono 16-bit PCM, <= TALK_PIECE_MAX   (talk; one talker at a time)
#   POST /api/doctor/capture {"kind","seconds"?,"sound"?,"machine"?}   (capture)  -> {"ok","item"|"error"}
#   POST /api/doctor/stop_capture {}                                    (capture)
#   POST /api/doctor/note    {"item"?: id, "text"}                      (note; typed)
#   POST /api/doctor/note_audio?item=<id>  raw WAV <= NOTE_MAX_BYTES    (note; whisper fills the text later)
#   POST /api/doctor/edit    {"item"?: id, "note"?: id, "text"?, "machine"?}   (edit)
#   POST /api/doctor/delete  {"item"?: id, "note"?: id}                 (delete; the page asks twice)
#   POST /api/doctor/switch  {"name": SWITCHES, "on": bool}             (switch; room_sound: any caller)
#   POST /api/doctor/heard   {"text", "note_file"?}   kiosk door only: the room listener
# DoctorState = {"ok", "me": {"user","role"}, "can": [sorted CAN[role]],
#   "media": {"ok": bool, "camera", "speaking", "temp_c", "error", "fake"},
#   "disk": {"used", "cap", "warn": bool, "full": bool},
#   "session": None | {"id","started","by","callers": [names],"talker": name|None,
#                      "recording": None|{"item","kind","started","max_s","sound"},
#                      "room_voice": None|{"by","until"}, "listen": bool, "last_heard": str, "last_item": Item|None},
#   "items": [Item, newest first: this session's, then the 50 before it]}
# Item = {"id","no","session","kind","ts","duration_s","bytes","machine","who","how","source","has_sound",
#         "file_ok": bool, "telemetry": {...}|None, "callers": [names],
#         "notes": [{"id","ts","who","text","text_state": "typed"|"pending"|"done"|"failed","has_audio","offset_s"}]}


# ------------------------------------------------------------------ the words
ACTIONS = (
    "photo",          # host webcam still (frame from when the line began)
    "video",          # seconds (SHORT_S unless said), sound
    "video_start", "video_stop",
    "audio",          # seconds
    "audio_start", "audio_stop",
    "note",           # text (what follows "note"), item_no (from "note on number 3")
    "fred_photo",     # machine: that FrED's own camera, saved as an item
    "session_on", "session_off",
)


@dataclass
class DoctorIntent:
    action: str
    seconds: float | None = None     # video/audio length when said ("for 20 seconds"), else None
    sound: bool = True               # False for "video without sound" / "silent video"
    machine: str | None = None       # a fleet.voice.contract.MACHINES name for the tag, or None
    item_no: int | None = None       # "note on number 3" -> 3
    text: str = ""                   # the note's words

    def to_dict(self) -> dict:
        return asdict(self)

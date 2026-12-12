# Doctor mode: ledger (after round 1, 4 Dec 2026 ~14:35)

Seats: Fable (round1-fable.md), Neon (round1-neon.md). **Luna: out of quota from round 1 (Codex limit until 16 Dec);
left out, not replaced.**

## Lead's checks
- **C1 WebRTC works on the tailnet (O, lead, BRIEF §6).** Headless Chromium host-pi ↔ jarvis, no STUN/TURN: connected
  < 2.5 s over host-pi's Tailscale address, 640×480@20 fps + audio both ways, 0 loss in 20 s, RTT 4–7 ms. The ACL did
  not block it (the caller speaks first; replies are let through). Both seats wrote "untried / ACL blocks / MTU" in
  round 1 before this was known. Still untested: the Windows laptop on eduroam (jarvis also has MTU 1100). The other
  reasons against WebRTC in v1 stand: one owner of `/dev/video0`, VP8 costs more CPU than hardware H.264, and the
  kiosk Chromium would have to own the camera.
- **C2 PipeWire (O, lead, 14:20).** `pw-record` as `host-user` recorded 3 s from the default source while the kiosk ran.
  The PipeWire socket `/run/user/1000/pipewire-0` is closed to other users, and `fred-voice` (the speech services'
  user) is not in `audio` or `video`. So `fred-doctor` must run **as host-user** (a user service in the desktop
  session) to share mic and speaker with the kiosk, or open ALSA directly and lose sharing. Neon assumed host-user;
  Fable didn't say.
- **C3 Grammar clash (O, both seats).** `grammar.parse()` already maps "image/picture/camera" to a FrED photo, and bare
  "stop" to STOP ALL, so doctor phrases must be parsed **before** it.
- **C4 Branch clash (O, lead).** Another session (`hung/voice-fast-replies`, uncommitted) edits `fleet/hub/voice.py`,
  `hub.py`, `voice.js`, `voice-rec.js`; the storage-tab branch edits `hub.py`, `app.js`, `index.html`. Every line we add
  to those files is a merge conflict later, so the plan should keep doctor code in new files with one-line hooks.
- **C5 Hung's stop rule (Q, 4 Dec, memory):** "stop all" / "stop everything" act at once; "stop <machine>" acts when
  the name is heard; **bare "stop" + a short pause = STOP ALL.**

## Points
| ID | Point | Fable | Neon | State |
|---|---|---|---|---|
| P1 | Verdicts: all 7 ideas good or good with changes | same | same | agreed |
| P2 | v1 transport: a host-pi media service `fred-doctor` on 127.0.0.1:8093 owns camera, mic, speaker; hub relays over HTTPS; WebRTC later | yes | yes | **re-check with C1**: still v1? |
| P3 | Service runs as host-user (user service) for PipeWire sharing | — | yes (A) | lead: settled by C2 unless a seat objects |
| P4 | Live picture delivery | page **pulls** one JPEG per request, next asked when last arrives (~5 fps 640×360); no growing lag | **MJPEG stream** `multipart/x-mixed-replace` 640×480@5–8 fps in `<img>` | **open** |
| P5 | Room → caller sound | long-poll pieces | streaming GET of 200 ms PCM | open (minor) |
| P6 | Caller → room | hold to talk, 250 ms pieces posted, one speaker at a time | same + optional "Open mic" | agreed on hold; Open mic open |
| P7 | Echo / caller's voice as a command | speaker gate: mute room→caller and the listener while the speaker plays + 0.4 s | same, +0.35 s | agreed |
| P8 | Photo source | 720p JPEG copied; frame from **when the command began** (ring buffer) | instant still, 1080p idle / 720p in call | open (minor) |
| P9 | Video | hw H.264 720p15 1 Mbit/s + AAC MP4; "video this" 10 s; start/stop max **5 min** | same codec, faststart; "video this" 15 s; max **120 s**; 480p when >76 °C | open (numbers) |
| P10 | Sound on video | room sound on by default; "without sound" drops it | same ("silent") | agreed |
| P11 | Audio format | AAC .m4a, 10 s / 5 min | WAV 16 kHz, 15 s / 120 s | open (minor) |
| P12 | Storage | 5 GB cap; refuse when full; **nothing deletes itself** | 5 GB / **30 days auto-prune** unpinned | open |
| P13 | Item metadata: number, kind, machine tag, who, how, source, length, size, telemetry at the time, trace from history | yes | yes | agreed |
| P14 | Hands-free trigger | Vosk with "doctor, …" prefix; **phase c**, Listen switch off until a real-voice test passes | Vosk "doctor …" in **v1**, Hands-free switch, 30-min auto-off; Talk fallback | open (phasing) |
| P15 | Bare "stop" while hands-free | Hung's rule: lone "stop" with quiet both sides = STOP ALL; "stop video" isn't | **ignored**; need "doctor stop all" / "emergency stop" | open, see C5 |
| P16 | "stop video/audio/recording" parsed before the stop words | yes | yes | agreed |
| P17 | "This" = host-pi webcam; "image yoon-pi" = FrED's own snapshot, saved as an item | yes | yes | agreed |
| P18 | Room-mic identity: kiosk role (capture, notes, status, stop); settings need a switch an operator/admin turns on from the Doctor tab, ends with session / 30 min, audited "<user> via host-pi mic", read-back rules unchanged; start by room voice refused | "Room voice control", ends with session; a heard change otherwise becomes a card an operator sends | "Host-pi FrED control", 30 min | agreed in substance; name + card open |
| P19 | Voice notes: "doctor, note …" → clip being recorded, else newest item (Fable ≤10 min, Neon ≤30 min), else standalone; "note on #4"; WAV + whisper text; text editable | yes | yes (+ typed notes, + button) | agreed; window open (minor) |
| P20 | Note during a clip pinned to its second, mark on replay bar | yes | — | open (minor) |
| P21 | Laptop tab: left live/replay + controls, right item list by session | yes | yes (cards expand inline) | agreed in shape; replay place open |
| P22 | Kiosk while Doctor is on | tiles 2×2 on left 480 px; right 320 px **self-view at 2 fps** to aim, caller name, last heard, last capture; header lamp | **46 px strip** under header with state + Photo, Rec/Stop, Mute, End; tiles unchanged; no self-view | **open** |
| P23 | Camera/mic open only during a session / closes 5 s idle; remote start chimes and lights the kiosk; anyone at the kiosk can end | yes | yes | agreed |
| P24 | Roles: viewer watch + replay (+listen); operator/admin talk, capture, note, tag; kiosk capture + notes, no delete | yes | yes | agreed |
| P25 | Delete | admin, or the author in the session; trash 7 days | operator/admin, two-press soft delete | open (minor) |
| P26 | Audit, caps (piece size, rate, one speaker, ≤4 watchers, note ≤1 MB), X-Fred, 127.0.0.1 only | yes | yes | agreed |
| P27 | v1 scope by 9 Dec | full ask in 3 ordered steps (a items/tab/capture, b two-way sound, c hands-free) | all in v1 | agreed in substance (both build all; order a→b→c) |
| P28 | Builder split | new files; voice.py only a `say()` hook; grammar via new `fleet/doctor/commands.py` | builder A edits `grammar.py` + `voice.py` | open, see C4 |
| P29 | Kill tests: PipeWire share, gate leak, Vosk false fires, picture lag, A/V sync clap, 5-min heat soak, `tailscale serve` streaming | yes | yes | agreed |

# After round 2 (4 Dec ~14:50)
Both seats agree on every point except four where they **swapped sides** (each took the other's round-1 position).
The lead settles those on the merits (skill rule), and stops the council here: nothing else is open.

| ID | Fable r2 | Neon r2 | State |
|---|---|---|---|
| P2 | relay in v1; WebRTC sound-only via kiosk after 9 Dec | relay in v1; WebRTC v2 | agreed |
| P4 | pull JPEG | pull JPEG | agreed |
| P5 | streamed GET (Neon's r1) | long-poll (Fable's r1) | **swap → lead: long-poll.** Works whatever `tailscale serve` does with long responses (not yet measured), drops stale sound by sequence number. |
| P6 | hold or tap-latch | hold only | **lead: hold (and Space) only in v1.** A latch could leave the room muted by the gate. |
| P8 | 720p, frame from command start | same | agreed |
| P9 | 15 s / 5 min, 480p > 76 °C | 10 s / 5 min, faststart, 480p > 76 °C | **swap on short length → lead: 15 s**, 5-min cap with a tone 15 s before, faststart, 480p above 76 °C. A loose-wire wiggle needs more than 10 s; cost is ~2 MB. |
| P11 | WAV | WAV | agreed (15 s / 5 min, same as video) |
| P12 | refuse at 5 GB, no auto-delete | same + 80 % warning | agreed |
| P14 | built in v1, off until real-voice test; Vosk decides fixed commands, whisper only for notes and number lines | same + 30-min auto-off | agreed |
| P15 | Hung's rule C5 (+ refinement: quiet 0.5 s before a lone "stop" too) | Hung's rule C5 | agreed; refinement goes to Hung |
| P18 | "Room voice control"; refused when off | same | agreed |
| P19 | 30 min (Neon's r1) | 10 min (Fable's r1) | **swap → lead: 10 min**, same session; the reply names the item ("Note on #3"), and a note can be moved to another item on the tab. Mis-attaching across tasks is worse than a standalone note. |
| P20 | store second, "at 0:12" seeks | `offset_s` marks | agreed |
| P22 | strip + thumbnail 4 s + View button (Neon's r1) | 320 px right pane with self-view, 4 rows left (Fable's r1) | **swap → lead: right pane with self-view** (Neon r2). "Image this" is only useful if the person can see what the camera sees without pressing anything; the kiosk screenshot (`e2e-kiosk.png`) shows four tiles fit as rows in 480 px. Talk and STOP ALL stay where they are. |
| P25 | operator/admin, two-press, 7-day trash | same | agreed |
| P28 | new files + one-line hooks; 5 builders | same | agreed |

Lead's check C6 (O, 14:27): jarvis has no system ffmpeg; `imageio-ffmpeg` (ffmpeg 9.0.2 with libx264, AAC, MJPEG) was
installed into `/mnt/models/fred-llm/venvs/fleet-voice`. Tests needing ffmpeg find it through `FRED_FFMPEG` and skip
without it. host-pi's hub user `fred-hub` is not in any group shared with `host-user` (O), so the capture folder
needs a shared group, or the media service serves its own files to the hub.

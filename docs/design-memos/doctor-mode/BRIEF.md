# Doctor mode: council brief (4 Dec 2026)

Lead: Claude Opus (this session). Designers: Claude Fable, Gemini Neon, GPT-6 Luna. Folder:
`docs/design-memos/doctor-mode/` in worktree `(doctor-mode worktree)`
(branch `hung/doctor-mode`, made from `hung/voice-mode`, the code host-pi runs today). The plan will be **built
right after the council**, so write a build plan, not an essay.

## 1. The person's ideas (Hung, 4 Dec 2026, condensed and numbered)
> "Another thing that I want to build for the system is called doctor mode, where the microphone on the host pi, its
> speaker, and the camera attached to it, can be used to help a person there diagnose a problem, and also communicate
> it with someone who is not there and calling in remotely while using the doctor tab with camera and audio and
> talking to the other operator on the ground. … have voice commands running on the pi, to image this image that,
> video this video that, start vid stop vid, and then that can also be layered with the sound if necessary, and also
> audio this audio that, and those segments end up on the website as replayables and the ability to add voice notes
> to those things from voice command as well, while at the same time commanding fred from voice as well. … design and
> implement this and the ui." (spelling tidied)

1. **Doctor mode** uses host-pi's microphone, speaker and camera to help the person at the machines diagnose a problem.
2. **A remote caller** uses a new **Doctor tab** with live camera and audio and **talks with the operator** on the ground
   (two-way).
3. **Voice commands on the Pi:** "image this", "video this", "start video" / "stop video", with sound layered in when
   wanted, and "audio this" (sound only).
4. **Those segments appear on the website as replayable items.**
5. **Voice notes** can be added to those items by voice command.
6. **FrED commands by voice keep working at the same time** (voice mode, already built).
7. Design the UI too, and then build it.

User lens (evidence, real case, prediction, assumptions): `LENS.md` in this folder. **Read it first.**

## 2. What exists today (ground truth; the lead measured every number here on 4 Dec)
**Screens (practice hub, this morning):** `~/.cache/fred-copilot-build/voice-mode/e2e-drawer.png` (laptop, voice
drawer open), `e2e-confirm.png` (a change card), `e2e-kiosk.png` (800×480 touchscreen), `e2e-phone.png`; live:
`live-site.png`, `live-kiosk.png`. Look at them.

**Code to read (all in the worktree):**
- `fleet/hub/hub.py`: stdlib `ThreadingHTTPServer`; port 8080 = site (published on the tailnet by `tailscale serve
  --https=443`, Tailscale adds the user's login header), 8081 = kiosk (host-pi's own touchscreen, role "kiosk").
  Routes in `do_GET`/`do_POST` (`/api/voice/audio` takes a raw WAV body with its own cap). `identify()` gives roles
  admin/operator/viewer/kiosk; POSTs need header `X-Fred: 1`. `Hub.act()` audits every action.
- `fleet/hub/voice.py` (`VoiceBridge`: `say`, `audio`, `_dispatch`, `_status`, switches per login, 30-min expiry),
  `fleet/voice/grammar.py` (`parse()`, rules, no model), `fleet/voice/contract.py` (actions and limits),
  `fleet/voice/speech.py` (clients for whisper-server :8091 and Piper :8092).
- Pages: `fleet/hub/static/index.html`, `app.js` (tabs), `voice.js` + `voice-rec.js` (16 kHz WAV via AudioWorklet,
  `getUserMedia`), `kiosk.html`/`kiosk.js` (touchscreen, Talk next to STOP ALL), `fred-tab.js` (per-machine panel,
  camera frame via `/api/core/frame`), `base.css`, `voice.css`.
- `fleet/agent/fred_agent.py` `do_snapshot`: a FrED's own camera photo over MQTT (only yoon-pi and baran-pi have one).
- `fleet/tests/practice_hub.py`: practice hub with fake agents and fake speech (`POST /practice/heard {"text"}`).
- Design rules: `DESIGN.md`, `PRODUCT.md`. Voice-mode design and its agreed rules:
  `docs/design-memos/voice-mode/SYNTHESIS.md` (read section 2: Talk, switches, read-back, stop rules).
- Faster spoken replies (another session, not deployed): `.claude/worktrees/voice-fast/docs/design-memos/voice-mode/FAST-REPLIES.md`.
- Streaming speech-to-text research: `/mnt/models/fred-llm/voice-research/stt-streaming/FINDINGS.md`.

**host-pi hardware (O, 4 Dec 14:03):** Pi 4, 4 cores, 3.8 GB RAM (2.5 GB available with kiosk, hub, whisper, Piper
loaded), 45 GB free disk. Webcam "GENERAL WEBCAM" `/dev/video0`: MJPEG 640×480 … 2560×1440 at 30 fps, YUYV up to
720p; it has its own mic (ALSA card 5). Separate USB mic (card 4, PipeWire default source). **USB speaker now
plugged in** ("UACDemoV1.0", card 3, PipeWire default sink, volume 0.40). ffmpeg 7 with `h264_v4l2m2m` (Pi hardware
H.264), libx264, libvpx, Opus. No GStreamer, no aiortc. Kiosk is Chromium 156 at `http://127.0.0.1:8081/kiosk`;
its managed policy allows only microphone capture for that URL (`AudioCaptureAllowedUrls`); camera would need
`VideoCaptureAllowedUrls` added.

**Encode costs on host-pi (O, lead, 10 s runs, CPU seconds per second of video = share of one core):**
| Capture → output | One-core share | Output size |
|---|---|---|
| 720p30 MJPEG copied as is | 0.17 | 66–94 Mbit/s (too big to keep or send) |
| 640×480 MJPEG copied as is | ~0.1 | ~24 Mbit/s |
| 720p30 → hardware H.264 2 Mbit/s | 0.61 | 1.6 Mbit/s |
| 720p15 → hardware H.264 1 Mbit/s | 0.59 | 1 Mbit/s |
| 640×480@15 → hardware H.264 | 0.39 | 0.7 Mbit/s |
| 720p30 → libx264 ultrafast | 0.91 | 2 Mbit/s |
| 640×480@15 → VP8 realtime (≈ what a browser call encodes) | 0.78 | 1 Mbit/s |
| 720p15 → VP8 realtime | 1.35 | 1 Mbit/s |
| 1080p still JPEG (one frame, camera opening included) | 1.0 s wall | 46 KB |
| 16 kHz mono WAV from the USB mic | ~0 | 32 KB/s |
Most of the H.264 cost is decoding the camera's MJPEG in software. whisper base.en uses ~3 of 4 cores for ~3.7 s
per spoken command (voice mode). Vosk small + command word list: 6.5 % of one core, 75/84 synthetic commands right
(host-pi, 4 Dec 13:46), not deployed.

**Network facts (O, lead, 4 Dec 14:10):**
- The tailnet ACL lets members and shared devices open connections **to** host-pi, but host-pi **cannot open**
  connections to members (host-pi → jarvis TCP blocked; the policy tests say the same for the laptop).
- host-pi's `tailscale0` MTU is 1100 (fix for eduroam dropping packets of ≥1250 bytes between Wi-Fi devices,
  `docs/TODO.md`). Hung's laptop reached host-pi through Tailscale relay "nyc" today, not directly.
- A browser-to-browser call (WebRTC) has not been tried on this tailnet. Browsers send video packets of ~1200 bytes.
- host-pi is **not yet shared** with the three teammates in Tailscale (TODO.md), so today only Hung can call in.
- The site is served through `tailscale serve` (HTTPS, TCP). It proxies ordinary HTTP; long responses (streams)
  already work for the voice reply stream on the faster-replies branch.

## 3. House rules (from AGENTS.md; the ones most at risk are starred)
- ★ **Nothing that powers the heater or motors starts without someone confirmed at the machine** (GPIO23 press).
  Stop is always one press, always visible; bare "stop" by voice = STOP ALL (voice mode).
- ★ **Nothing reaches the public internet.** Tailnet only (`tailscale serve`, never Funnel). No cloud speech, video
  or TURN service. Nothing loaded from the internet (no CDN libraries).
- ★ **Every role check is in the hub, not the page.** Kiosk and viewer roles can't change FrED settings today.
- No secrets in the repo. Don't change a Pi beyond what Hung agreed (he has agreed to Pi work in general; deploying
  waits for his OK).
- Screens follow DESIGN.md: dark instrument panel, colour only for state, no inline styles, two-press confirm instead
  of pop-ups, 44 px touch targets, Stop always visible, warnings one short word, show only what you know and where it
  comes from, every page self-contained.
- Lessons that apply here: don't trim the person's ask for privacy they didn't ask for (show the cost, let them
  choose); while a tool is unfinished, plan the **full** ask split into phases, not a smaller cut.
- Builders: split by files, run at the same time, no code file over 950 lines, the full test suite under 60 s, test
  with fakes (no real camera or mic needed: ffmpeg `testsrc`/`sine` or recorded files), never the live hub.
- Due date: 9 Dec 2026 (demo day 9 Dec, 7–9 PM, room 7-404, visitors watching the touchscreen).

## 4. Settle, with reasons
1. **Verdicts:** for each of ideas 1–7: good, bad, or good with changes (one line each, why).
2. **The live call (idea 2).** How do video and two-way audio travel? Options to weigh, at least:
   (a) WebRTC between the caller's browser and the kiosk Chromium on host-pi (built-in echo cancelling; but the ACL,
   MTU 1100 and relay facts above), (b) relayed through the hub over the existing HTTPS (camera as MJPEG or H.264
   segments, audio in short chunks both ways), (c) a separate media process on host-pi. Who owns the camera and the
   mic (only one process can open `/dev/video0`), and how capture and the call share them? Echo: host-pi's speaker
   plays the caller's voice next to its mic. Target delays and what you'd accept.
3. **Capture (ideas 3–4).** Who records (browser `MediaRecorder` vs ffmpeg on host-pi), formats every browser can
   replay, resolutions, maximum clip length, what "layered with the sound" means, storage place, size limits and
   retention, what metadata each item carries (machine, who, time, the telemetry at that moment).
4. **Listening on the Pi (ideas 3, 5, 6).** Talk button, a wake word, or always-on listening limited to a command
   list while Doctor mode is on? How are commands told apart from the conversation with the caller? What does "this"
   point at (host-pi's webcam by default? a FrED's camera when named?) What happens to bare "stop" (= STOP ALL today)
   when people are talking? Whose identity and role do commands heard by host-pi's mic run under, given the kiosk
   role can't change settings? What stops the **caller's voice, played through the speaker,** from being heard by the
   mic as a command?
5. **Voice notes (idea 5).** How a note attaches to an item ("note …", to the newest item? by number?), kept as audio,
   text (whisper), or both; editing and deleting.
6. **Screens (idea 7).** The Doctor tab on a laptop (live view, call controls, the item list, replay with notes), the
   phone layout, and the 800×480 kiosk while Doctor mode is on (what the person on the ground sees: recording light,
   who is on the call, last capture). Name every control and every state. Where do STOP ALL and the voice bar go?
7. **Safety, privacy and security.** Recording indicator for people in the room (demo day visitors), who may watch,
   call, delete; what is audited; size and rate caps on new upload routes; what can a viewer do.
8. **Phasing, cost and risks.** What goes in v1 (buildable and testable by 9 Dec), what later; host-pi CPU budget with
   whisper, Piper, kiosk and capture all running; the top risks and the first test that would kill each.
9. **Builder split.** Files each builder owns (no two builders on one file), shared pieces the lead sets up first,
   how each part is tested with fakes, what "done" means.

## 5. Rounds
- **Round 1 (independent, ≤1500 words):** write `round1-<name>.md` in this folder (`fable`, `neon`, `luna`) without
  reading the others. Answer section 4 in order. Tag claims O (you read it: name the file), A (assumed).
- **After each round** the lead writes `LEDGER.md` (points P1…, each designer's position, agreed/open/dropped) and
  "Lead's check" lines.
- **Rounds 2–3 (≤1000, then ≤800 words):** read the others' latest memos and the ledger; write `roundN-<name>.md`:
  (a) ledger IDs you now agree with; (b) concerns with the others' plans, each with a fix; (c) your revised plan,
  shorter; (d) open points as "Option A … / Option B …, I recommend …", in your own words.
- Rules for all: read-only except your own memo; no servers except your own practice hub on a spare port (18600+);
  never the live hub, never ssh to a Pi, never touch hardware; plain words; name files and functions.

## 6. Lead's check during round 1 (4 Dec, 14:25), added after round 1 started
**A browser-to-browser call (WebRTC) works on this tailnet** (O, lead): headless Chromium 156 on host-pi (fake camera
and mic, not the real ones) ↔ headless Chromium on jarvis, no STUN/TURN server, offer/answer passed by a script.
Connected in under 2.5 s; chosen path host-pi `<host-pi tailnet IP>` (Tailscale) ↔ jarvis (peer-reflexive, i.e. jarvis
spoke first so host-pi's ACL let the reply through). 640×480 video at 20 fps and audio both ways, 0 packets lost in
20 s, round trip 4–7 ms. jarvis is on eduroam Wi-Fi like host-pi, **but jarvis's own `tailscale0` MTU is also 1100**,
so Hung's Windows laptop (default MTU, and relayed through "nyc" today) is still untested. Script:
`/tmp/claude-1000/-home-hqh--t3-projects-fred-copilot/558d77df-69de-457e-b979-4a5005cdf6e2/scratchpad/webrtc/spike.py`.

# Doctor mode: user lens (stages 0–2, written by the lead before the council)

Tags: **O** observed (source named), **Q** quoted from Hung (dated), **A** assumed.

## Top block
1. **Real case.** 3 Dec 2026, ~20:10: the lead (remote, on jarvis) could not start the kiosk because "someone had a
   Piper terminal open on the screen"; nobody remote could see the screen or talk to the person there. Same week:
   baran-pi's thermistor read 1.13 V (≈11 °C) on 1–2 Dec and 1.471 V on 3 Dec; "if nobody touched it, the connection
   may be loose" is still an open to-do because nobody remote can look at the wires. (O: memory `fred-pi-access`,
   `docs/TODO.md` "baran-pi: check the thermistor wires".)
2. **Why it isn't happening already:** the only remote eyes are VNC (a Pi's desktop, not the room) and snapshots from
   FrED cameras (only yoon-pi and baran-pi have one, O memory). Talking happens in a WhatsApp group (O, export 3 Dec):
   photos and voice notes there never reach the project record, and nothing links them to a machine or a run.
3. **How often:** every hardware step in `docs/TODO.md` "Run the FrEDs (someone at the machine)" and the first
   Stop/Start test needs a person at the machine while others are elsewhere (O). The team works "in the lab or at
   home" (Q, Hung, 3 Dec, PRODUCT.md). No log counts remote-help sessions today (silence is not evidence).
4. **The case through the design:** Isaac at the bench says "doctor, image this" over baran-pi's thermistor plug →
   a photo appears in the Doctor tab's list within a few seconds → Hung, calling in from home on the Doctor tab, sees
   the live picture and says "wiggle the white wire" through host-pi's speaker → Isaac says "start video" … "stop
   video" → "note: thermistor wire loose at the header, reseated" → the clip and the spoken note sit together on the
   site, tagged baran-pi, with the temperature trace from that minute.
5. **Prediction (gate 3):** in the week after deploy, at least one real diagnosis session (a call or ≥3 captures in
   10 min) per two lab days, and at least 5 captures cited in the final report or learning log by 9 Dec. Log: a new
   `doctor_items` table (who, when, kind, machine) and the hub audit (`via: doctor`). Neither log exists today.

## Objective card
- **Job:** let the person at the machines show and tell, hands busy, and let a teammate elsewhere see, hear and talk
  back; keep what was seen as replayable evidence.
- **Surface it joins:** the fleet site (tabs Fleet, Control, FrED, Team, voice bar at the bottom) and the 800×480
  kiosk. Screenshots from this morning's build (practice hub): `~/.cache/fred-copilot-build/voice-mode/e2e-drawer.png`,
  `e2e-confirm.png`, `e2e-kiosk.png`, `e2e-phone.png`; live: `live-site.png`, `live-kiosk.png`.
- **Non-goals:** nothing on the public internet; no cloud speech or video service; no new way to start heating;
  not a replacement for the 12 V switch or STOP ALL; no face recognition or automatic analysis of video in v1.

## Evidence inventory
| Source | Shows | Never records |
|---|---|---|
| host-pi hardware check, 4 Dec 14:03 (O) | Webcam "GENERAL WEBCAM" /dev/video0 (MJPEG up to 2560×1440@30, 1080p, 720p, 640×480), its own mic (ALSA card 5); USB PnP mic card 4 (PipeWire default source); USB speaker "UACDemoV1.0" card 3 (PipeWire default sink, vol 0.40); ffmpeg with `h264_v4l2m2m` (hardware H.264), libx264, libvpx, opus; no GStreamer, no aiortc; Chromium 156 kiosk | Speaker loudness and echo in the room |
| Lead's encode runs on host-pi, 4 Dec 14:05 (O) | see BRIEF §2 table | — |
| Tailnet (O, lead 4 Dec 14:10) | host-pi → jarvis TCP is blocked by the ACL (tag:fred may not open connections to members); host-pi `tailscale0` MTU 1100 (eduroam large-packet fix); Hung's laptop reached host-pi through relay "nyc" today | Whether WebRTC media gets through (not tried) |
| Voice mode (O, `docs/design-memos/voice-mode/`) | push-to-talk, whisper base.en ≈3.7 s per command, Piper ≈0.9 s, grammar `fleet/voice/grammar.py`, kiosk role can't change settings | — |
| Vosk streaming test on host-pi, 4 Dec 13:46 (O, `/mnt/models/fred-llm/voice-research/stt-streaming/FINDINGS.md`) | 75/84 commands, 6.5 % of one core, not deployed | Real voices, room noise |

## Today's workflow: "Hung at home helps Isaac with a loose wire"
| # | Step | Effort | Tag |
|---|---|---|---|
| 1 | Isaac posts a phone photo in WhatsApp | put tools down, unlock phone | O (export) |
| 2 | Hung asks for another angle by text; Isaac reads it later | minutes of lag | A |
| 3 | Video call on phones if needed; one hand holds the phone | hands not free | A |
| 4 | Fix, then type what was done (or forget to) | — | A |
| 5 | Nothing links photos to baran-pi, the time, or the temperature trace | — | O |

## Assumption log
- A1. "Image this / video this" means host-pi's own webcam (Hung: "the camera attached to it"); a FrED's own camera
  ("image yoon-pi") is a nice extra, through the existing snapshot path.
- A2. The person on the ground has busy hands, so a hands-free trigger matters more than in voice mode (which uses
  Talk). This is the biggest design question.
- A3. Recordings of the room are fine to keep inside the tailnet (lesson 2 Dec: don't trim the ask for privacy the
  person didn't ask for); visitors on demo day need a visible "recording" light.
- A4. Remote callers are teammates. host-pi is not yet shared with them in Tailscale (O, TODO.md), so today only Hung
  can call in from outside the lab.

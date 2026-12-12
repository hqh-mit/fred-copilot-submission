# Voice mode: speech to text while the person speaks (4 Dec 2026)

State: **built and tested on jarvis; not deployed.** host-pi still runs `hung/voice-mode`. Branch
`hung/voice-fast-replies` (worktree `.claude/worktrees/voice-fast`), uncommitted. The browser side has not been tried
with a real microphone yet.

## What changes for the person

After the Talk press the page sends the sound to the hub in pieces of about 0.1 s instead of one clip at the end. A
small recogniser (Vosk, an offline open-source speech recogniser) turns the pieces into words as they arrive and only
knows the command words. The running guess shows live in the voice bar. The hub acts as soon as the rules below
allow; the microphone then stops. Anything that isn't a clear command goes to whisper when the person stops, exactly
as today.

## When the hub acts (Hung, 4 Dec)

| Heard | Acts |
|---|---|
| "stop all", "stop everything" | the moment it is in the running guess |
| "stop <machine>" | the moment the machine's name is heard |
| "stop" alone | after 0.35 s of quiet: STOP ALL |
| any other complete command | after 0.35 s of quiet |
| unfinished, unknown word, or a known mishearing | never during speech; whisper decides at the end |

- The quiet time is one constant: `QUIET_S` in `fleet/voice/stream_rules.py`.
- Streaming only changes where the text comes from. Every acted guess is one `VoiceBridge.say()` call, the same
  entry a whisper result uses, so the Voice control switch, "yes"/Send for big changes, roles and "Start only arms"
  are unchanged.
- Stop never waits on Vosk: each call to it has a 1 s timeout; if it fails, that recording goes to whisper and new
  recordings skip Vosk for 10 s.

## FrED words

- The recogniser listens for 135 command words (`WORDS` in `stream_rules.py`). The list is short on purpose: with all
  310 grammar words, 11 of the 84 test clips acted wrongly (for example "a lot" heard as "alarm").
- Sounds-like table (`SOUNDS_LIKE`, same file): what Vosk hears -> the word the grammar knows. Today: "extrude" and
  "extrude are" -> "extruder" (Vosk small has no "extruder"). Add rows after real recordings.
- Known mishearings that must not act (`SUSPECT`): "on" heard as "one" before a machine name, "a lot" without "a",
  "to two" heard as "to to".
- At start the service logs the command words the model doesn't know.

## Files

| File | What |
|---|---|
| `fleet/voice/stream_rules.py` | when to act, the word list, the sounds-like table |
| `fleet/voice/stt_stream_server.py` | the Vosk service, 127.0.0.1:8094 only |
| `fleet/hub/voice_stream.py` | the hub's recordings in progress, quiet detection, whisper fallback |
| `fleet/hub/hub.py` | route `POST /api/voice/stream` |
| `fleet/hub/static/voice-stream.js`, `voice.js` | the page sends pieces and shows the guess |
| `deploy/fred-stt-stream.service` | the service for host-pi |
| `fleet/tests/test_voice_stt_stream.py` | 34 tests, fakes only |

Why short HTTP requests and not a WebSocket: the hub's server has none, and plain requests pass through
`tailscale serve` and the kiosk's direct address alike.

## Measured

Replay of the 84 synthetic Piper clips through the real pipeline (real Vosk, real rules, fake hub actions), on jarvis.
Script: `/mnt/models/fred-llm/voice-research/stt-streaming/scripts/replay_stream.py`; result
`results/replay-lead2.json`. **Jarvis timing does not predict the Pi. Synthetic voices are not real people.**

| | |
|---|---|
| Acted during the stream, correctly | 76 of 84 |
| Acted wrongly | 0 |
| Left to whisper | 8 |
| When it acted, measured from the end of the speech | median 0.37 s (earliest 0.20 s before the end, latest 0.45 s after) |

- "stop everything" and "stop hung-pi" acted before the speech ended; a bare "stop" 0.30–0.44 s after.
- Both "stop all" clips in the ryan voice went to whisper: that Piper voice swallows the first sound.
- On host-pi (measured earlier, Vosk alone, no hub): 6.5–7.3 % of one core, slowest 0.1 s piece 53 ms
  (`stt-streaming/FINDINGS.md`).

One fix after the builder's code: a recording that starts in the middle of speech has no quiet level yet, and its
speech counted as quiet. "Low" is now also capped at 0.3 of the recording's loud level (`LOUD_SHARE`). The replay
result is the same before and after.

Tests: 329 fleet tests pass (16 camera tests skipped), the simulator suite passes.

## Not done, not checked

- **No real microphone, no real voices.** The page's sender (`voice-stream.js`) has only had a syntax check and the
  builder's check that its resampler gives the same samples in pieces as whole.
- **Not tried through `tailscale serve`** (laptops and phones) or on the kiosk.
- `deploy/deploy_fleet.sh voice` does not install the new service yet (steps below).
- Latency on host-pi end to end is not measured.

## Deploy on host-pi (steps 1 and 3 run 7 Dec 2026)

Installed and running on host-pi since 7 Dec 2026 (port 8094; Doctor mode already has 8093). It now serves the
touchscreen's Talk button (`fleet/hub/quick_words.py`): commands go to it first, whisper only takes free speech or
covers for it when it is down. Measured there with synthetic Piper clips, recogniser alone: 0.13–0.33 s a command.
Real voices are not measured yet. The steps, kept for a rebuild:

1. Copy to host-pi and install as root, read-only for others:
   - `/opt/fred-voice/vosk-site/` from `/mnt/models/fred-llm/voice-research/stt-streaming/pi-wheels/site/`
     (Vosk 0.3.45 for aarch64 and what it imports; already tried on host-pi from a scratch folder);
   - `/opt/fred-voice/vosk-model-small-en-us-0.15/` from `stt-streaming/models/`.
2. Deploy the hub code from this branch (`deploy/deploy_fleet.sh`), which also brings `fred-tts.service` with
   `--store` and `CacheDirectory=fred-voice/tts`.
3. Install `deploy/fred-stt-stream.service` to `/etc/systemd/system/`, `systemctl daemon-reload`,
   `systemctl enable --now fred-stt-stream`, restart `fred-tts` and `fred-hub`.
4. Check: `curl -s 127.0.0.1:8094/health` lists `"missing": ["extruder"]`; the fred-tts log says the phrases were
   made, and "from disk" at the next restart.
5. Live, with Hung: Talk on the kiosk and on a laptop; "stop all", "stop isaac-pi", a fan change, something that isn't
   a command (should go to whisper). Then the low voice.

To turn streaming off: `systemctl disable --now fred-stt-stream`. The hub then uses whisper only.

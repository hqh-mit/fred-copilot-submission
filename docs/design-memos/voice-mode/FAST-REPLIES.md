# Voice mode: faster spoken replies (4 Dec 2026)

State: **built and tested on jarvis** (unit tests, real Piper, headless browser on a practice hub). **Not deployed**:
host-pi still runs `hung/voice-mode`. Branch `hung/voice-fast-replies`, not committed.

## What changed
- **Phrase by phrase.** A reply is cut where a reader pauses anyway: after `. ? ! ; : ,` followed by a space. Never
  inside a number (`0.41`, `1,000`), never inside brackets, never around a number with no punctuation (`55 percent`:
  the research found joins around numbers sound choppy). Pieces under 3 words join a neighbour.
  (`fleet/voice/phrases.py`, `split()`)
- **Stream.** New `POST /speak-stream` on fred-tts sends each phrase as soon as Piper has made it. Format: per phrase
  a 4-byte length and a small WAV file, then a 0 length at the end. A 0.05 s pause is added after each phrase except
  the last (Piper leaves 0.15 to 0.3 s of its own). The old `POST /speak` (whole WAV) still works and still makes the
  whole text in one go. (`fleet/voice/tts_server.py`)
- **Hub.** `POST /api/voice/speak {"id", "stream": true}` passes each piece on to the page as it comes, with no
  Content-Length. Without `"stream"` the route answers as before. (`fleet/hub/hub.py` `speech_stream()`,
  `fleet/hub/voice.py` `speak_stream()`, `fleet/voice/speech.py` `speak_stream()`)
- **Page.** `voice.js` asks for the stream and plays each piece with Web Audio right after the one before
  (`voice-rec.js` `pieceReader()`, `streamPlayer()`). A new reply, Talk, Quiet, Speak off, or **STOP ALL** stops
  the download and everything scheduled at once. The local browser voice is used only when not even the first phrase
  came (never a network voice), as before.
- **Phrase cache.** Each phrase made is kept (the newest 128), and about 100 phrases from the common replies are
  made at start-up and kept for good: STOP ALL and stop results, "Which FrED?", per-machine replies for hung-pi,
  isaac-pi, baran-pi and yoon-pi, help, refusals. The list comes from the hub's own wording (`voice_words.py`) or is
  copied from `fleet/hub/voice.py`, and a test fails if that wording changes. Making them runs in a background thread
  after the port opens and steps aside for every live request. `--no-prerender` turns it off.
- **Another voice.** `--voice` still picks the model file. The cache belongs to the running server, so a different
  voice (a "low" voice, to try with Hung) starts with its own cache. The stream carries each piece's sample rate, so
  the page plays 16 kHz and 22.05 kHz voices alike.
- **Safety.** STOP and STOP ALL never touch speech. STOP ALL on the page sends the stop first, then silences speech.
  When the page hangs up (new reply, Talk), the hub releases the speech lock at its next piece and fred-tts stops
  making phrases, so whisper waits about one phrase instead of the whole reply. fred-tts stays on 127.0.0.1.

## Measured (jarvis, does not predict the Pi)
Real Piper 1.8.0, en_US-lessac-medium, through the new server. Jarvis was busy with other work (56 %), server pinned
to 4 cores, a fresh server per run (nothing cached), median of 5. Script and data:
`/mnt/models/fred-llm/voice-research/tts-latency/scripts/fast_replies_bench.py`, `fast_replies.json`.

| Reply | Sound | Phrases | Whole WAV: first sound | Stream: first sound | Stream: all made |
|---|---|---|---|---|---|
| "Fan on hung-pi set to 55 percent." | 2.5 s | 1 | 0.53 s | 0.58 s | 0.58 s |
| "baran-pi reads 20 degrees at the thermistor (fleet agent, idle)." | 3.7 s | 1 | 1.02 s | 1.19 s | 1.19 s |
| Stop with one machine not confirmed | 6.0 s | 3 | 1.67 s | 0.28 s | 1.29 s |
| Fleet status, 4 machines | 11.3 s | 5 | 2.12 s | 0.57 s | 2.80 s |
| Any pre-rendered reply (first request) | | | | 0.001-0.002 s | |

- One-phrase replies gain nothing from streaming (the 0.05-0.17 s differences are within this busy machine's noise);
  only the cache helps them. Making a long reply phrase by phrase takes longer in total, but still far less than the
  time it takes to play, so the page never runs out of sound.
- Pre-render on jarvis: 102 phrases, 8.6 MB, 41-46 s.
- Browser (headless Chromium, practice hub with real Piper on jarvis): the page asked for the stream, the first
  piece was scheduled 370 ms after the request, pieces were scheduled back to back (0.000 s gap), STOP ALL stopped
  the 3 scheduled pieces and fred-tts logged "client left" after 5 of 6 phrases. No console errors.
  (`scripts/browser_stream_check.py`, 7/7)

## Estimated for host-pi (not measured)
From the measured host-pi cost of about 0.05 s + 0.30 s per second of speech: first sound for the fleet-status
reply about 0.6 s instead of about 3.5 s; a pre-rendered reply only the network time. Pre-render about 64 s of Pi
time after each fred-tts start (195 s of speech), about 9 MB of memory (service limit 500 MB).

## Try it on the practice hub (jarvis)
```bash
L=/mnt/models/fred-llm/voice-research/tts-latency
PYTHONPATH=$PWD $L/venv/bin/python -m fleet.voice.tts_server \
    --voice /mnt/models/fred-llm/piper-gpu-math/en_US-lessac-medium.onnx --port 18592      # real Piper, spare port
python3 -m fleet.tests.practice_hub --port 18581 --tts-url http://127.0.0.1:18592
```
Open http://127.0.0.1:18581, keep Speak on, set what the fake speech-to-text hears
(`curl -X POST -H 'Content-Type: application/json' -d '{"text":"how are all the freds"}' http://127.0.0.1:18581/practice/heard`),
then press Talk. Without `--tts-url` the practice hub speaks silence, one piece per phrase.

## Needs a live check on host-pi (with Hung present)
1. Deploy the branch, restart fred-tts and the hub. Read fred-tts's log line "pre-rendered N phrases ... in X s"
   (the real Pi time) and its memory use.
2. Through `tailscale serve` from a laptop: the first phrase must play before the rest is made (the proxy must not
   hold the stream back). Ask "how are all the freds" and time the first sound.
3. Listen: do the joints sound natural? `GAP_S` in `tts_server.py` sets the extra pause.
4. While pre-render runs (about the first minute after fred-tts starts), whisper shares the CPU with it: check one
   spoken command in that minute.
5. The "low" voice: change `--voice` in `deploy/fred-tts.service`, restart, listen.
6. Stop, Talk and STOP ALL on the page while a long reply plays: speech stops at once.

## Left out
- No reply is made ahead of time while fred-core confirms a change (research idea 1b): only fixed replies are cached.
- `fleet/voice/contract.py` (lead-owned) still lists only `POST /speak`; the stream route is documented in
  `tts_server.py`, `speech.py` and `hub.py`.
- The touchscreen (kiosk) still has no speaker, so it doesn't speak.

## Ready-made phrases kept on disk (added 4 Dec, Hung: "do the sensible thing")

Without this, fred-tts makes the ~100 common phrases again at every start, sharing the CPU with speech recognition for
that time. `fleet/voice/phrase_store.py` keeps their audio as small WAV files; later starts load them.

- Turn it on with `--store <folder>`. On host-pi: add `--store /var/cache/fred-voice/tts` to fred-tts's `ExecStart`
  and `CacheDirectory=fred-voice` to its unit, so systemd makes the folder owned by the fred-voice user.
- The folder is per voice file (name, size, modification time): a different or replaced voice makes them again and
  the old voice's audio is removed. File names are hashes, never reply text. A damaged file is made again.
- If the folder can't be written, the store turns itself off with one log line and the service works as before.
- Measured on jarvis with the real medium voice (jarvis, does not predict the Pi): first start 102 phrases made in
  23.2 s; second start 102 loaded from disk in 0.01 s; 8.6 MB on disk.
- Tests: `fleet/tests/test_voice_phrase_store.py` (7).

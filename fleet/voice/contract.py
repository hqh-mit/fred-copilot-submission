"""Voice mode: the shared contract (design: docs/design-memos/voice-mode/SYNTHESIS.md). Lead-owned: builders code
against this file and don't change it. Pure Python, no hardware, no network.

One box on the site takes typed and spoken lines. Both become text, and the same parser turns the text into an Intent
(fleet/voice/grammar.py). No language model is in the command path. The hub's VoiceBridge (fleet/hub/voice.py) runs the
intent through the hub's existing, role-checked paths (Hub.act, Hub.stop_all, CoreBridge.set_setpoints and .request),
keeps the conversation, and holds the safety switches per login. Speech runs on host-pi: whisper-server for speech to
text, a Piper wrapper (fleet/voice/tts_server.py) for text to speech, both on 127.0.0.1 (fleet/voice/speech.py talks
to them).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from fleet.core import api as core_api

# ---------------------------------------------------------------- machines
MACHINES = ("hung-pi", "isaac-pi", "baran-pi", "yoon-pi")      # = fleet.common.FRED_MACHINES
ALL = "all"                                                     # Intent.machine for "all FrEDs" / "everything"

# Heard or typed forms -> machine. Keys are lower case, after grammar.normalise() (hyphens and punctuation become
# spaces, runs of spaces collapse). The misheard forms come from the lead's whisper runs on host-pi (4 Dec 2026):
# tiny.en heard "isaa c pi" and "i sik pi" for isaac-pi and "baron pi" for baran-pi.
MACHINE_ALIASES = {
    "hung pi": "hung-pi", "hung": "hung-pi", "hong pi": "hung-pi", "hong": "hung-pi", "hung pie": "hung-pi",
    "isaac pi": "isaac-pi", "isaac": "isaac-pi", "isaak": "isaac-pi", "isak": "isaac-pi", "isaa c pi": "isaac-pi",
    "i sik pi": "isaac-pi", "isaac pie": "isaac-pi", "eisack": "isaac-pi",
    "baran pi": "baran-pi", "baran": "baran-pi", "baron pi": "baran-pi", "baron": "baran-pi", "barren": "baran-pi",
    "barren pi": "baran-pi", "baran pie": "baran-pi",
    "yoon pi": "yoon-pi", "yoon": "yoon-pi", "yun pi": "yoon-pi", "yoon pie": "yoon-pi", "you pi": "yoon-pi",
    "young pi": "yoon-pi", "young pie": "yoon-pi",
}
ALL_WORDS = ("all four", "all pis", "all pies", "all the pis", "all the pies", "every pi", "every pie", "all freds", "all fred", "every fred", "all machines", "every machine", "all of them", "everything",
             "all")

# ---------------------------------------------------------------- settings (fred-core setpoints)
@dataclass(frozen=True)
class Setting:
    key: str            # a key of fleet.core.api.LIMITS
    name: str           # how replies name it: "heater temperature"
    short: str          # card title: "Heater"
    unit: str           # shown after the number: "°C"
    say_unit: str       # spoken after the number: "degrees"
    step: float         # one −/+ step on the FrED tab (fred-tab.js SETS), and one voice step
    decimals: int       # digits after the point when shown or spoken
    words: tuple        # words that name it (after normalise); grammar matches the longest first

    @property
    def lo(self) -> float:
        return core_api.LIMITS[self.key][0]

    @property
    def hi(self) -> float:
        return core_api.LIMITS[self.key][1]


SETTINGS = {s.key: s for s in [
    Setting("temp_c", "heater temperature", "Heater", "°C", "degrees", 5.0, 0,
            ("heater temperature", "heater temp", "hot end", "hotend", "nozzle", "heaters", "heater", "temperature", "temp")),
    Setting("fan_pct", "fan", "Fan", "%", "percent", 5.0, 0,
            ("cooling fan", "fans", "fan", "cooling", "blower")),
    Setting("spool_pct", "spool", "Spool", "%", "percent", 5.0, 0,
            ("spool power", "spool speed", "spool motors", "spool motor", "winding speed", "spooler", "spools", "spool", "winding", "winder", "take up")),
    Setting("extruder_rpm", "extruder", "Extruder", "RPM", "RPM", 0.5, 1,
            ("extruder speed", "extrusion speed", "extruder motors", "extruder motor", "stepper motors", "stepper motor",
             "stepper speed", "steppers", "stepper", "extruders", "extruder", "extrusion", "feed rate", "feed")),
    Setting("target_diam_mm", "target diameter", "Diameter", "mm", "millimetres", 0.01, 2,
            ("target diameter", "fiber diameter", "fibre diameter", "diameter", "thickness")),
]}
# Not by voice (stay two-press on screen, SYNTHESIS): PID gains, mode.

# Relative changes (SYNTHESIS P12): no size word or "a bit" = 1 step, "a lot" = 3 steps, "by N" = exactly N units.
BIG_STEPS = 3
SMALL_WORDS = ("a little bit", "a little", "a bit", "a touch", "slightly", "bit")
BIG_WORDS = ("a lot", "a lot more", "a whole lot", "a ton", "a bunch", "loads", "much", "way")

# ---------------------------------------------------------------- intents
# set        machine, setting, value (absolute, setting units)
# nudge      machine, setting, value (signed change, setting units; grammar applies the step rules above)
# stop       machine (a FrED name or None = target). "stop all", "everything off", and a bare "stop" give stop_all
# stop_all   -
# off        machine, setting (the part: temp_c, fan_pct, spool_pct, extruder_rpm). Like the part's Off button:
#            acts at once, behind no switch; its level is kept
# on         machine, setting (refused, except with Talk on at host-pi: then asked aloud, needs a spoken yes)
# status     machine (name, ALL or None), what (STATUS_WHAT)
# photo      machine           (every role)
# checks     machine           (admin/operator: the agent's bring-up checks; read-only)
# start      machine           (refused, except with Talk on at host-pi: fleet/hub/voice_handsfree.py)
# cancel     machine           (cancel a waiting start)
# tier2_on   machine           (enable Tier 2 fast rules on one FrED or ALL)
# tier2_off  machine           (disable Tier 2 fast rules on one FrED or ALL)
# clear_trip machine           (unlatch a safety trip on one FrED; always asks confirm)
# direction  machine           (which way one FrED's extruder turns; value 1 flipped, 0 normal, None the other way;
#                               always asks confirm. what "first": the line also asked it to run, so nothing is done)
# ask_tier3  machine, what     (start a 27B Advisor run; what = optional operator note)
# yes, no    -                 (answer the newest turn waiting for a yes)
# undo       -                 (undo the newest change of this person, within UNDO_S)
# repeat     -                 (say the last reply again)
# quiet      -                 (stop speaking; the page handles it, the hub only logs it)
# help       -                 (what can I say)
ACTIONS = ("set", "nudge", "stop", "stop_all", "status", "photo", "checks", "start", "cancel",
           "tier2_on", "tier2_off", "clear_trip", "ask_tier3", "direction",
           "yes", "no", "undo", "repeat", "quiet", "help", "party_on", "party_off", "off", "on")
CONTROL_ACTIONS = ("yes", "no", "undo", "repeat", "quiet", "help", "party_on", "party_off")
STATUS_WHAT = ("temperature", "state", "fan", "spool", "extruder", "diameter", "online", "trip", "all")


@dataclass(frozen=True)
class Intent:
    action: str                 # one of ACTIONS
    machine: str | None = None  # a MACHINES name, ALL, or None (not said: the bridge uses the target)
    setting: str | None = None  # a SETTINGS key (set, nudge; status may also use it)
    value: float | None = None  # set: new value; nudge: signed change. Setting units, never clamped by the grammar
    what: str | None = None     # status: one of STATUS_WHAT
    text: str = ""              # the normalised text it came from
    source: str = "grammar"     # "grammar" or "needle" (a Needle intent is only ever proposed, never run)

    def to_dict(self) -> dict:
        return asdict(self)


# grammar.parse(text) returns a Parse: exactly one of intent / reason is set.
@dataclass(frozen=True)
class Parse:
    intent: Intent | None
    reason: str | None = None   # plain words for why nothing matched, e.g. "No setting named."
    text: str = ""              # the normalised text


# ---------------------------------------------------------------- safety switches (SYNTHESIS P16-P19)
# Held by the hub per login, in memory: every switch is OFF at hub start and turns itself OFF after SWITCH_IDLE_OFF_S
# without a command from that person. Only admin and operator may turn one on. The page only shows them.
#   control  OFF: a change is understood and shown as a card with Send / Cancel; nothing moves until Send is pressed.
#            ON:  a change runs at once and is affirmed when fred-core confirms it, except the READBACK cases below,
#                 which wait for "yes" or Send.
# Always on, for every role, never behind a switch: stop, stop_all, status, photo, quiet, repeat, help.
# Part off is never behind a switch either (admin, operator or the host-pi screen).
# A card made while "control" was OFF can only be sent by a press (POST /api/voice/answer "send", via a button);
# a spoken "yes" is refused for it ("Voice control is off: press Send").
#
# Target (SYNTHESIS P13): the page sends `target` = the machine picked on the Target button or on the FrED tab. A
# machine named in a line applies to that line only and never moves the target. No machine named and no target:
# the turn asks "Which FrED?" (needs "machine", choices = MACHINES).
#
# Not a command (SYNTHESIS P14, P24): status questions are answered from live data. Other text goes to the model
# (MODEL_URL) only when health()["model"] is true and the line is typed or is a spoken question; otherwise the reply
# is "I didn't get that." with EXAMPLES as buttons.
SWITCHES = ("control",)
SWITCH_LABELS = {"control": "Voice control"}
SWITCH_IDLE_OFF_S = 1800.0

# A change waits for "yes" or Send even with "control" ON when (SYNTHESIS P19, P25):
READBACK_ALL = True                 # it targets all FrEDs
READBACK_HEATER_UP_C = 20.0         # the heater goes UP by more than this
READBACK_JUMP = {"fan_pct": 30.0, "spool_pct": 30.0, "extruder_rpm": 5.0, "target_diam_mm": 0.1}  # |change| above
# ... or it came from Needle (source "needle").
CONFIRM_WAIT_S = 60.0               # a card waiting for yes/Send expires after this
# What every question asks people to say (Hung, 8 Dec). A bare "yes" still counts when heard, but host-pi's recogniser
# caught it 3 times in 9 against 9 in 9 for "confirm" (computer voices, 8 Dec).
SAY_CONFIRM = "confirm"
UNDO_S = 10.0                       # Undo is offered this long after a change is done
CONFIRM_TIMEOUT_S = 3.0             # wait this long for fred-core telemetry to show a new setpoint (2 Hz telemetry)

# ---------------------------------------------------------------- turns (one line of the conversation)
# A turn is a JSON object the hub keeps and the page draws:
#   id         str, unique
#   ts         float, hub clock when it started;  updated: float, last change
#   who        the login (or user name) it belongs to; the conversation is per person, shared across their devices
#   via        "voice" | "text" | "button"
#   heard      what whisper heard or what was typed (shown in quotes)
#   kind       "command" | "status" | "chat" | "control" | "unknown"
#   intent     Intent.to_dict() or None
#   machines   [machine names it acts on]
#   summary    the card title in plain words, e.g. "Fan · isaac-pi · 30 → 40 %"
#   state      one of TURN_STATES
#   reply      one short sentence, shown and (when the page speaks) spoken, e.g. "Fan on isaac-pi set to 40 percent."
#   detail     hover text: where the result comes from, e.g. "fred-core telemetry, 03:41:12"
#   needs      None | "confirm" (Send/Cancel or yes/no) | "machine" (pick one of `choices`)
#   choices    list of machine names when needs == "machine", else []
#   undo_until float or None: Undo is offered until this hub time
#   results    {machine: {"ok": bool, "state": str|None, "error": str|None}}
#   examples   [short phrases to offer as buttons] (unknown text, help)
#   speak      bool: whether this reply should be spoken if the page's Speak is on (False for typed turns)
TURN_STATES = ("understood", "needs_confirm", "needs_machine", "running", "thinking",
               "done", "unconfirmed", "failed", "refused", "answered", "cancelled", "expired")
TERMINAL_STATES = ("done", "unconfirmed", "failed", "refused", "answered", "cancelled", "expired")
TURNS_KEEP = 50                     # per person, newest kept
EXAMPLES = ("fan on isaac-pi to 40 percent", "slow down the winding", "lower the heater 5 degrees",
            "what's the temperature on hung-pi", "stop all")

# ---------------------------------------------------------------- HTTP (hub.py routes; POSTs need X-Fred: 1)
# POST /api/voice/say      {"text", "via": "text"|"voice"|"button", "target": machine|null}  -> {"ok", "turn"}
# POST /api/voice/audio?target=<machine>   body: 16 kHz mono 16-bit PCM WAV (Content-Type audio/wav), at most
#                                          MAX_AUDIO_BYTES                                -> {"ok", "heard", "turn"}
# POST /api/voice/answer   {"id", "answer": "send"|"cancel"|<machine name>}               -> {"ok", "turn"}
# POST /api/voice/undo     {"id"}                                                         -> {"ok", "turn"}
# POST /api/voice/switch   {"name": one of SWITCHES, "on": bool}                          -> {"ok", "switches"}
# POST /api/voice/speak    {"id"}  (the reply of that turn)                               -> audio/wav, or JSON error
# GET  /api/voice/turns?since=<float>   this person's turns updated after `since` (all kept if 0)
#                                       -> {"turns": [...oldest first], "switches", "services", "now"}
# /api/state gains "voice": {"switches": {name: bool}, "services": {"stt": bool, "tts": bool, "model": bool},
#                            "busy": bool}
# Errors are {"ok": false, "error": "<plain words>"}; a refused command is still a turn (state "refused").
MAX_TEXT_CHARS = 300
MAX_AUDIO_BYTES = 512 * 1024        # 16 s of 16 kHz mono 16-bit WAV
MAX_AUDIO_S = 15.0
MAX_SPEAK_CHARS = 240

# ---------------------------------------------------------------- speech services on host-pi (127.0.0.1 only)
STT_URL = "http://127.0.0.1:8091/inference"     # whisper-server (fred-stt.service), model ggml-base.en.bin
TTS_URL = "http://127.0.0.1:8092/speak"         # fleet/voice/tts_server.py (fred-tts.service), Piper lessac-medium
TTS_HEALTH_URL = "http://127.0.0.1:8092/health"
MODEL_URL = "http://127.0.0.1:9991/v1/chat/completions"   # copilot-adapter -> dllama-api (often down)
MODEL_HEALTH_URL = "http://127.0.0.1:9991/v1/models"
STT_SAMPLE_RATE = 16000
# whisper keeps the last audio_ctx it was sent, so the hub sends one with every clip: 50 units per second of audio
# (1500 = 30 s), plus a margin. Short windows are the main speed-up, but too short a window makes whisper loop
# (lead's checks on host-pi, 4 Dec 04:10, base.en, four 1.9-2.4 s commands: 150 -> one clip looped "lower lower..."
# for 56 s; 224 -> one clip timed out; 256 -> right but one clip took 20 s of retries; 320 -> all 4 right in 3.7 s;
# 384 -> all 4 right in 4.2 s). So never below 320 (6.4 s), and a wide margin for longer clips.
STT_CTX_PER_S = 50
STT_CTX_MARGIN = 128
STT_CTX_MIN = 320
STT_CTX_MAX = 1500
# Vocabulary prompt for whisper: names and words it should expect.
STT_PROMPT = ("FrED, hung-pi, isaac-pi, baran-pi, yoon-pi, fan, heater, temperature, spool, winding, extruder, "
              "stepper, diameter, percent, degrees, celsius, RPM, Tier 2, clear trip, 27B advisor, stop, start, cancel, undo, yes, no.")

# ---------------------------------------------------------------- module interfaces (who calls what)
# fleet/voice/grammar.py   (builder A)   parse(text: str) -> Parse;  normalise(text: str) -> str
# fleet/voice/speech.py    (builder C)   class SpeechError(Exception)   (message in plain words)
#                                        LOCK: threading.Lock          (one whisper or Piper job at a time on the Pi)
#                                        wav_info(data: bytes) -> (rate, channels, bits, seconds)  raises SpeechError
#                                        transcribe(wav: bytes, *, url=STT_URL, prompt=STT_PROMPT, timeout=30.0) -> str
#                                        speak(text: str, *, url=TTS_URL, timeout=15.0) -> bytes   (a WAV file)
#                                        health(*, now: float | None = None) -> {"stt": bool, "tts": bool,
#                                                                               "model": bool}  (cached 10 s)
#                                        ask_model(messages: list[dict], *, url=MODEL_URL, timeout=60.0) -> str
# fleet/voice/tts_server.py (builder C)  python -m fleet.voice.tts_server --voice <onnx> [--host] [--port]
#                                        GET /health -> {"ok": true, "voice": name};  POST /speak {"text"} -> audio/wav
# fleet/hub/voice.py       (builder B)   class VoiceBridge(hub, stt=None, tts=None, model=None, health=None)
#                                        stt(wav)->str, tts(text)->bytes, model(messages)->str, health()->dict;
#                                        None = the speech.py function. Methods called by hub.py:
#                                        start() -> None (hub main: starts the 10 s health thread; view() never
#                                        makes a network call); view(me) -> dict; turns(me, since) -> dict;
#                                        say(me, text, via, target) -> dict
#                                        audio(me, wav, target) -> dict; answer(me, turn_id, answer) -> dict
#                                        undo(me, turn_id) -> dict; switch(me, name, on) -> dict
#                                        speak(me, turn_id) -> bytes (WAV) | dict (JSON error)

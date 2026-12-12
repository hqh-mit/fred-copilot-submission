"""Voice mode: the hub's client for the speech services on host-pi and for the model (design:
docs/design-memos/voice-mode/SYNTHESIS.md; names and limits: fleet/voice/contract.py).

    transcribe(wav)      a 16 kHz mono 16-bit WAV clip -> the words in it (whisper-server, fred-stt.service, :8091)
    speak(text)          one short reply -> a WAV file (fleet/voice/tts_server.py around Piper, fred-tts.service, :8092)
    speak_stream(text)   the same reply phrase by phrase -> an iterator of small WAV files, each as soon as it is made
    health()             {"stt", "tts", "model"}: which of them answer right now (cached 10 s)
    ask_model(messages)  one chat reply for a line that isn't a command (copilot-adapter, :9991; often down)

All on 127.0.0.1, never through a proxy. Standard library only: the hub runs /usr/bin/python3 with only paho-mqtt.
Every failure is a SpeechError whose message is one short sentence in plain words for the page; the technical detail
goes to the log. Nothing here keeps audio or logs what was said.

LOCK: host-pi runs one whisper or Piper job at a time (two at once would each run at half speed, and the Pi heats up:
74 °C in the lead's back-to-back tests). These functions never take LOCK themselves. The caller holds it around
transcribe() and speak(), for as long as it needs, e.g. `with speech.LOCK: text = speech.transcribe(wav)`.
health() and ask_model() don't need it (the checks are tiny, and the model runs on the other Pis).
"""
from __future__ import annotations

import http.client
import io
import json
import logging
import math
import re
import secrets
import struct
import threading
import time
import urllib.error
import urllib.request
import wave
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

from fleet.voice.contract import (MAX_AUDIO_S, MAX_SPEAK_CHARS, MODEL_HEALTH_URL, MODEL_URL, STT_CTX_MARGIN,
                                  STT_CTX_MAX, STT_CTX_MIN, STT_CTX_PER_S, STT_PROMPT, STT_SAMPLE_RATE, STT_URL,
                                  TTS_HEALTH_URL, TTS_URL)

log = logging.getLogger("fred-hub.speech")

LOCK = threading.Lock()             # one whisper or Piper job at a time; held by the caller (see above)

HEALTH_TTL_S = 10.0                 # health() answers from its cache for this long
HEALTH_TIMEOUT_S = 1.0              # each health check waits at most this long
MODEL_MAX_TOKENS = 200
MAX_ANSWER_BYTES = 8 * 1024 * 1024  # never read more than this from a service (a 240-character reply is ~1 MB of WAV)

NOT_WAV = "The recording isn't a WAV file."

# The TTS server's phrase-by-phrase answer (format: fleet/voice/tts_server.py). Same host and port as TTS_URL.
TTS_STREAM_URL = TTS_URL.rsplit("/", 1)[0] + "/speak-stream"
STREAM_TYPE = "application/x-fred-wav-stream"
MAX_PIECE_BYTES = 2 * 1024 * 1024   # one phrase; a 240-character reply in one piece is ~1 MB

# What to say when a service can't be reached, is too slow, or answers with an error.
_WORDS = {
    "stt": ("Speech-to-text is not running on host-pi.", "Speech-to-text took too long.", "Speech-to-text failed."),
    "tts": ("Text-to-speech is not running on host-pi.", "Text-to-speech took too long.", "Text-to-speech failed."),
    "model": ("The model is offline.", "The model took too long.", "The model didn't answer."),
}

# whisper's tags for sounds that aren't words: [BLANK_AUDIO], [ Silence ], (wind blowing), *sigh*.
_NOT_WORDS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*")
_THINK = re.compile(r"<think>.*?(?:</think>|$)", re.S)     # a model's hidden reasoning, if any ever comes through

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # no proxy: everything is on 127.0.0.1

_health_lock = threading.Lock()
_health_cache: tuple[float, dict] | None = None             # (time it was measured, answer)


class SpeechError(Exception):
    """A speech or model call failed. str(error) is one short sentence in plain words, fit for the page."""


# ------------------------------------------------------------------ WAV files
def wav_info(data: bytes) -> tuple[int, int, int, float]:
    """(sample rate in Hz, channels, bits per sample, seconds) of a RIFF/WAVE PCM file. Seconds count the sound that
    is really there. Raises SpeechError for anything else: not RIFF/WAVE, compressed or float samples, a broken
    header."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SpeechError(NOT_WAV)
    data = bytes(data)
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise SpeechError(NOT_WAV)
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = len(w.readframes(w.getnframes())) // (channels * width)
    except Exception as e:      # wave.Error, EOFError and friends: whatever the cause, it isn't a WAV we can use
        raise SpeechError(NOT_WAV) from e
    if rate <= 0:
        raise SpeechError(NOT_WAV)
    return rate, channels, width * 8, frames / rate


# ------------------------------------------------------------------ speech to text
def audio_ctx_for(seconds: float) -> int:
    """whisper's audio window for a clip: STT_CTX_PER_S units per second of sound plus STT_CTX_MARGIN, kept within
    STT_CTX_MIN..STT_CTX_MAX (1500 = whisper's full 30 s). A short window is the main speed-up (lead's check C1)."""
    units = math.ceil(round(seconds * STT_CTX_PER_S, 6)) + STT_CTX_MARGIN    # round(): 3.3 s is 165 units, not 166
    return max(STT_CTX_MIN, min(STT_CTX_MAX, units))


def transcribe(wav: bytes, *, url: str = STT_URL, prompt: str = STT_PROMPT, timeout: float = 30.0) -> str:
    """The words in a 16 kHz mono 16-bit WAV clip of at most MAX_AUDIO_S, heard by whisper-server: one line, spaces
    tidied, whisper's sound tags such as [BLANK_AUDIO] removed. "" means no words were heard. The caller holds LOCK.

    Every request carries its own audio_ctx (whisper-server keeps the last one it was sent) and the vocabulary prompt.
    """
    rate, channels, bits, seconds = wav_info(wav)
    if (rate, channels, bits) != (STT_SAMPLE_RATE, 1, 16):
        log.info("stt: refused a %d Hz, %d channel, %d-bit clip", rate, channels, bits)
        raise SpeechError("The recording must be 16 kHz mono 16-bit WAV.")
    if seconds <= 0:
        raise SpeechError("The recording is empty.")
    if seconds > MAX_AUDIO_S:
        raise SpeechError(f"The recording is longer than {MAX_AUDIO_S:g} s.")
    fields = {"response_format": "json", "audio_ctx": str(audio_ctx_for(seconds)), "temperature": "0.0",
              "prompt": prompt}
    body, ctype = _multipart(fields, "file", "clip.wav", bytes(wav), "audio/wav")
    t0 = time.monotonic()
    status, data = _request("stt", url, body, ctype, timeout)
    answer = _json(data)
    text = None if "error" in answer else answer.get("text")
    if status != 200 or not isinstance(text, str):
        log.warning("stt: HTTP %d, %s", status, _detail(answer, data))
        raise SpeechError(_WORDS["stt"][2])
    log.info("stt: %.1f s clip (audio_ctx %s) heard in %.1f s", seconds, fields["audio_ctx"], time.monotonic() - t0)
    return " ".join(_NOT_WORDS.sub(" ", text).split())


def _multipart(fields: dict, file_field: str, filename: str, data: bytes, ctype: str) -> tuple[bytes, str]:
    """A multipart/form-data body, the way a browser sends a form with a file, and its Content-Type header."""
    values = {name: str(value).encode() for name, value in fields.items()}
    while True:
        boundary = "fred-voice-" + secrets.token_hex(16)
        mark = boundary.encode()
        if mark not in data and not any(mark in v for v in values.values()):
            break
    parts = [b"--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (mark, name.encode(), value)
             for name, value in values.items()]
    parts.append(b"--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
                 % (mark, file_field.encode(), filename.encode(), ctype.encode()) + data + b"\r\n")
    parts.append(b"--%s--\r\n" % mark)
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


# ------------------------------------------------------------------ text to speech
def speak(text: str, *, url: str = TTS_URL, timeout: float = 15.0) -> bytes:
    """A WAV file of `text` read aloud by Piper. Spaces are tidied and text over MAX_SPEAK_CHARS is cut at a word.
    The caller holds LOCK."""
    text = _trim(" ".join(str(text or "").split()), MAX_SPEAK_CHARS)
    if not text:
        raise SpeechError("Nothing to say.")
    status, data = _request("tts", url, json.dumps({"text": text}).encode(), "application/json", timeout)
    if status != 200:
        log.warning("tts: HTTP %d, %s", status, _detail(_json(data), data))
        raise SpeechError(_WORDS["tts"][2])
    try:
        seconds = wav_info(data)[3]
    except SpeechError:
        seconds = 0.0
    if seconds <= 0:
        log.warning("tts: the answer was not a WAV with sound (%d bytes)", len(data))
        raise SpeechError("Text-to-speech gave no sound.")
    return data


def speak_stream(text: str, *, url: str = TTS_STREAM_URL, timeout: float = 15.0) -> Iterator[bytes]:
    """`text` read aloud by Piper phrase by phrase: an iterator of WAV files, each given as soon as the TTS server
    has made it. Text is tidied and cut as in speak(). The first phrase is fetched before this returns, so a TTS
    server that is down, slow or failing raises SpeechError here, as speak() does. Later, the iterator raises
    SpeechError if the stream breaks off. `timeout` is per phrase. Close the iterator (or finish it) to hang up: the
    server then stops making phrases. The caller holds LOCK until then."""
    text = _trim(" ".join(str(text or "").split()), MAX_SPEAK_CHARS)
    if not text:
        raise SpeechError("Nothing to say.")
    down, slow, failed = _WORDS["tts"]
    req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        resp = _OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:         # the server answered with an error: its words go to the log
        with e:
            try:
                data = e.read(MAX_ANSWER_BYTES)
            except (OSError, http.client.HTTPException):
                data = b""
        log.warning("tts: HTTP %d, %s", e.code, _detail(_json(data), data))
        raise SpeechError(failed) from e
    except urllib.error.URLError as e:          # no connection
        slow_connect = isinstance(e.reason, TimeoutError)
        log.warning("tts: %s %s", "no answer from" if slow_connect else "can't reach", url)
        raise SpeechError(slow if slow_connect else down) from e
    except TimeoutError as e:                   # connected, but the first phrase took too long
        log.warning("tts: no answer from %s within %.1f s", url, timeout)
        raise SpeechError(slow) from e
    except (OSError, http.client.HTTPException, ValueError) as e:
        log.warning("tts: %s from %s", type(e).__name__, url)
        raise SpeechError(failed) from e
    try:
        if resp.headers.get_content_type() != STREAM_TYPE:
            log.warning("tts: the stream answer was %s", resp.headers.get_content_type())
            raise SpeechError(failed)
        first = _piece(resp, slow, failed)
        if first is None:
            log.warning("tts: the stream had no sound")
            raise SpeechError("Text-to-speech gave no sound.")
    except BaseException:
        resp.close()
        raise
    return _pieces(resp, first, slow, failed)


def _pieces(resp, first: bytes, slow: str, failed: str) -> Iterator[bytes]:
    try:
        yield first
        while (wav := _piece(resp, slow, failed)) is not None:
            yield wav
    finally:
        resp.close()


def _piece(resp, slow: str, failed: str) -> bytes | None:
    """The next WAV file of a stream, or None at its end mark. SpeechError if it breaks off or isn't sound."""
    try:
        head = resp.read(4)
        size = struct.unpack(">I", head)[0] if len(head) == 4 else -1
        if size > MAX_PIECE_BYTES:
            log.warning("tts: a %d-byte piece in the stream", size)
            raise SpeechError(failed)
        data = resp.read(size) if size > 0 else b""
    except TimeoutError as e:
        log.warning("tts: the stream stalled")
        raise SpeechError(slow) from e
    except (OSError, http.client.HTTPException) as e:
        log.warning("tts: %s in the stream", type(e).__name__)
        raise SpeechError(failed) from e
    if size == 0:
        return None
    if size < 0 or len(data) != size:
        log.warning("tts: the stream broke off")
        raise SpeechError(failed)
    try:
        seconds = wav_info(data)[3]
    except SpeechError:
        seconds = 0.0
    if seconds <= 0:
        log.warning("tts: a piece of the stream was not a WAV with sound (%d bytes)", size)
        raise SpeechError(failed)
    return data


def _trim(text: str, limit: int) -> str:
    """At most `limit` characters, cut at the last space when that keeps at least half."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(" ,;:-")


# ------------------------------------------------------------------ health
def health(*, now: float | None = None) -> dict:
    """{"stt": bool, "tts": bool, "model": bool}: True when that service answers right now.

    stt: whisper-server's root page answers (it loads its model before it listens). tts: GET TTS_HEALTH_URL says ok.
    model: GET MODEL_HEALTH_URL is 200 with a "data" list and no "error" (the adapter answers {"error": ...} when the
    model cluster is down). Each check waits at most 1 s. The answer is cached for 10 s; `now` is a time.monotonic()
    value, for tests. A second caller during a refresh waits for it (at most about 3 s)."""
    global _health_cache
    now = time.monotonic() if now is None else now
    with _health_lock:
        if _health_cache is not None and 0 <= now - _health_cache[0] < HEALTH_TTL_S:
            return dict(_health_cache[1])
        answer = {
            "stt": _answers("stt", _root(STT_URL), lambda j: True),
            "tts": _answers("tts", TTS_HEALTH_URL, lambda j: j.get("ok") is True),
            "model": _answers("model", MODEL_HEALTH_URL,
                              lambda j: isinstance(j.get("data"), list) and "error" not in j),
        }
        _health_cache = (now, answer)
        return dict(answer)


def _root(url: str) -> str:
    u = urlsplit(url)
    return urlunsplit((u.scheme, u.netloc, "/", "", ""))


def _answers(service: str, url: str, good) -> bool:
    """True when GET url gives HTTP 200 and good(the answer's JSON object, or {}) is true."""
    try:
        status, body = _request(service, url, None, None, HEALTH_TIMEOUT_S, quiet=True)
    except SpeechError:
        return False
    return status == 200 and bool(good(_json(body)))


# ------------------------------------------------------------------ the model
def ask_model(messages: list[dict], *, url: str = MODEL_URL, timeout: float = 60.0) -> str:
    """One reply from the model through copilot-adapter (OpenAI chat completion, not streamed, at most 200 tokens),
    stripped. Raises SpeechError when the model is down, too slow, or answers with an error or nothing."""
    if not isinstance(messages, list) or not messages:
        raise SpeechError("Nothing to ask.")
    payload = {"model": "dllama", "messages": messages, "max_tokens": MODEL_MAX_TOKENS, "stream": False}
    status, data = _request("model", url, json.dumps(payload).encode(), "application/json", timeout,
                            headers={"X-Fred-Lookup": "1"})   # a lookup: the adapter lets a 4B answer it
    down, _, failed = _WORDS["model"]
    answer = _json(data)
    if status != 200 or "error" in answer:
        log.warning("model: HTTP %d, %s", status, _detail(answer, data))
        raise SpeechError(down if status in (502, 503, 504) else failed)
    try:
        content = answer["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        content = None
    text = _THINK.sub("", content).strip() if isinstance(content, str) else ""
    if not text:
        log.warning("model: no text in the answer")
        raise SpeechError(failed)
    return text


# ------------------------------------------------------------------ HTTP
def _request(service: str, url: str, data: bytes | None, ctype: str | None, timeout: float,
             quiet: bool = False, headers: dict | None = None) -> tuple[int, bytes]:
    """(HTTP status, body) of one GET (data None) or POST. Any HTTP answer is returned, errors included. Raises
    SpeechError with the service's plain words when it can't be reached, is too slow, or breaks off."""
    down, slow, failed = _WORDS[service]
    note = log.debug if quiet else log.warning
    try:
        req = urllib.request.Request(url, data=data, method="GET" if data is None else "POST",
                                     headers=headers or {})
        if ctype:
            req.add_header("Content-Type", ctype)
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read(MAX_ANSWER_BYTES)
    except urllib.error.HTTPError as e:         # an answer with an error status: the caller decides
        try:
            return e.code, e.read(MAX_ANSWER_BYTES)
        except (OSError, http.client.HTTPException):
            return e.code, b""
        finally:
            e.close()
    except urllib.error.URLError as e:          # no connection (refused, or the connect timed out)
        if isinstance(e.reason, TimeoutError):
            note("%s: no answer from %s within %.1f s", service, url, timeout)
            raise SpeechError(slow) from e
        note("%s: can't reach %s (%s)", service, url, e.reason)
        raise SpeechError(down) from e
    except TimeoutError as e:                   # connected, but the answer took too long
        note("%s: no answer from %s within %.1f s", service, url, timeout)
        raise SpeechError(slow) from e
    except (OSError, http.client.HTTPException, ValueError) as e:   # dropped mid-answer, or a bad URL
        note("%s: %s from %s", service, type(e).__name__, url)
        raise SpeechError(failed) from e


def _json(data: bytes) -> dict:
    """The parsed JSON object, or {} when it isn't one."""
    try:
        obj = json.loads(data)
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


def _detail(answer: dict, data: bytes) -> str:
    """A short note for the log: the service's own error message, else only the answer's size (an odd answer could
    hold what was said, and that never goes to the log)."""
    if answer.get("error"):
        return str(answer["error"])[:200]
    return f"{len(data)} bytes, not the expected answer"

"""Dictation for the Advisor's question box (POST /api/voice/dictate, static/dictate.js): sound in, words out for the
person to check. Nothing said is acted on, with one exception: a short spoken Stop still stops.
"""
from __future__ import annotations

from fleet.hub import voice_words as W
from fleet.voice import asking as A
from fleet.voice import contract as VC

SHORT = 4          # a Stop said while dictating is at most this many words; longer is a question that mentions stopping
FILLERS = frozenset("please now hey ok okay wait no fred".split())


def hear(sp, wav: bytes, stt) -> str:
    """The words in a recorded clip (16 kHz mono 16-bit WAV, at most MAX_AUDIO_S). Shared with voice commands."""
    try:
        rate, channels, bits, secs = sp.wav_info(wav)
    except sp.SpeechError:
        raise
    except Exception as e:  # noqa: BLE001  wav_info should only raise SpeechError
        raise sp.SpeechError("The recording isn't a WAV file.") from e
    if (rate, channels, bits) != (VC.STT_SAMPLE_RATE, 1, 16):
        raise sp.SpeechError("The recording must be 16 kHz mono 16-bit WAV.")
    if secs > VC.MAX_AUDIO_S:
        raise sp.SpeechError(f"Too long: keep it under {VC.MAX_AUDIO_S:g} s.")
    return stt(wav)


def spoken_stop(parse, heard: str) -> bool:
    """Is this clip a Stop command rather than words for the box?"""
    opened = A.opening(heard)
    if opened and opened[1]:                   # "question did it stop": a question, unless nothing but a Stop follows
        if not A.bare_stop(opened[1]):
            return False
        heard = opened[1]
    said = W.norm(heard)
    words = [w for w in said.split() if w not in FILLERS]
    words = [w for i, w in enumerate(words) if i == 0 or w != words[i - 1]]     # "stop stop stop" is one word
    if len(words) > SHORT and "emergency stop" not in said:
        return False
    intent = parse(heard).intent
    return intent is not None and intent.action in ("stop", "stop_all")

"""Doctor mode's words: one typed or heard line -> a DoctorIntent, or None when the line is not a doctor command.

Tried before the FrED grammar (fleet/voice/grammar.py), which reads "picture" as a FrED photo and a bare "stop" as
STOP ALL. Rules only, no model. "stop video" must end here and never reach the stop words; a bare "stop",
"stop all" and "stop <machine>" are NOT doctor commands and fall through untouched (Hung's stop rule).
"""
from __future__ import annotations

import re

from fleet.doctor import contract as D
from fleet.voice import grammar as G

_WAKE = sorted(D.WAKE_WORDS, key=len, reverse=True)
_POINT = r"(?:this|that|it|here|these|those|now)"
_PHOTO = r"(?:image|photo|photograph|picture|pic|snapshot|still|shot)"
_VIDEO = r"(?:video|vid|clip|film|movie|recording|footage)"
_AUDIO = r"(?:audio|sound)"
_A = r"(?:a|an|the|one)"
_SILENT = re.compile(r"\b(?:without (?:the )?(?:sound|audio)|with no (?:sound|audio)|no (?:sound|audio)|silent(?:ly)?|"
                     r"muted?|sound off)\b")
_WITH_SOUND = re.compile(r"\b(?:with (?:the )?(?:sound|audio)|sound on)\b")
_SECS = re.compile(r"\bfor (.+?) (seconds?|secs?|minutes?|mins?)\b")

_SESSION_ON = ("doctor on", "doctor mode on", "doctor mode", "start doctor", "start doctor mode", "open doctor",
               "start the doctor", "turn on doctor mode", "turn doctor mode on", "start a doctor session",
               "start doctor session", "camera on")
_SESSION_OFF = ("doctor off", "doctor mode off", "end doctor", "end doctor mode", "stop doctor", "stop doctor mode",
                "close doctor", "end the session", "end session", "end doctor session", "turn off doctor mode",
                "turn doctor mode off", "camera off")

_STOP_VIDEO = re.compile(rf"^(?:stop|end|finish|cut)(?: the| this| that)? (?:{_VIDEO}|recording|filming|rolling)$"
                         rf"|^(?:{_VIDEO}|recording) (?:off|stop)$|^stop (?:recording|filming)(?: {_POINT})?$")
_STOP_AUDIO = re.compile(rf"^(?:stop|end|finish)(?: the| this| that)? (?:{_AUDIO}|sound recording|audio recording|listening)$"
                         rf"|^{_AUDIO} (?:off|stop)$")
_START_VIDEO = re.compile(rf"^(?:start|begin)(?: {_A})? (?:{_VIDEO}|recording|filming)(?: {_VIDEO})?$"
                          rf"|^(?:{_VIDEO}|recording) (?:on|start)$|^start rolling$|^roll camera$")
_START_AUDIO = re.compile(rf"^(?:start|begin)(?: {_A})? {_AUDIO}(?: recording)?$|^start recording (?:the )?{_AUDIO}$"
                          rf"|^{_AUDIO} (?:on|start)$")
_VIDEO_THIS = re.compile(rf"^(?:{_VIDEO}|film|record) {_POINT}$|^(?:take|make|get|grab|shoot|record|capture)(?: {_A})?"
                         rf"(?: short| quick)? {_VIDEO}(?: of {_POINT})?$|^(?:short |quick )?{_VIDEO}$|^record {_A} {_VIDEO}$")
_AUDIO_THIS = re.compile(rf"^{_AUDIO} {_POINT}$|^(?:take|make|get|grab|record|capture)(?: {_A})?(?: short| quick)? "
                         rf"{_AUDIO}(?: clip| recording)?(?: of {_POINT})?$|^record (?:the )?{_AUDIO}$"
                         rf"|^listen to {_POINT}$|^{_AUDIO}(?: clip| recording)?$")
_PHOTO_THIS = re.compile(rf"^{_PHOTO} {_POINT}$|^(?:take|make|get|grab|snap|shoot|capture)(?: {_A})?(?: quick)? {_PHOTO}"
                         rf"(?: of {_POINT})?$|^(?:snap|capture|shoot) {_POINT}$|^{_PHOTO}$|^{_A} {_PHOTO}$")
_NOTE = re.compile(r"^(?:(?:add|make|take|leave|record|save)(?: a| the| this)? )?(?:voice )?note(?: that| this)?(?:\b|$)")
_NOTE_ON = re.compile(r"^(?:on|for|to)(?: item| number| capture| photo| video| clip)*(?: number)? ")


def _strip_wake(t: str) -> tuple[str, bool]:
    for w in _WAKE:
        if t == w:
            return "", True
        if t.startswith(w + " "):
            return t[len(w) + 1:], True
    return t, False


def _machine(t: str) -> tuple[str | None, str]:
    """(the one machine named, text without it). Two machines or 'all' -> (None, text unchanged)."""
    found, rest = G._machines_in(t)
    if len(found) == 1 and found[0] in G.C.MACHINES:
        return found[0], rest
    return None, t


def _seconds(t: str) -> tuple[float | None, str]:
    m = _SECS.search(t)
    if not m:
        return None, t
    toks = G._numbers(m.group(1).split())
    nums = [x for x in toks if isinstance(x, float)]
    if len(nums) != 1 or len(toks) > 2:
        return None, t
    secs = nums[0] * (60 if m.group(2).startswith("min") else 1)
    return secs, (t[:m.start()] + " " + t[m.end():]).strip()


def _note_text(raw: str, skip_words: int) -> str:
    """The note's own words with their capitals and punctuation: raw minus its first `skip_words` words."""
    words = raw.split()
    kept, seen = [], 0
    for w in words:
        n = len(G._clean(w).split())          # "Note:" is one word; "-" is none; "hung-pi" is two
        if seen < skip_words:
            seen += n
            continue
        kept.append(w)
    return " ".join(kept).strip(" ,.:;-")


def parse_doctor(text: str) -> D.DoctorIntent | None:
    raw = " ".join((text or "").split())
    t = G._clean(raw)
    if not t:
        return None
    if t in _SESSION_ON:
        return D.DoctorIntent("session_on")
    if t in _SESSION_OFF:
        return D.DoctorIntent("session_off")
    body, woke = _strip_wake(t)
    skipped = len(t.split()) - len(body.split())
    for f in ("please", "can you", "could you", "go ahead and", "and", "now"):
        if body.startswith(f + " "):
            body, skipped = body[len(f) + 1:], skipped + len(f.split())
    if not body:
        return None
    if body in ("on", "mode on", "start"):
        return D.DoctorIntent("session_on") if woke else None
    if body in ("off", "mode off", "end"):
        return D.DoctorIntent("session_off") if woke else None

    # notes first: everything after "note" is the person's own words, whatever they contain
    m = _NOTE.match(body)
    if m:
        rest = body[m.end():].strip()
        used = skipped + len(body[:m.end()].split())
        item_no = None
        mo = _NOTE_ON.match(rest + " ")
        if mo:
            after = rest[mo.end():].split() if mo.end() <= len(rest) else []
            r = G._read_number(after, 0) if after else None
            if r and float(r[0]).is_integer() and 0 < r[0] < 10000:
                item_no = int(r[0])
                used += len(rest[:mo.end()].split()) + r[1]
        return D.DoctorIntent("note", item_no=item_no, text=_note_text(raw, used))

    body = re.sub(r"\b(?:please|for me|thanks|thank you)$", "", body).strip()
    if _STOP_VIDEO.match(body):
        return D.DoctorIntent("video_stop")
    if _STOP_AUDIO.match(body):
        return D.DoctorIntent("audio_stop")
    if body.startswith("stop"):
        return None                         # every other "stop ..." belongs to the FrED grammar (STOP ALL)

    sound = True
    if _SILENT.search(body):
        sound, body = False, " ".join(_SILENT.sub(" ", body).split())
    elif _WITH_SOUND.search(body):
        body = " ".join(_WITH_SOUND.sub(" ", body).split())
    secs, body = _seconds(body)
    machine, rest = _machine(body)
    rest = re.sub(r"\b(?:on|for|of|at|in|from)$", "", rest).strip()
    points = bool(re.search(rf"\b{_POINT}\b", rest))

    if _START_VIDEO.match(rest):
        return D.DoctorIntent("video_start", sound=sound, machine=machine)
    if _START_AUDIO.match(rest):
        return D.DoctorIntent("audio_start", machine=machine)
    if _VIDEO_THIS.match(rest):
        return D.DoctorIntent("video", seconds=secs, sound=sound, machine=machine)
    if _AUDIO_THIS.match(rest):
        return D.DoctorIntent("audio", seconds=secs, machine=machine)
    if _PHOTO_THIS.match(rest):
        # "photo of yoon-pi" = that FrED's own camera; "image this for yoon-pi" = host-pi's webcam, tagged yoon-pi
        if machine and not points:
            return D.DoctorIntent("fred_photo", machine=machine)
        return D.DoctorIntent("photo", machine=machine)
    return None


EXAMPLES = ("doctor, image this", "video this for 20 seconds", "start video", "stop video", "audio this",
            "note: the white wire was loose", "note on number 3: reseated it", "photo of yoon-pi", "doctor off")

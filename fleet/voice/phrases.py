"""Voice mode: replies cut into phrases for streaming, and the common replies the TTS server makes at start-up
(design: docs/design-memos/voice-mode/FAST-REPLIES.md).

    split(text)        "Stopped hung-pi; not confirmed: baran-pi. Use the 12 volt switch on those." ->
                       ["Stopped hung-pi;", "not confirmed: baran-pi.", "Use the 12 volt switch on those."]
    common_replies()   the replies the hub says often, worded by the hub's own code, after speakable()
    common_phrases()   those replies cut by split(), each once, most urgent first

Why phrases: Piper makes a whole text before any of it can play (about 0.05 s + 0.30 s per second of speech on
host-pi). Made phrase by phrase, the first phrase plays while the rest is made, and a phrase that comes back often
("Use the 12 volt switch on those.") is made once and kept. A cut falls only where a reader pauses anyway, so the
joins sound natural: after . ? ! ; : or , when a space follows. Never inside a number ("0.41", "1,000": no space
follows) or inside brackets ("(fred-core, 2 seconds ago)"), and never around a number with no punctuation
("55 percent": the research found pieces joined around numbers sound choppy).

Pure Python: no Piper, no network. The hub's wording module (fleet/hub/voice_words.py) is pure too.
"""
from __future__ import annotations

from fleet import common as C
from fleet.hub import voice_words as W
from fleet.voice import contract as VC

MIN_WORDS = 3           # a shorter piece ("Cancelled:", "all fine.") joins its neighbour: Piper says it better whole
BREAKS = ".?!;:,"       # a cut may follow one of these, when a space comes next

# Fixed replies, word for word as fleet/hub/voice.py or voice_words.py write them (a test checks each is still there).
FIXED = (
    "Which FrED?",
    "Sending.",
    "Already sent.",
    "Cancelled.",
    "Cancelled: nothing was sent.",
    "Expired: nothing was sent.",
    "Nothing is waiting.",
    "Nothing is waiting for confirm.",
    "Nothing to say again.",
    "Name a setting and a FrED, ask for status, or say stop.",       # help
    "Name a setting and a number.",
    "Voice control is off: press Send.",
    "Voice control is off: press Undo.",
    "I didn't get that.",
    "That failed on the hub.",
    "The model didn't answer.",
    "The model gave no answer.",
    "No contact with fred-core on any FrED.",
)
# Fixed replies with numbers from the contract: (template as fleet/hub/voice.py writes it, the reply).
FIXED_NUMBERS = (
    ("Nothing to undo: Undo lasts {VC.UNDO_S:g} seconds.", f"Nothing to undo: Undo lasts {VC.UNDO_S:g} seconds."),
    ("Too late: Undo lasts {VC.UNDO_S:g} seconds.", f"Too late: Undo lasts {VC.UNDO_S:g} seconds."),
)
# Replies with one machine name, as fleet/hub/voice.py writes them ({pi} = the machine).
PER_MACHINE = (
    "Start on {pi} cancelled.",
    "{pi} isn't waiting for a start.",
    "No contact with fred-core on {pi}.",
)


def split(text: str, min_words: int = MIN_WORDS) -> list[str]:
    """The text in phrases, in order, spaces tidied; [] for no text. Joining them with spaces gives the text back."""
    text = " ".join(str(text or "").split())
    pieces, start, depth = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch in BREAKS and depth == 0 and i + 1 < len(text) and text[i + 1] == " ":
            pieces.append(text[start:i + 1])
            start = i + 2
    if start < len(text):
        pieces.append(text[start:])
    out, carry = [], ""
    for n, piece in enumerate(pieces):
        cur = f"{carry} {piece}" if carry else piece
        if len(cur.split()) < min_words and n < len(pieces) - 1:
            carry = cur                         # too short: say it with the next piece
            continue
        out.append(cur)
        carry = ""
    if len(out) > 1 and len(out[-1].split()) < min_words:
        last = out.pop()
        out[-1] = f"{out[-1]} {last}"           # a short last piece joins the one before
    return out


def common_replies() -> list[str]:
    """The replies said most often, most urgent first: stop and STOP ALL, then answers about one machine, then the
    rest. Worded by the hub's own code (fleet/hub/voice_words.py) or copied from fleet/hub/voice.py (FIXED, checked
    by a test), and made speakable the way the hub sends them to Piper."""
    ms = VC.MACHINES
    out = [W.stop_all_result({pi: {"ok": True} for pi in ms})["reply"]]                 # "Stopped all 4 FrEDs."
    for bad in ms:                                                                       # one machine didn't answer
        out.append(W.stop_all_result({pi: {"ok": pi != bad} for pi in ms})["reply"])
    for pi in ms:
        out += [W.agent_result(pi, "stop", {"ok": True}, "")["reply"],                   # "hung-pi stopped."
                W.agent_result(pi, "stop", {"ok": False}, "")["reply"]]
    out += list(FIXED[:4])                                                               # Which FrED?, Sending. ...
    for pi in ms:
        out += [t.format(pi=pi) for t in PER_MACHINE]
        out += [W.agent_result(pi, "snapshot", {"ok": True}, "")["reply"],
                W.agent_result(pi, "checks", {"ok": True, "result": {}}, "")["reply"],  # "Checks on hung-pi: all fine."
                W.agent_state(pi, {"status": "offline"}, 0)[0],
                W.agent_state(pi, {}, 0)[0],                                             # "hung-pi has sent no data."
                W.agent_state(pi, {"status": "online", "age_s": 1, "telemetry": {}}, 0)[0],
                W.applied_words(VC.SETTINGS["fan_pct"], [(pi, "fan_pct", 0, 0)], {pi: {"ok": False}}, [pi], {},
                                False)]                                                  # "Sent to hung-pi, not confirmed."
        no_temp = W.thermistor(pi, {"status": "online", "telemetry": {"adc_note": "x"}}, 0)
        if no_temp:
            out.append(no_temp[0])
    out += list(FIXED[4:]) + [reply for _, reply in FIXED_NUMBERS]
    seen, replies = set(), []
    for r in out:
        r = W.speakable(r)
        if r and r not in seen:
            seen.add(r)
            replies.append(r)
    return replies


def common_phrases() -> list[str]:
    """Every phrase of common_replies(), each once, in the same order."""
    seen, phrases = set(), []
    for reply in common_replies():
        for p in split(reply):
            if p not in seen:
                seen.add(p)
                phrases.append(p)
    return phrases

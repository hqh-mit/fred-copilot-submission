"""A first look at a spoken question, while the person is still talking (Hung, 8 Dec 2026).

The kiosk page sends a sentence's sound in pieces as it is spoken (POST /api/voice/stream?peek=1). The small
recogniser writes it down without its command word list (fred-stt-stream, check=FREE). If that reads like a question
and a record matches, the cards go up as soon as the person stops; whisper's words, several seconds later, replace
them. The rough words are good enough to search with and nothing else: nothing here acts, speaks, is kept or switches
anything, a Stop never comes this way, and without the small recogniser there is simply no first look.
"""
from __future__ import annotations

from fleet.hub.voice_stream import SID_RE, VoskClient
from fleet.voice import asking as A

FREE = 3                 # stt_stream_server.py: a recogniser with no word list
TIMEOUT_S = 4.0          # a piece can wait behind the one before it: the recogniser only just keeps pace on host-pi


class FirstLook:
    def __init__(self, hands, client=None):
        self.h = hands
        self.client = client or VoskClient(timeout=TIMEOUT_S)

    def piece(self, me, sid, pcm: bytes, end: bool = False, cancel: bool = False) -> dict:
        """One piece of a sentence. {"ok": True} keep sending; "off": True stop; at the end, "ask" if there are
        cards to show."""
        if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
            return {"ok": False, "error": "Bad recording id."}
        h = self.h
        off = not h.is_screen(me) or not h.on() or h._doctor_open(me) or h.asking.listening() == "task"
        try:
            if off or cancel:
                self.client.drop(sid)
                return {"ok": True, "off": True}
            if pcm:
                self.client.feed(sid, bytes(pcm[:len(pcm) // 2 * 2]), check=FREE)
            if not end:
                return {"ok": True}
            heard = self.client.end(sid)
        except (OSError, ValueError):
            return {"ok": True, "off": True}
        ask = self._cards(heard)
        return {"ok": True, "ask": ask} if ask else {"ok": True}

    def _cards(self, heard: str) -> dict | None:
        opened = A.opening(heard)
        if opened:
            kind, text = opened
            if kind != "question":
                return None
        elif self.h.asking.listening() == "question" or A.guess(heard):
            text = heard
        else:
            return None
        if not text or A.bare_stop(text):
            return None
        found = self.h.asking.search(text)
        return {"kind": "question", "state": "cards", "question": text, "records": found} if found else None

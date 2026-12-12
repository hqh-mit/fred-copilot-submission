"""Question and task on host-pi's screen (Hung, 8 Dec 2026; voice_handsfree.py calls this).

- "question ...": record cards from the learning log (records.py). No model.
- "task ...": a 27B Advisor run (tier3.py), with the matching records. Its answer comes up and is read aloud; anything
  it proposes still waits for an operator's approval from a laptop (this screen can't approve).

"question" or "task" said on its own waits for the next sentence. Nothing here can switch or change a machine, and
nothing here switches the model: without the 27B loaded a task is not sent.
"""
from __future__ import annotations

from fleet.hub import lookup as L
from fleet.hub import records as R
from fleet.voice import asking as A

LISTEN_S = 30.0          # the sentence after a lone "question" or "task" must come this soon
LAST_S = 600.0           # "send it" gives the last question to the 27B for this long
ANSWER_MAX = 700         # characters of the model's answer on screen and aloud
NO = frozenset(("no", "cancel", "never mind", "nevermind"))


class Asking:
    def __init__(self, hands):
        self.h, self.v = hands, hands.v
        self.open = None                  # ("question" or "task", until): the next sentence belongs to it
        self.last = None                  # (the last question, until)
        self._index = (None, None)        # (the findings list it was built from, records.Index)

    def listening(self) -> str | None:
        return self.open[0] if self.open and self.v.hub.clock() < self.open[1] else None

    def reset(self):
        self.open = self.last = None

    def search(self, text: str) -> list:
        learn = getattr(self.v.hub, "learn", None)
        findings = learn.findings() if learn is not None else []
        if self._index[0] is not findings:
            self._index = (findings, R.Index(findings))
        return [R.card(f) for f in self._index[1].search(text)]

    def _reply(self, me, heard, title, reply, ask) -> dict:
        t = self.v._end(me, self.v._new(me, "voice", heard, kind="status"), summary=title, state="answered",
                        reply=reply)
        return {"ok": True, "turn": t["turn"], "ask": ask}

    def line(self, me, text, said, action):
        """(a finished reply, None), or (None, the words the command path should take instead)."""
        opened, waiting = A.opening(text), self.listening()
        if opened:
            kind, rest = opened
            if rest and A.bare_stop(rest):
                self.open = None
                return None, rest
        elif waiting:
            kind, rest = waiting, text.strip(" .,:;!")
            if A.bare_stop(rest) or action == "off":       # Stop and Off never wait behind a question
                self.open = None
                return None, text
            if said in NO:
                self.open = None
                return self._reply(me, text, "Cancelled", "Cancelled.", {"state": "closed"}), None
        else:
            return None, text
        self.h._keep()
        self.h._drop(me)
        self.open = None
        if not rest or rest.lower() in A.KINDS:
            self.open = (kind, self.v.hub.clock() + LISTEN_S)
            words = "Ask your question." if kind == "question" else "What's the task?"
            return self._reply(me, text, kind.title(), words, {"kind": kind, "state": "listening"}), None
        return (self.question(me, rest) if kind == "question" else self.send(me, rest)), None

    def guessed(self, me, text, action) -> dict | None:
        """A sentence that reads like a question, said without the word: cards if a record matches. Without one it
        says nothing (None: a status question goes on as before; anything that would change something is dropped)."""
        if not A.guess(text):
            return None
        if not self.search(text):
            return None if action in (None, "status") else {"ok": True, "ignored": True}
        self.h._keep()
        self.h._drop(me)
        out = self.question(me, text.strip(" .,:;!"))
        out["ask"]["unsaid"] = True                        # the screen says which word to start with
        return out

    def question(self, me, text) -> dict:
        found = self.search(text)
        self.last = (text, self.v.hub.clock() + LAST_S)
        words = f"{len(found)} record{'s' if len(found) != 1 else ''} on screen." if found else \
            "Nothing on record. Say send it to give it to the 27 B."
        self.v.hub._audit(me, "all", "voice_question", True, f"{len(found)} records: {text[:160]}")
        return self._reply(me, text, "Question", words,
                           {"kind": "question", "state": "cards", "question": text, "records": found})

    def send_last(self, me) -> dict | None:
        if not self.last or self.v.hub.clock() >= self.last[1]:
            return None
        return self.send(me, self.last[0])

    def send(self, me, text) -> dict:
        """Give a task to the 27B: an Advisor run that carries the matching records."""
        text = " ".join(str(text or "").split())[:400]
        hub, found = self.v.hub, self.search(text)
        ask = {"kind": "task", "question": text, "records": found}
        t3 = getattr(hub, "tier3", None)
        mode = L.mode_now(hub.models) if t3 is not None else None
        why = "The Advisor is not set up on this hub." if t3 is None else \
            "The 27 B is not answering: it is off, loading or busy." if mode is None else \
            "Needs the 27 B. Switch to it from a laptop, then say send it." if not L.full(mode) else None
        if why is None:
            r = t3.start(me, text, talk=[f"{c['id']}: {c['claim']} ({c['method']}, {c['date'][:10]})" for c in found])
            why = None if r.get("ok") else r.get("error") or "The Advisor could not start."
        if why:
            self.last = (text, hub.clock() + LAST_S)         # "send it" can try again
            return self._reply(me, text, "Task not sent", why, {**ask, "state": "failed", "error": why})
        self.last = None
        return self._reply(me, text, "Task", "Sent to the 27 B. This takes a while.",
                           {**ask, "state": "working", "run": r["id"]})

    def answer(self, me, run_id) -> dict:
        """A task's run has ended: the card and the words for the speaker."""
        t3 = getattr(self.v.hub, "tier3", None)
        run = next((r for r in t3.runs if r["id"] == run_id), None) if t3 is not None else None
        if run is None or run.get("talk") is None or run["status"] == "running":
            return {"ok": False, "error": "No answer yet."}
        ask = {"kind": "task", "question": run["note"], "run": run_id}
        if run["status"] != "done":
            why = str(run.get("error") or "No answer.")
            return self._reply(me, run["note"], "Task failed", f"The task failed. {why}",
                               {**ask, "state": "failed", "error": why})
        full = str((run.get("summary") or {}).get("diagnosis") or "").strip() or "The 27 B gave no answer in words."
        short = full if len(full) <= ANSWER_MAX else full[:ANSWER_MAX].rsplit(" ", 1)[0] + " …"
        n = len(run.get("items") or [])
        more = f" {n} suggestion{'s' if n != 1 else ''} to approve from a laptop." if n else ""
        minutes = round(((run.get("finished") or run["started"]) - run["started"]) / 60)
        return self._reply(me, run["note"], "Task answer", short + more,
                           {**ask, "state": "done", "answer": short, "suggestions": n, "minutes": minutes})

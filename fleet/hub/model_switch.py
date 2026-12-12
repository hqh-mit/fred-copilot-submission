"""Switching which model the four FrED Pis run (page: the model buttons on the Advisor tab).

The hub sends each Pi's agent one step at a time (fleet/agent/model_unit.py):
check everything -> turn models off -> turn the new one on (helpers first) -> wait until it answers. Nothing is changed unless every Pi passes the check. If a later step fails, the previous model is put back.
What the page calls "answering" comes from asking each Pi's model server its name, never from what was requested.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from fleet import common as C
from fleet import llm_modes as M

log = logging.getLogger("fred-hub")

LOAD_TIMEOUT_S = 1800.0   # how long a model may take to answer after starting before the switch is called failed
POLL_S = 5.0
PROBE_PERIOD_S = 10.0
ONLINE_S = 10.0           # an agent silent for longer than this counts as offline (same as the page's "Stale")
# How long a switch usually takes, in seconds, for the page's timer. 27B: 74-87 s in 12 controlled loads on the Pis
# (docs/learnings/L-347.md). Other modes have no measurement yet; each one learns from its own finished switches.
USUAL_S = {"27b": 85.0}


def probe_http(pi: str) -> str | None:
    """The mode the model server on this Pi says it is, or None (off, loading, or busy working: it can't answer)."""
    try:
        with urllib.request.urlopen(M.api_url(pi) + "/models", timeout=3) as r:
            data = json.loads(r.read())
        return M.mode_of(data["data"][0]["id"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


class _Failed(Exception):
    pass


class ModelSwitch:
    def __init__(self, hub, probe=probe_http, clock=None, sleep=time.sleep, load_timeout_s=LOAD_TIMEOUT_S):
        self.hub, self.probe, self.sleep, self.load_timeout_s = hub, probe, sleep, load_timeout_s
        self.clock = clock or hub.clock
        self.lock = threading.Lock()
        self.answers: dict[str, str | None] = {p: None for p in M.LLM_PIS}
        self.job: dict | None = None
        self.error: str | None = None
        with hub.db_lock:
            row = hub.db.execute("SELECT v FROM meta WHERE k='llm_mode'").fetchone()
        self.chosen: str | None = row[0] if row and row[0] in M.MODES else None
        self.took: dict[str, float] = {}          # mode -> seconds its last finished switch took
        with hub.db_lock:
            row = hub.db.execute("SELECT v FROM meta WHERE k='llm_took'").fetchone()
        try:
            self.took = {m: float(s) for m, s in json.loads(row[0]).items() if m in M.MODES} if row else {}
        except (ValueError, TypeError, AttributeError):
            self.took = {}

    # ------------------------------------------------------------- what is running
    def refresh(self) -> None:
        advisor = self.hub.tier3
        if advisor is not None and advisor.busy():     # a working server can't answer: keep the last picture
            return
        with ThreadPoolExecutor(len(M.LLM_PIS)) as ex:
            got = dict(zip(M.LLM_PIS, ex.map(self.probe, M.LLM_PIS)))
        with self.lock:
            self.answers = got

    def start_watching(self) -> None:
        def loop():
            while True:
                try:
                    self.refresh()
                except Exception:  # noqa: BLE001  a bad probe must not end the watching
                    log.exception("model probe failed")
                time.sleep(PROBE_PERIOD_S)
        threading.Thread(target=loop, name="model-watch", daemon=True).start()

    def answering(self) -> str | None:
        with self.lock:
            return next((m.id for m in M.MODES.values() if any(self.answers[p] == m.id for p in m.roots)), None)

    def name(self) -> str:
        """The label of the model on the Pis now ("27B", "4B ×1", ...). Before any switch they run 27B."""
        return M.MODES[self.answering() or self.chosen or "27b"].label

    def view(self, me: dict) -> dict:
        now_on = self.answering()
        with self.lock:
            return {"modes": [{"id": m.id, "label": m.label, "hint": m.hint} for m in M.MODES.values() if m.offered],
                    "answering": now_on, "chosen": self.chosen,
                    "copies": sum(1 for v in self.answers.values() if v == now_on) if now_on else 0,
                    "job": self._job_view(), "error": self.error,
                    "can": me["role"] in C.OPS}

    def _job_view(self) -> dict | None:
        """The switch under way, with how long it usually takes (None if never measured). Call with self.lock held."""
        if not self.job:
            return None
        mode = self.job["mode"]
        return {**self.job, "usual_s": self.took.get(mode) or USUAL_S.get(mode)}

    # ------------------------------------------------------------- switching
    def why_not(self, me: dict, mode: str) -> str | None:
        """Why a switch to this mode may not start now, in plain words. None if it may."""
        if me["role"] not in C.OPS:
            return f"Your role ({me['role']}) may not change the model."
        if mode not in M.MODES:
            return "Unknown model."
        if not M.MODES[mode].offered:
            return f"{M.MODES[mode].label} is turned off for now."
        if self.hub.tier3 is not None and self.hub.tier3.busy():
            return "The advisor is answering a question. Wait for it."
        pis = set(M.LLM_PIS)
        queue = self.hub.queue.view(me)
        for j in list(queue.get("running") or []) + list(queue.get("waiting") or []):
            if pis & set(j.get("pis") or []):
                return f"A test is using the Pis: {j.get('name')}."
        now = self.clock()
        with self.hub.lock:
            for p in M.LLM_PIS:
                s = self.hub.pis[p]
                if s["online"] is False or s["last_seen"] is None or now - s["last_seen"] > ONLINE_S:
                    return f"{p} is offline."
        mode_up = self.answering()
        full = all(self.answers[p] == mode for p in M.MODES[mode].roots)
        if mode_up == mode and full:
            return f"{M.MODES[mode].label} is already running."
        return None

    def start(self, me: dict, mode: str, wait: bool = False) -> dict:
        self.refresh()
        reason = self.why_not(me, mode)
        if reason:
            return {"ok": False, "error": reason}
        previous = self.answering() or self.chosen
        with self.lock:
            if self.job:
                return {"ok": False, "error": "A switch is already under way."}
            self.job = {"mode": mode, "step": "Checking", "by": me["user"], "started": self.clock()}
            self.error = None
        self.hub._audit(me, None, "model", True, f"switch to {mode}" + (f" from {previous}" if previous else ""))
        t = threading.Thread(target=self._run, args=(me, mode, previous), name="model-switch", daemon=True)
        t.start()
        if wait:
            t.join()
        return {"ok": True, "mode": mode}

    def _run(self, me: dict, mode: str, previous: str | None) -> None:
        label = M.MODES[mode].label
        error = None
        try:
            self._step(me, M.LLM_PIS, "check", mode)                 # nothing has changed yet
            try:
                self._bring_up(me, mode)
            except _Failed as e:
                error = f"{label} did not start. {e}"
                if previous and previous != mode:
                    try:
                        self._bring_up(me, previous)
                        error += f" Back on {M.MODES[previous].label}."
                    except _Failed as again:
                        error += f" Putting {M.MODES[previous].label} back also failed. {again}"
        except _Failed as e:
            error = f"Nothing was changed. {e}"
        except Exception as e:  # noqa: BLE001  the page must never be left saying "switching" forever
            log.exception("model switch failed")
            error = f"The switch broke off: {e}"
        with self.lock:
            started = (self.job or {}).get("started")
            self.job, self.error = None, error
        if error is None and started is not None:
            self._remember(mode, self.clock() - started)
        self.hub._audit(me, None, "model", error is None, error or f"{label} is answering")

    def _remember(self, mode: str, seconds: float) -> None:
        """Keep how long this mode took, so the page's timer fills toward the real figure next time."""
        self.took[mode] = round(seconds, 1)
        with self.hub.db_lock:
            self.hub.db.execute("INSERT OR REPLACE INTO meta VALUES ('llm_took', ?)", (json.dumps(self.took),))
            self.hub.db.commit()

    def _bring_up(self, me: dict, mode: str) -> None:
        roots = M.MODES[mode].roots
        helpers = tuple(p for p in M.LLM_PIS if p not in roots)
        self._say("Stopping")
        self._step(me, M.LLM_PIS, "stop", mode)
        with self.lock:
            self.answers = {p: None for p in M.LLM_PIS}
        self._say("Starting")
        if helpers:
            self._step(me, helpers, "start", mode)
        self._step(me, roots, "start", mode)
        self._say("Loading")
        end = self.clock() + self.load_timeout_s
        waiting = list(roots)
        while True:
            for p in list(waiting):
                if self.probe(p) == mode:
                    waiting.remove(p)
                    with self.lock:
                        self.answers[p] = mode
            with self.lock:
                if self.job:     # the page shows "2 of 4 ready" next to its timer
                    self.job["ready"], self.job["of"] = len(roots) - len(waiting), len(roots)
            if not waiting:
                break
            if self.clock() >= end:
                raise _Failed(f"No answer from {', '.join(waiting)}.")
            self.sleep(POLL_S)
        self._choose(mode)

    def _step(self, me: dict, pis, step: str, mode: str) -> None:
        with ThreadPoolExecutor(len(pis)) as ex:
            got = ex.map(lambda p: self.hub.act(me, p, "llm_model", {"step": step, "mode": mode}), pis)
            bad = [f"{p}: {r.get('error') or 'refused'}" for p, r in zip(pis, got) if not r.get("ok")]
        if bad:
            raise _Failed("; ".join(bad))

    def _say(self, step: str) -> None:
        with self.lock:
            if self.job:
                self.job["step"] = step

    def _choose(self, mode: str) -> None:
        self.chosen = mode
        with self.hub.db_lock:
            self.hub.db.execute("INSERT OR REPLACE INTO meta VALUES ('llm_mode', ?)", (mode,))
            self.hub.db.commit()

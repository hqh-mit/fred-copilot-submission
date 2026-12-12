"""Blind paper trials: can the 27B tell a spool with paper in its gearbox from one without?

host-pi picks the order (PER_KIND with paper, PER_KIND without, shuffled) and tells the person what to set up.
Two normal recordings come first and are the reference for every trial. The model is asked about each trial on
its own, is never told the truth, and the plain threshold (spool_tools.threshold) judges the same numbers.
Recording needs a person at the FrED; asking the model does not, so it can run afterwards with the motor off.
"""
from __future__ import annotations

import csv
import json
import logging
import random
import threading
import time

from fleet import common as C
from fleet.hub import spool_tools as T

log = logging.getLogger("fred-hub.trials")

PER_KIND = 6
NORMALS = 2
BUSY_WAIT_S = 5.0
CSV_COLUMNS = ["trial", "paper", "recorded_utc", "median_ma", "normal_ma", "threshold_says", "model_says",
               "model_cause", "tools_asked", "model_s", "file"]


def _says(v) -> str:
    return "" if v is None else "fault" if v else "normal"


class Trials:
    def __init__(self, card, shuffle=random.SystemRandom().shuffle):
        self.card, self.hub, self.shuffle = card, card.hub, shuffle
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop = threading.Event()
        self.problem: str | None = None
        self.state: dict | None = None
        if card.folder and (card.folder / "trials.json").is_file():
            try:
                self.state = json.loads((card.folder / "trials.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.warning("could not read the trials state")

    def _save(self) -> None:
        """state.json for a restart, and a table of this session for the report. Call with the lock held."""
        s, folder = self.state, self.card.folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "trials.json").write_text(json.dumps(s), encoding="utf-8")
        ref = [n["stats"]["ma_med"] for n in s["normals"]]
        with open(folder / f"trials_{s['session']}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if self.card.simulated:
                w.writerow(["# SIMULATED numbers, not a real machine"])
            w.writerow(CSV_COLUMNS)
            for t in s["trials"]:
                m = t["model"] or {}
                answered = "" if not t["model"] else _says(m["anomaly"]) or "no answer"
                w.writerow([t["n"], "yes" if t["paper"] else "no",
                            time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t["ts"])), t["stats"]["ma_med"],
                            round(sum(ref) / len(ref), 1) if ref else "", _says(t["differs"]), answered,
                            m.get("cause", ""), " ".join(m.get("tools", [])), m.get("secs", ""), t["file"]])

    # --- the person's presses
    def act(self, me: dict, what: str, pi: str = "") -> dict:
        if not self.card._may(me):
            return {"ok": False, "error": f"Your role ({me['role']}) may not run trials."}
        if self.card.folder is None:
            return {"ok": False, "error": "This hub keeps no recordings."}
        if what == "new":
            return self._new(me, pi)
        if self.state is None:
            return {"ok": False, "error": "Start a new test first."}
        if what == "record":
            return self._record(me)
        if what == "redo":
            return self._redo(me)
        if what == "ask":
            return self.ask(me)
        if what == "quit":
            self.stop.set()
            return {"ok": True}
        return {"ok": False, "error": "Unknown step."}

    def _asking(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def _new(self, me: dict, pi: str) -> dict:
        if pi not in C.FRED_MACHINES:
            return {"ok": False, "error": "Unknown machine."}
        if self._asking():
            return {"ok": False, "error": "Stop asking the model first."}
        plan = [True] * PER_KIND + [False] * PER_KIND
        self.shuffle(plan)
        with self.lock:
            self.state = {"session": time.strftime("%Y%m%d_%H%M%S", time.gmtime(self.hub.clock())), "pi": pi,
                          "plan": plan, "normals": [], "trials": [], "redone": 0}
            self.problem = None
            self._save()
        self.card._evidence("trials_new", {"pi": pi, "by": me["user"], "session": self.state["session"],
                                           "plan": plan})
        return {"ok": True}

    def _record(self, me: dict) -> dict:
        s = self.state
        pi, n = s["pi"], len(s["trials"])
        reference = len(s["normals"]) < NORMALS
        if not reference and n >= len(s["plan"]):
            return {"ok": False, "error": "All trials are recorded."}
        name = f"ref{len(s['normals']) + 1}" if reference else f"trial{n + 1:02d}"
        rec, why = self.card.take(pi, name, s["normals"][0]["stats"]["duty"] if s["normals"] else None)
        if rec is None:
            return {"ok": False, "error": why}
        with self.lock:
            if reference:
                s["normals"].append(rec)
            else:
                named = [(f"normal {i + 1}", r["stats"]) for i, r in enumerate(s["normals"])]
                s["trials"].append({**rec, "n": n + 1, "paper": s["plan"][n],
                                    "differs": T.threshold(named, rec["stats"]), "model": None})
            self._save()
        self.card._evidence("trial_recording", {"pi": pi, "session": s["session"], "name": name, "by": me["user"],
                                                "stats": rec["stats"]})
        self.hub._audit(me, pi, "card_record", True, f"{name}: {rec['stats']['ma_med']:g} mA")
        return {"ok": True}

    def _redo(self, me: dict) -> dict:
        """Drop the last recording (wrong set-up). Its file stays and the count of redos is shown."""
        if self._asking():
            return {"ok": False, "error": "Stop asking the model first."}
        with self.lock:
            s = self.state
            gone = s["trials"].pop() if s["trials"] else s["normals"].pop() if s["normals"] else None
            if gone is None:
                return {"ok": False, "error": "Nothing recorded yet."}
            s["redone"] += 1
            self._save()
        self.card._evidence("trial_redo", {"session": s["session"], "by": me["user"], "file": gone["file"]})
        return {"ok": True}

    # --- asking the model about what was recorded
    def card_for(self, trial: dict) -> dict:
        s = self.state
        named = [(f"normal {i + 1}", r) for i, r in enumerate(s["normals"])]
        text = T.card_text(s["pi"], [(k, r["stats"]) for k, r in named], trial["stats"], self.card.simulated)
        return {"pi": s["pi"], "trial": trial["n"], "simulated": self.card.simulated, "text": text,
                "series": [*[[k, r["ma"]] for k, r in named], ["now", trial["ma"]]]}

    def ask(self, me: dict, wait: bool = False) -> dict:
        if not self.hub.tier3:
            return {"ok": False, "error": "No model on this hub."}
        if self._asking():
            return {"ok": False, "error": "Already asking."}
        if not any(t["model"] is None for t in self.state["trials"]):
            return {"ok": False, "error": "No trial is waiting for an answer."}
        self.stop.clear()
        self.problem = None
        self.thread = threading.Thread(target=self._ask_all, args=(me, self.state), daemon=True, name="trials")
        self.thread.start()
        if wait:
            self.thread.join()
        return {"ok": True}

    def _ask_all(self, me: dict, s: dict) -> None:
        t3 = self.hub.tier3
        while not self.stop.is_set() and s is self.state:
            with self.lock:
                trial = next((t for t in s["trials"] if t["model"] is None), None)
            if trial is None:
                return
            if t3.busy():                       # someone else's question: wait for it
                self.stop.wait(BUSY_WAIT_S)
                continue
            card = self.card_for(trial)
            self.card._evidence("card", {"pi": s["pi"], "session": s["session"], "trial": trial["n"],
                                         "by": me["user"], "system": self.card.system, "card": card["text"]})
            got = t3.start(me, f"Paper test trial {trial['n']}", card=card, wait=True)
            if not got["ok"]:
                self.problem = got["error"]
                return
            run = next(r for r in t3.runs if r["id"] == got["id"])
            if run["status"] != "done" and "readable JSON" not in (run["error"] or ""):
                self.problem = run["error"]     # the model was not reached: ask this one again later
                return
            summary = run["summary"] or {}
            answer = {"anomaly": summary.get("anomaly"), "cause": summary.get("cause", ""),
                      "tools": summary.get("tools") or T.used(run["prompt"] or []), "run": run["id"],
                      "secs": round((run["model_end"] or run["started"]) - run["started"]),
                      "reply": (run["raw"] or "")[:400]}
            with self.lock:
                trial["model"] = answer
                self._save()
            self.card._evidence("trial_answer", {"session": s["session"], "trial": trial["n"],
                                                 "paper": trial["paper"], **answer})

    # --- page data
    def view(self) -> dict:
        with self.lock:
            s = self.state
            if s is None:
                return {"session": None, "asking": False}
            done = s["trials"]
            rows = [{"n": t["n"], "paper": t["paper"], "ma": t["stats"]["ma_med"], "differs": t["differs"],
                     "model": t["model"] and {k: t["model"][k] for k in ("anomaly", "cause", "tools", "secs")}}
                    for t in done]
            nxt = None
            if len(s["normals"]) < NORMALS:
                nxt = {"normal": len(s["normals"]) + 1, "of": NORMALS, "paper": False}
            elif len(done) < len(s["plan"]):
                nxt = {"trial": len(done) + 1, "of": len(s["plan"]), "paper": s["plan"][len(done)]}
            return {"session": s["session"], "pi": s["pi"], "next": nxt, "redone": s["redone"], "rows": rows,
                    "normals": [n["stats"]["ma_med"] for n in s["normals"]], "asking": self._asking(),
                    "waiting": sum(t["model"] is None for t in done), "problem": self.problem,
                    "score": {"threshold": score(done, lambda t: t["differs"]),
                              "model": score([t for t in done if t["model"]], lambda t: t["model"]["anomaly"])}}


def score(trials: list, says) -> dict:
    paper = [t for t in trials if t["paper"]]
    clean = [t for t in trials if not t["paper"]]
    return {"caught": sum(says(t) is True for t in paper), "paper": len(paper),
            "false_alarms": sum(says(t) is True for t in clean), "clean": len(clean),
            "no_answer": sum(says(t) is None for t in trials)}

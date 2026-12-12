"""Pi test queue: who is using which Pi, and who is next (docs/design-memos/test-queue/SPEC.md).

The hub only keeps the list. It never runs a test, never logs in to a Pi and never touches hardware.
A runner (fleet/queue/fred_queue.py) joins, beats while it waits and runs, and reports its exit.
Starting happens in tick(), which runs inside every call below; there is no background thread.

Every method returns a dict with "ok". Errors also carry "error" (plain words) and "http" (400 or 403),
which the hub turns into the HTTP status code. The job's key is only ever returned by join().
"""
from __future__ import annotations

import hmac
import json
import secrets
import threading
import time

from fleet import common as C

WAIT_LOST_S = 60          # a waiting job with no beat for this long ends as "lost"
RUN_LOST_S = 180          # a running job with no beat for this long ends as "lost" and frees its Pis
KEEP_S = 30 * 86400       # finished jobs are kept 30 days
RECENT_S = 12 * 3600      # view()["recent"]: finished jobs of the last 12 h, for the timeline
MAX_WAITING = 50
NAME_MAX = 80
TEXT_MAX = 400
BUSY_LOAD1 = 2.0          # 1-minute load at or above this on a Pi with no running job: "Busy, not queued"
PREV_N = 3
PRUNE_EVERY_S = 3600.0
MANAGERS = ("operator", "admin")
NEEDS = ("llm", *C.FLEET)
FINAL = ("done", "failed", "stopped", "lost", "cancelled")
TEXT_FIELDS = ("by", "host", "cmd", "log", "restore", "progress")

COLS = ("id", "job_key", "name", "needs", "pis", "by_label", "user", "login", "host", "cmd", "log", "restore",
        "progress", "note", "status", "seq", "queued_ts", "start_ts", "end_ts", "beat_ts", "exit_code",
        "stop_requested", "stopped_by", "restored")
_FINAL_SQL = "(" + ",".join(f"'{s}'" for s in FINAL) + ")"


def _err(msg: str, http: int = 400) -> dict:
    return {"ok": False, "error": msg, "http": http}


def _text(v, limit: int = TEXT_MAX):
    """None stays None; text is cut to `limit`; anything else is refused (returns False)."""
    if v is None:
        return None
    if not isinstance(v, str):
        return False
    return v[:limit] or None


class TestQueue:
    __test__ = False      # not a test case, despite the name

    def __init__(self, db, db_lock, clock=time.time, pis_load=None, audit=None):
        """db, db_lock: the hub's sqlite connection and its lock. pis_load() -> {pi: load1 or None}.
        audit(me, pi, action, ok, detail), optional: same shape as Hub._audit, for Stop/cancel/first/pause."""
        self.db, self.db_lock, self.clock = db, db_lock, clock
        self.pis_load = pis_load or (lambda: {})
        self.audit = audit
        self.lock = threading.RLock()
        self._last_prune = None
        with self.db_lock:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS queue_jobs(
                    id TEXT PRIMARY KEY, job_key TEXT NOT NULL, name TEXT, needs TEXT, pis TEXT, by_label TEXT,
                    user TEXT, login TEXT, host TEXT, cmd TEXT, log TEXT, restore TEXT, progress TEXT, note TEXT,
                    status TEXT, seq REAL, queued_ts REAL, start_ts REAL, end_ts REAL, beat_ts REAL,
                    exit_code INTEGER, stop_requested INTEGER DEFAULT 0, stopped_by TEXT, restored INTEGER);
                CREATE INDEX IF NOT EXISTS queue_jobs_status ON queue_jobs(status, end_ts);
                CREATE TABLE IF NOT EXISTS queue_state(k TEXT PRIMARY KEY, v TEXT);
            """)
            self.db.commit()

    # ------------------------------------------------------------ storage
    def _q(self, sql: str, args=()) -> list:
        with self.db_lock:
            return self.db.execute(sql, args).fetchall()

    def _w(self, sql: str, args=()) -> None:
        with self.db_lock:
            self.db.execute(sql, args)
            self.db.commit()

    def _jobs(self, where: str, args=(), order: str = "") -> list[dict]:
        out = []
        for r in self._q(f"SELECT {','.join(COLS)} FROM queue_jobs WHERE {where} {order}", args):
            j = dict(zip(COLS, r))
            j["needs"], j["pis"] = json.loads(j["needs"]), json.loads(j["pis"])
            out.append(j)
        return out

    def _job(self, jid: str) -> dict | None:
        js = self._jobs("id=?", (jid,))
        return js[0] if js else None

    def _set(self, jid: str, **fields) -> None:
        sets = ",".join(f"{k}=?" for k in fields)
        self._w(f"UPDATE queue_jobs SET {sets} WHERE id=?", (*fields.values(), jid))

    def _state(self, k: str):
        r = self._q("SELECT v FROM queue_state WHERE k=?", (k,))
        return json.loads(r[0][0]) if r else None

    def _set_state(self, k: str, v) -> None:
        self._w("INSERT OR REPLACE INTO queue_state(k, v) VALUES (?,?)", (k, json.dumps(v)))

    def _dirty(self) -> dict:
        v = self._state("dirty_pis")
        return v if isinstance(v, dict) else {}

    def _audit(self, me: dict, job: dict, action: str, detail: str) -> None:
        if self.audit:
            self.audit(me, ",".join(job["needs"]) if job else None, action, True, detail)

    # ------------------------------------------------------------ rules
    def tick(self) -> None:
        with self.lock:
            self._tick(self.clock())

    def _tick(self, now: float) -> None:
        self._w("UPDATE queue_jobs SET status='lost', end_ts=? WHERE status='waiting' AND beat_ts < ?",
                (now, now - WAIT_LOST_S))
        self._w("UPDATE queue_jobs SET status='lost', end_ts=? WHERE status='running' AND beat_ts < ?",
                (now, now - RUN_LOST_S))
        if not self._state("paused"):
            held = set().union(*(j["pis"] for j in self._jobs("status='running'")))
            dirty = set(self._dirty())
            wanted: set = set()
            for j in self._jobs("status='waiting'", order="ORDER BY seq"):
                p = set(j["pis"])
                if p & held or p & dirty or p & wanted:
                    wanted |= p          # no overtaking: later jobs can't take Pis this one waits for
                else:
                    self._set(j["id"], status="running", start_ts=now)
                    held |= p
        if self._last_prune is None or now - self._last_prune >= PRUNE_EVERY_S:
            self._last_prune = now
            self._w(f"DELETE FROM queue_jobs WHERE status IN {_FINAL_SQL} AND end_ts < ?", (now - KEEP_S,))

    def _places(self) -> tuple[list, list, dict]:
        """Running jobs, waiting jobs in order, and {waiting id: (pos, waiting_for names)}."""
        running = self._jobs("status='running'", order="ORDER BY start_ts")
        waiting = self._jobs("status='waiting'", order="ORDER BY seq")
        dirty = self._dirty()
        info = {}
        for i, j in enumerate(waiting):
            p = set(j["pis"])
            names = [o["name"] for o in running + waiting[:i] if p & set(o["pis"])]
            bad = [pi for pi in j["pis"] if pi in dirty]
            if bad:
                names.append("dirty Pi: " + ", ".join(bad))
            info[j["id"]] = (i + 1, list(dict.fromkeys(names)))
        return running, waiting, info

    def _held(self) -> set:
        return set().union(*(j["pis"] for j in self._jobs("status='running'")))

    def _prev_fn(self):
        """job -> durations (s) of the last PREV_N other done/failed jobs with the same name, newest first."""
        by_name: dict[str, list] = {}
        for jid, name, took in self._q("SELECT id, name, end_ts - start_ts FROM queue_jobs WHERE status IN "
                                       "('done','failed') AND start_ts IS NOT NULL AND end_ts IS NOT NULL "
                                       "ORDER BY end_ts DESC"):
            by_name.setdefault(name, []).append((jid, round(took, 1)))
        return lambda j: [t for jid, t in by_name.get(j["name"], []) if jid != j["id"]][:PREV_N]

    @staticmethod
    def _public(j: dict, info: dict, prev) -> dict:
        pos, waiting_for = info.get(j["id"], (None, []))
        return {"id": j["id"], "name": j["name"], "needs": j["needs"], "pis": j["pis"], "by": j["by_label"],
                "user": j["user"], "host": j["host"], "cmd": j["cmd"], "log": j["log"], "status": j["status"],
                "pos": pos, "queued_ts": j["queued_ts"], "start_ts": j["start_ts"], "end_ts": j["end_ts"],
                "beat_ts": j["beat_ts"], "exit_code": j["exit_code"], "stop_requested": bool(j["stop_requested"]),
                "stopped_by": j["stopped_by"], "restore": j["restore"],
                "restored": None if j["restored"] is None else bool(j["restored"]),
                "progress": j["progress"], "note": j["note"], "waiting_for": waiting_for, "prev_took_s": prev(j)}

    def _find(self, body) -> tuple[dict | None, dict | None]:
        if not isinstance(body, dict):
            return None, _err("Send a JSON object.")
        jid = body.get("id")
        if not isinstance(jid, str) or not jid:
            return None, _err("Say which job (id).")
        job = self._job(jid)
        if job is None:
            return None, _err("No job with that id. Finished jobs are cleared after 30 days.")
        return job, None

    @staticmethod
    def _key_ok(job: dict, body: dict) -> bool:
        k = body.get("key")
        return isinstance(k, str) and hmac.compare_digest(k.encode(), job["job_key"].encode())

    def _answer(self, jid: str) -> dict:
        job = self._job(jid)
        _, _, info = self._places()
        pos, waiting_for = info.get(jid, (None, []))
        return {"ok": True, "status": job["status"], "stop": bool(job["stop_requested"]), "pos": pos,
                "waiting_for": waiting_for}

    # ------------------------------------------------------------ runner calls
    def join(self, me: dict, body) -> dict:
        if me.get("role") == "kiosk":
            return _err("The touchscreen can't add jobs to the queue.", 403)
        if not isinstance(body, dict):
            return _err("Send a JSON object.")
        name = body.get("name")
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= NAME_MAX:
            return _err(f"Give the job a name of 1 to {NAME_MAX} characters.")
        needs = body.get("needs")
        if isinstance(needs, str):
            needs = needs.split(",")
        if not isinstance(needs, list) or not needs:
            return _err("Say which Pis the job needs: llm and/or Pi names.")
        clean = []
        for n in needs:
            w = n.strip().lower() if isinstance(n, str) else None
            if w not in NEEDS:
                return _err(f"Unknown need: {str(n)[:40]}. Use llm or a Pi name ({', '.join(C.FLEET)}).")
            clean.append(w)
        needs = list(dict.fromkeys(clean))
        pis = [p for p in C.FLEET if p in needs or ("llm" in needs and p in C.FRED_MACHINES)]
        texts = {}
        for f in TEXT_FIELDS:
            v = _text(body.get(f))
            if v is False:
                return _err(f"{f} must be text.")
            texts[f] = v
        with self.lock:
            now = self.clock()
            self._tick(now)
            if self._q("SELECT COUNT(*) FROM queue_jobs WHERE status='waiting'")[0][0] >= MAX_WAITING:
                return _err(f"The queue is full ({MAX_WAITING} waiting). Try again later.")
            jid = secrets.token_hex(4)
            while self._job(jid) is not None:
                jid = secrets.token_hex(4)
            key = secrets.token_hex(16)
            seq = self._q("SELECT COALESCE(MAX(seq), 0) + 1 FROM queue_jobs WHERE status='waiting'")[0][0]
            row = {"id": jid, "job_key": key, "name": name, "needs": json.dumps(needs), "pis": json.dumps(pis),
                   "by_label": texts["by"], "user": me.get("user"), "login": me.get("login"),
                   "host": texts["host"], "cmd": texts["cmd"], "log": texts["log"], "restore": texts["restore"],
                   "progress": texts["progress"], "note": None, "status": "waiting", "seq": seq,
                   "queued_ts": now, "start_ts": None, "end_ts": None, "beat_ts": now, "exit_code": None,
                   "stop_requested": 0, "stopped_by": None, "restored": None}
            self._w(f"INSERT INTO queue_jobs({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                    tuple(row.values()))
            self._tick(now)
            a = self._answer(jid)
            return {"ok": True, "id": jid, "key": key, "status": a["status"], "pos": a["pos"],
                    "waiting_for": a["waiting_for"]}

    def beat(self, me: dict, body) -> dict:
        if me.get("role") == "kiosk":
            return _err("The touchscreen can't report for a job.", 403)
        with self.lock:
            job, e = self._find(body)
            if e:
                return e
            if not self._key_ok(job, body):
                return _err("Wrong key for that job.", 403)
            now = self.clock()
            fields = {}
            prog = _text(body.get("progress"))
            if isinstance(prog, str):
                fields["progress"] = prog
            if job["status"] in ("waiting", "running"):
                fields["beat_ts"] = now      # before tick(), so a late beat still counts
            if fields:
                self._set(job["id"], **fields)
            self._tick(now)
            if job["status"] == "lost" and job["start_ts"] is not None and not set(job["pis"]) & self._held():
                self._set(job["id"], status="running", end_ts=None, beat_ts=now)    # a network blip: back
            return self._answer(job["id"])

    def finish(self, me: dict, body) -> dict:
        if me.get("role") == "kiosk":
            return _err("The touchscreen can't report for a job.", 403)
        with self.lock:
            job, e = self._find(body)
            if e:
                return e
            if not self._key_ok(job, body):
                return _err("Wrong key for that job.", 403)
            code = body.get("exit_code")
            if isinstance(code, bool) or not isinstance(code, int):
                return _err("exit_code must be a whole number.")
            restored = body.get("restored")
            restored = None if not isinstance(restored, bool) else int(restored)
            note = _text(body.get("note"))
            note = note if isinstance(note, str) else None
            raw_dirty = body.get("dirty_pis")
            dirty_pis = [p for p in raw_dirty if isinstance(p, str) and p in job["pis"]] if isinstance(raw_dirty, list) else []
            now = self.clock()
            st = job["status"]
            if st == "waiting":
                return _err("That job hasn't started yet. Cancel it instead.")
            if st == "lost" and job["start_ts"] is not None and not set(job["pis"]) & self._held():
                st = "running"           # lost, but nobody took its Pis: finish it as if it never went away
            if st == "running":
                stop = bool(job["stop_requested"]) or body.get("stopped") is True
                status = "stopped" if stop else ("done" if code == 0 else "failed")
                self._set(job["id"], status=status, exit_code=code, end_ts=now, beat_ts=now, restored=restored,
                          note=note, stop_requested=int(stop),
                          stopped_by=job["stopped_by"] or (self._runner(job) if stop else None))
                if dirty_pis:
                    dirty = dict(self._dirty())
                    for p in dirty_pis:
                        dirty[p] = {"job_id": job["id"], "job_name": job["name"], "reason": note, "ts": now}
                    self._set_state("dirty_pis", dirty)
                    self._audit(me, job, "queue_dirty", f"{', '.join(dirty_pis)}: {note or 'not restored'}")
            elif st == "lost" and job["start_ts"] is not None:
                # Its Pis were given to another job: keep "lost", but record how it really ended.
                self._set(job["id"], exit_code=code, end_ts=now, restored=restored, note=note)
            # Any other state: already finished (a repeated finish), nothing to change.
            self._tick(now)
            return {"ok": True, "status": self._job(job["id"])["status"]}

    @staticmethod
    def _runner(job: dict) -> str:
        return job["by_label"] or job["user"] or "runner"

    # ------------------------------------------------------------ people
    def cancel(self, me: dict, body) -> dict:
        """Waiting: cancelled. Running: stop requested (the runner stops it and reports; final state "stopped")."""
        with self.lock:
            job, e = self._find(body)
            if e:
                return e
            holder = self._key_ok(job, body)
            if not holder and me.get("role") not in MANAGERS:
                if body.get("key") is not None:
                    return _err("Wrong key for that job.", 403)
                return _err("Only the person who started this job, or an operator, can stop it.", 403)
            who = self._runner(job) if holder else me.get("user")
            now = self.clock()
            self._tick(now)
            job = self._job(job["id"])
            if job["status"] == "waiting":
                self._set(job["id"], status="cancelled", end_ts=now, stopped_by=who)
                self._audit(me, job, "queue_cancel", f"{job['name']} ({job['id']})")
                self._tick(now)
                return {"ok": True, "status": "cancelled", "stop": False}
            if job["status"] == "running":
                if not job["stop_requested"]:
                    self._set(job["id"], stop_requested=1, stopped_by=who)
                    self._audit(me, job, "queue_stop", f"{job['name']} ({job['id']})")
                return {"ok": True, "status": "running", "stop": True}
            return _err("That job isn't waiting or running any more.")

    def first(self, me: dict, body) -> dict:
        if me.get("role") not in MANAGERS:
            return _err("Only an operator or admin can move a job.", 403)
        with self.lock:
            job, e = self._find(body)
            if e:
                return e
            now = self.clock()
            self._tick(now)
            if self._job(job["id"])["status"] != "waiting":
                return _err("That job isn't waiting any more.")
            low = self._q("SELECT MIN(seq) FROM queue_jobs WHERE status='waiting'")[0][0]
            self._set(job["id"], seq=low - 1)
            self._audit(me, job, "queue_first", f"{job['name']} ({job['id']})")
            self._tick(now)
            return {"ok": True}

    def pause(self, me: dict, body) -> dict:
        if me.get("role") not in MANAGERS:
            return _err("Only an operator or admin can pause the queue.", 403)
        on = body.get("on") if isinstance(body, dict) else None
        if not isinstance(on, bool):
            return _err("Say on: true or false.")
        with self.lock:
            self._set_state("paused", on)
            self._set_state("paused_by", me.get("user") if on else None)
            if not on:
                self._set_state("dirty_pis", {})
            self._audit(me, None, "queue_pause" if on else "queue_resume", "")
            self._tick(self.clock())
            return {"ok": True, "paused": on}

    # ------------------------------------------------------------ views
    def history(self, days) -> dict:
        try:
            d = float(days)
        except (TypeError, ValueError):
            d = 7.0
        d = 7.0 if d != d else max(0.0, min(d, 30.0))
        with self.lock:
            now = self.clock()
            self._tick(now)
            jobs = self._jobs(f"status IN {_FINAL_SQL} AND end_ts >= ?", (now - d * 86400,),
                              "ORDER BY end_ts DESC, rowid DESC")
            prev = self._prev_fn()
            return {"ok": True, "jobs": [self._public(j, {}, prev) for j in jobs]}

    def view(self, me: dict) -> dict:
        """The "queue" object of /api/state. Calls pis_load() outside the queue's lock."""
        with self.lock:
            now = self.clock()
            self._tick(now)
            running, waiting, info = self._places()
            recent = self._jobs(f"status IN {_FINAL_SQL} AND end_ts >= ?", (now - RECENT_S,),
                                "ORDER BY end_ts DESC, rowid DESC")
            prev = self._prev_fn()
            held = set().union(*(j["pis"] for j in running))
            out = {"ok": True, "paused": bool(self._state("paused")), "paused_by": self._state("paused_by"),
                   "dirty_pis": self._dirty(),
                   "running": [self._public(j, info, prev) for j in running],
                   "waiting": [self._public(j, info, prev) for j in waiting],
                   "recent": [self._public(j, info, prev) for j in recent],
                   "can_manage": me.get("role") in MANAGERS,
                   "lost_s": {"waiting": WAIT_LOST_S, "running": RUN_LOST_S}}
        try:
            loads = self.pis_load() or {}
        except Exception:
            loads = {}
        unqueued = []
        for p in C.FLEET:
            try:
                load1 = float(loads.get(p))
            except (TypeError, ValueError):
                continue
            if p not in held and load1 >= BUSY_LOAD1:
                unqueued.append({"pi": p, "load1": round(load1, 2)})
        out["unqueued"] = unqueued
        return out

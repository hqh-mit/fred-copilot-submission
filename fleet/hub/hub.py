"""fred-hub: runs on host-pi. Collects telemetry over MQTT and serves the team site.

Two HTTP doors, both on localhost only:
- SITE_PORT (8080) is published on the tailnet by `tailscale serve --https=443`. Tailscale adds
  Tailscale-User-Login to each request; roles come from /etc/fred-fleet/roles.toml.
  A request with no identity gets "viewer" (can look and press Stop, nothing else).
- KIOSK_PORT (8081) is only for host-pi's own touchscreen: role "kiosk" (look, Stop, STOP ALL).

Standard library plus paho-mqtt (apt: python3-paho-mqtt) and, if present, python3-markdown.
Pages poll /api/state every 2 s (same pattern as Jarvis Dash); no websockets.
"""
from __future__ import annotations

import html
import json
import logging
import mimetypes
import os
import sqlite3
import struct
import threading
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fleet import common as C
from fleet.hub import advisor_routes, doctor_routes
from fleet.hub.core_bridge import CoreBridge
from fleet.hub.doctor import DoctorBridge
from fleet.hub.learnings import Learnings
from fleet.hub.party import Party
from fleet.hub.test_queue import TestQueue
from fleet.hub.voice import VoiceBridge
from fleet.hub.storage_view import StorageStore
from fleet.hub.voice_stream import MAX_PIECE_BYTES, VoiceStream
from fleet.voice import contract as VC

log = logging.getLogger("fred-hub")
STATIC = Path(__file__).with_name("static")
STALE_S = 10.0
HISTORY_EVERY_S = 10.0
HISTORY_KEEP_S = 7 * 86400
LINKS = [
    {"label": "Code (GitHub)", "url": "https://github.com/hqh-mit/fred-copilot"},
    {"label": "Master plan", "url": "https://claude.ai/artifact/KBU1gxccL7w42jBBZxAJdp"},
    {"label": "Failure analysis sheet", "url": "https://claude.ai/artifact/W31MBX9PpGp323JYiZwztF"},
]
TODO_TRACKS = ("Hardware & Pis", "Headless & Fleet", "Local LLMs", "Safety & Sim", "Hub UI", "Dec 9 Report")
TODO_OWNERS = ("Unassigned", "Hung", "Isaac", "Baran", "Christian")
TODO_STATUSES = ("open", "doing", "blocked", "done")


# ------------------------------------------------------------------ roles
def load_roles(path: str | os.PathLike) -> dict:
    """roles.toml: [people."login@example.com"] name="Isaac" role="operator"; default_role="viewer"."""
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        data = {}
    people = {k.lower(): v for k, v in (data.get("people") or {}).items()}
    default = data.get("default_role", "viewer")
    return {"people": people, "default_role": default if default in C.ROLES else "viewer"}


def identify(headers, roles: dict, kiosk: bool) -> dict:
    if kiosk:
        return {"user": "host-pi screen", "login": None, "role": "kiosk"}
    login = (headers.get("Tailscale-User-Login") or "").strip().lower()
    name = (headers.get("Tailscale-User-Name") or "").strip()
    person = roles["people"].get(login) if login else None
    if person:
        role = person.get("role", roles["default_role"])
        return {"user": person.get("name") or name or login, "login": login,
                "role": role if role in ("admin", "operator", "viewer") else "viewer"}
    return {"user": name or login or "unknown", "login": login or None, "role": roles["default_role"]}


# ------------------------------------------------------------------ state
class Hub(Party):
    def __init__(self, db_path: str, publish=None, clock=time.time):
        self.clock = clock
        self.publish = publish or (lambda topic, payload: None)
        self.lock = threading.Lock()
        self.pis = {p: {"online": None, "last_seen": None, "telemetry": None, "snapshot_ts": None,
                        "progress": None} for p in C.FLEET}
        self.snapshots: dict[str, bytes] = {}
        self.waiters: dict[str, dict] = {}
        self.files: dict[str, bytes] = {}
        self.last_hist: dict[str, float] = {}
        self.seen_logins: set[str] = set()
        self.db_path = db_path
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS history(pi TEXT, ts REAL, temp_c REAL, volts REAL, cpu_c REAL, app INTEGER);
            CREATE INDEX IF NOT EXISTS history_pi_ts ON history(pi, ts);
            CREATE TABLE IF NOT EXISTS audit(ts REAL, user TEXT, role TEXT, pi TEXT, action TEXT, ok INTEGER, detail TEXT);
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS todos(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                track TEXT NOT NULL,
                owner TEXT NOT NULL DEFAULT 'Unassigned',
                status TEXT NOT NULL DEFAULT 'open',
                at_pi INTEGER NOT NULL DEFAULT 0,
                rule_key TEXT NOT NULL DEFAULT '',
                signal_note TEXT NOT NULL DEFAULT '',
                proof TEXT NOT NULL DEFAULT '',
                dismissed_to TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                updated_by TEXT NOT NULL DEFAULT ''
            );
        """)
        self.db_lock = threading.Lock()
        self.core = CoreBridge(self)     # fred-core: fred/<pi>/core/... (fleet/hub/core_bridge.py)
        self.voice = VoiceBridge(self)   # voice and text commands (fleet/hub/voice.py, fleet/voice/contract.py)
        # learning log: reads the bundle synced from jarvis (fleet/hub/learnings.py, docs/learnings/FORMAT.md)
        self.learn = Learnings(self, os.environ.get("FRED_LEARNINGS", "/var/lib/fred-hub/learnings"))
        self.queue = TestQueue(self.db, self.db_lock, clock=self.clock, pis_load=self._loads,
                               audit=self._audit)   # Pi test queue (fleet/hub/test_queue.py)
        self.voice_stream = VoiceStream(self)   # speech to text while the person speaks (fleet/hub/voice_stream.py)
        self.doctor = DoctorBridge(self)  # doctor mode: camera, mic, speaker on host-pi (fleet/hub/doctor.py)
        self.storage = StorageStore(clock)   # what is on each Pi: fred/<pi>/storage (fleet/hub/storage_view.py)
        self.tier3 = self.models = None   # the advisor and the model switch (fleet/hub/advisor_routes.py)
        self._seed_todos()

    def _row_cur(self) -> sqlite3.Cursor:
        """Cursor with sqlite3.Row enabled, scoped to todo queries so shared self.db keeps tuple rows."""
        cur = self.db.cursor()
        cur.row_factory = sqlite3.Row
        return cur

    def _loads(self) -> dict:
        """1-minute CPU load per Pi from fresh telemetry (None if stale or unknown), for the queue's "Busy, not queued"."""
        now = self.clock()
        with self.lock:
            return {p: (s["telemetry"] or {}).get("load1")
                    if s["last_seen"] is not None and now - s["last_seen"] <= STALE_S else None
                    for p, s in self.pis.items()}

    def _seed_todos(self) -> None:
        seeds = [
            ("Share host-pi in Tailscale & verify teammates show as operators", "Headless & Fleet", "Hung", "open", 0, "operators_seen", ""),
            ("First real Stop/Start test (host-pi screen, 12 V unplugged)", "Hardware & Pis", "Hung", "open", 1, "gpio23_start_ok", ""),
            ("Check baran-pi thermistor wires & plug in isaac-pi USB camera", "Hardware & Pis", "Baran", "blocked", 1, "baran_therm_and_cams", "CH0 read 1.13 V (~11 C) on 12-01..02; isaac-pi camera missing"),
            ("Keep all 5 Pis reporting telemetry to the fleet hub", "Headless & Fleet", "Hung", "doing", 0, "fleet_online", ""),
            ("Run bring-up checks and log a FrED extrusion run", "Safety & Sim", "Isaac", "blocked", 1, "fred_run_logged", "Waiting for physical run at a machine"),
            ("Apply TS_DEBUG_MTU=1100 on hung/isaac/baran/yoon Pis for eduroam", "Headless & Fleet", "Hung", "doing", 0, "", "Fixed on host-pi 2026-12-03"),
            ("Broker, hub, agents & kiosk touchscreen running on host-pi", "Headless & Fleet", "Hung", "done", 0, "", "Verified 2026-12-03"),
            ("Benchmark local LLM latency on lab hardware", "Local LLMs", "Isaac", "doing", 0, "", ""),
            ("Validate fault simulator & stop-pin hold-low checks", "Safety & Sim", "Baran", "done", 0, "", "Unit tests passing in sim/ and fleet/tests/"),
            ("Build Team Todo Manager in the Fleet Hub", "Hub UI", "Hung", "doing", 0, "", ""),
            ("Write 4-page summary & AI-use disclosure for Canvas", "Dec 9 Report", "Unassigned", "open", 0, "", ""),
            ("Prepare Dec 9 live demo in Room 7-404 (7-9 PM)", "Dec 9 Report", "Christian", "open", 0, "", ""),
        ]
        now = self.clock()
        with self.db_lock:
            row = self._row_cur().execute("SELECT v FROM meta WHERE k='todos_seeded'").fetchone()
            if row and row["v"] == "1":
                return
            for title, track, owner, status, at_pi, rule_key, proof in seeds:
                self.db.execute(
                    "INSERT INTO todos(title, track, owner, status, at_pi, rule_key, signal_note, proof, dismissed_to, created_at, updated_at, updated_by) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (title, track, owner, status, at_pi, rule_key, "", proof, "", now, now, "seed"),
                )
            self.db.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('todos_seeded', '1')")
            self.db.commit()

    def record_login(self, me: dict | None) -> None:
        if not me or me.get("role") not in C.OPS:
            return
        login = (me.get("login") or "").strip().lower()
        if login:
            with self.lock:
                self.seen_logins.add(login)

    # --- MQTT input
    def on_mqtt(self, topic: str, payload: bytes) -> None:
        parts = topic.split("/")
        if len(parts) < 3 or parts[0] != "fred" or parts[1] not in C.FLEET:
            return
        pi, kind = parts[1], parts[2]
        if kind == "core" and len(parts) == 4:     # before the JSON parse: core frames are raw JPEG
            return self.core.on_mqtt(pi, parts[3], payload)
        if kind == "storage":
            return self.storage.on_mqtt(pi, payload)
        now = self.clock()
        if kind == "snapshot":
            with self.lock:
                self.snapshots[pi] = payload
                self.pis[pi]["snapshot_ts"] = now
            return
        if kind == "file" and len(parts) == 4:
            with self.lock:
                self.files[parts[3]] = payload
                w = self.waiters.get(parts[3])
            if w:
                w["file_event"].set()
            return
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if kind == "online":
            with self.lock:
                self.pis[pi]["online"] = bool(msg.get("online"))
                if msg.get("online"):
                    self.pis[pi]["last_seen"] = now
            if msg.get("online"):
                self.send_lights(pi)     # an agent that just (re)connected gets today's party state
        elif kind == "telemetry":
            if str(msg.get("adc_note", "")).startswith("fred-core is running"):
                msg["adc"] = self.core.reading(pi)     # the agent's own value is from before fred-core started
            with self.lock:
                self.pis[pi].update(online=True, last_seen=now, telemetry=msg)
            self._record(pi, msg, now)
        elif kind == "reply":
            self._on_reply(pi, msg)

    def _on_reply(self, pi: str, msg: dict) -> None:
        with self.lock:
            w = self.waiters.get(msg.get("id"))
            if not msg.get("final", True):
                self.pis[pi]["progress"] = {**msg, "received": self.clock()}
            elif msg.get("action") == "start_app":
                self.pis[pi]["progress"] = None
        if w and msg.get("final", True):
            w["reply"] = msg
            w["event"].set()

    def _record(self, pi: str, t: dict, now: float) -> None:
        if now - self.last_hist.get(pi, 0) < HISTORY_EVERY_S:
            return
        self.last_hist[pi] = now
        adc = t.get("adc") or {}
        with self.db_lock:
            self.db.execute("INSERT INTO history VALUES (?,?,?,?,?,?)",
                            (pi, now, adc.get("temp_c"), adc.get("volts"), t.get("cpu_c"), int(bool(t.get("app_running")))))
            if int(now) % 3600 < HISTORY_EVERY_S:
                self.db.execute("DELETE FROM history WHERE ts < ?", (now - HISTORY_KEEP_S,))
            self.db.commit()

    # --- views
    def view(self, me: dict) -> dict:
        self.record_login(me)
        now = self.clock()
        with self.lock:
            pis = {}
            for p, s in self.pis.items():
                age = None if s["last_seen"] is None else now - s["last_seen"]
                if s["online"] is False:
                    status = "offline"
                elif age is None:
                    status = "unknown"
                elif age > STALE_S:
                    status = "stale"
                else:
                    status = "online"
                prog = s["progress"]
                if prog and now - prog["received"] > C.ARM_WINDOW_S + 5:
                    prog = None
                pis[p] = {"status": status, "age_s": None if age is None else round(age, 1),
                          "telemetry": s["telemetry"], "snapshot_ts": s["snapshot_ts"], "progress": prog,
                          "machine": p in C.FRED_MACHINES}
        return {"me": me, "now": now, "order": list(C.FLEET), "pis": pis, "audit": self.audit(15),
                "party": self.party_mode, "party_t": self.party_t(), "core": self.core.view(),
                "voice": self.voice.view(me),
                "queue": self.queue.view(me),
                "actions": {a.name: {"label": a.label, "allowed": me["role"] in a.roles, "hardware": a.hardware}
                            for a in C.ACTIONS.values()},
                "tier3": self.tier3.view(me) if self.tier3 else None}

    def history(self, pi: str, minutes: float) -> list:
        since = self.clock() - minutes * 60
        with self.db_lock:
            rows = self.db.execute("SELECT ts, temp_c, cpu_c, app FROM history WHERE pi=? AND ts>=? ORDER BY ts",
                                   (pi, since)).fetchall()
        return [list(r) for r in rows]

    def audit(self, limit: int = 50) -> list:
        with self.db_lock:
            rows = self.db.execute("SELECT ts, user, role, pi, action, ok, detail FROM audit "
                                   "WHERE action != 'heard' ORDER BY ts DESC, rowid DESC LIMIT ?",
                                   (limit,)).fetchall()
        return [dict(zip(("ts", "user", "role", "pi", "action", "ok", "detail"), r)) for r in rows]

    def _audit(self, me, pi, action, ok, detail) -> None:
        with self.db_lock:
            self.db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?,?)",
                            (self.clock(), me["user"], me["role"], pi, action, None if ok is None else int(ok), detail))
            self.db.commit()

    # --- todos
    def _signal_ctx(self, roles: dict | None) -> dict:
        now = self.clock()
        with self.lock:
            pis_snap = {
                p: {
                    "online": s["online"],
                    "last_seen": s["last_seen"],
                    "telemetry": s["telemetry"],
                }
                for p, s in self.pis.items()
            }
            raw_logins = set(self.seen_logins)
        with self.db_lock:
            audit_ops_users = [
                r["user"] for r in self._row_cur().execute(
                    "SELECT DISTINCT user FROM audit WHERE role IN ('admin', 'operator') AND user != '' AND user != 'unknown'"
                ).fetchall()
            ]
            last_start_ok = self.db.execute(
                "SELECT pi, ts FROM audit WHERE action='start_app' AND ok=1 ORDER BY ts DESC LIMIT 1"
            ).fetchone()
            last_log_ok = self.db.execute(
                "SELECT pi, ts FROM audit WHERE action='get_log' AND ok=1 ORDER BY ts DESC LIMIT 1"
            ).fetchone()

        people = (roles or {}).get("people") or {}
        default_role = (roles or {}).get("default_role", "viewer")
        op_people = {k.lower(): v for k, v in people.items() if isinstance(v, dict) and v.get("role", default_role) in C.OPS}
        name_to_login = {}
        for lg, info in op_people.items():
            nm = (info.get("name") or "").strip().lower()
            if nm:
                name_to_login[nm] = lg
        seen_ops = set(raw_logins)
        for u in audit_ops_users:
            ul = u.strip().lower()
            if ul in op_people:
                seen_ops.add(ul)
            elif ul in name_to_login:
                seen_ops.add(name_to_login[ul])
            elif not op_people:
                seen_ops.add(ul)

        online_count = sum(
            1 for s in pis_snap.values()
            if s["online"] is not False and s["last_seen"] is not None and (now - s["last_seen"]) <= STALE_S
        )
        return {
            "pis": pis_snap,
            "op_people": op_people,
            "seen_ops": seen_ops,
            "last_start_ok": tuple(last_start_ok) if last_start_ok else None,
            "last_log_ok": tuple(last_log_ok) if last_log_ok else None,
            "online_count": online_count,
        }

    def _eval_todo_row(self, row, sig: dict) -> dict:
        item = {
            "id": row["id"],
            "title": row["title"],
            "track": row["track"],
            "owner": row["owner"],
            "status": row["status"],
            "at_pi": bool(row["at_pi"]),
            "rule_key": row["rule_key"],
            "signal_note": row["signal_note"],
            "proof": row["proof"],
            "dismissed_to": row["dismissed_to"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "updated_by": row["updated_by"],
        }
        rk = row["rule_key"]
        sug = None
        if rk == "operators_seen":
            n_seen = len(sig["seen_ops"])
            n_tot = len(sig["op_people"])
            note = f"{n_seen} of {n_tot} operators seen on hub" if n_tot else f"{n_seen} operator{'s' if n_seen != 1 else ''} seen on hub"
            item["signal_note"] = note
            if n_seen >= 2:
                sug = {"to": "done", "why": note}
        elif rk == "gpio23_start_ok":
            if sig["last_start_ok"]:
                pi = sig["last_start_ok"][0]
                note = f"Start confirmed in hub audit ({pi})"
                item["signal_note"] = note
                sug = {"to": "done", "why": note}
            else:
                item["signal_note"] = "Waiting for a confirmed start in hub audit"
        elif rk == "baran_therm_and_cams":
            baran_tel = (sig["pis"].get("baran-pi") or {}).get("telemetry") or {}
            baran_temp = (baran_tel.get("adc") or {}).get("temp_c")
            isaac_tel = (sig["pis"].get("isaac-pi") or {}).get("telemetry") or {}
            isaac_cam = isaac_tel.get("camera")
            temp_ok = baran_temp is not None and 15.0 <= baran_temp <= 35.0
            if temp_ok and isaac_cam is True:
                note = f"baran-pi thermistor {baran_temp:.1f} °C (15–35 °C OK) and isaac-pi camera detected"
                item["signal_note"] = note
                sug = {"to": "done", "why": note}
            elif temp_ok:
                cam_txt = "missing" if isaac_cam is False else "unknown"
                item["signal_note"] = f"baran-pi thermistor {baran_temp:.1f} °C (15–35 °C OK); isaac-pi camera {cam_txt}"
                if item["status"] == "blocked":
                    sug = {"to": "doing", "why": f"baran-pi thermistor in range ({baran_temp:.1f} °C); isaac-pi camera {cam_txt}"}
            else:
                if baran_temp is not None:
                    item["signal_note"] = f"baran-pi thermistor reading {baran_temp:.1f} °C (outside 15–35 °C)"
                else:
                    cam_txt = "yes" if isaac_cam is True else ("no" if isaac_cam is False else "unknown")
                    item["signal_note"] = f"baran-pi thermistor n/a; isaac-pi camera {cam_txt}"
        elif rk == "fleet_online":
            item["signal_note"] = f"{sig['online_count']} of {len(C.FLEET)} Pis reporting telemetry"
        elif rk == "fred_run_logged":
            st = sig["last_start_ok"]
            lg = sig["last_log_ok"]
            if st and lg:
                item["signal_note"] = f"start_app ({st[0]}) and get_log ({lg[0]}) confirmed in hub audit"
            elif st:
                item["signal_note"] = f"start_app confirmed on {st[0]}; awaiting run log download"
            elif lg:
                item["signal_note"] = f"get_log confirmed on {lg[0]}"
            else:
                item["signal_note"] = "No start_app or get_log recorded in hub audit yet"
            if item["status"] == "blocked" and st:
                sug = {"to": "doing", "why": f"start_app succeeded on {st[0]} in hub audit"}

        if sug and sug["to"] != item["dismissed_to"] and sug["to"] != item["status"]:
            item["suggestion"] = sug
        return item

    def todos(self, roles: dict | None = None) -> list[dict]:
        sig = self._signal_ctx(roles)
        with self.db_lock:
            rows = self._row_cur().execute("SELECT * FROM todos ORDER BY id ASC").fetchall()
        return [self._eval_todo_row(r, sig) for r in rows]

    def todo_add(self, me: dict, body: dict, roles: dict | None = None) -> dict:
        self.record_login(me)
        if me["role"] not in C.OPS:
            self._audit(me, "hub", "todo_add", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not edit todos."}
        title = str(body.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "Title is required."}
        if len(title) > 240:
            return {"ok": False, "error": "Title must be 240 characters or fewer."}
        track = body.get("track")
        if track not in TODO_TRACKS:
            return {"ok": False, "error": "Invalid track."}
        owner = body.get("owner") if body.get("owner") is not None else "Unassigned"
        if owner not in TODO_OWNERS:
            return {"ok": False, "error": "Invalid owner."}
        status = body.get("status") if body.get("status") is not None else "open"
        if status not in TODO_STATUSES:
            return {"ok": False, "error": "Invalid status."}
        at_pi = int(bool(body.get("at_pi", False)))
        proof = str(body.get("proof") or "").strip()
        if len(proof) > 300:
            return {"ok": False, "error": "Proof/note must be 300 characters or fewer."}
        now = self.clock()
        with self.db_lock:
            cur = self.db.execute(
                "INSERT INTO todos(title, track, owner, status, at_pi, rule_key, signal_note, proof, dismissed_to, created_at, updated_at, updated_by) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (title, track, owner, status, at_pi, "", "", proof, "", now, now, me["user"]),
            )
            tid = cur.lastrowid
            row = self._row_cur().execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()
            self.db.commit()
        self._audit(me, "hub", "todo_add", True, f"#{tid} {title[:60]}")
        sig = self._signal_ctx(roles)
        return {"ok": True, "id": tid, "todo": self._eval_todo_row(row, sig)}

    def todo_update(self, me: dict, body: dict, roles: dict | None = None) -> dict:
        self.record_login(me)
        if me["role"] not in C.OPS:
            self._audit(me, "hub", "todo_update", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not edit todos."}
        try:
            tid = int(body.get("id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Todo id is required."}
        with self.db_lock:
            row = self._row_cur().execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()
        if not row:
            return {"ok": False, "error": "Todo not found."}

        sig = self._signal_ctx(roles)
        evaluated = self._eval_todo_row(row, sig)
        cur_sug = evaluated.get("suggestion")

        title = row["title"]
        track = row["track"]
        owner = row["owner"]
        status = row["status"]
        at_pi = row["at_pi"]
        proof = row["proof"]
        dismissed_to = row["dismissed_to"]
        audit_action = "todo_update"
        audit_detail = f"#{tid}"

        if "title" in body:
            title = str(body.get("title") or "").strip()
            if not title:
                return {"ok": False, "error": "Title cannot be empty."}
            if len(title) > 240:
                return {"ok": False, "error": "Title must be 240 characters or fewer."}
        if "track" in body:
            if body["track"] not in TODO_TRACKS:
                return {"ok": False, "error": "Invalid track."}
            track = body["track"]
        if "owner" in body:
            if body["owner"] not in TODO_OWNERS:
                return {"ok": False, "error": "Invalid owner."}
            owner = body["owner"]
        if "at_pi" in body:
            at_pi = int(bool(body["at_pi"]))
        if "proof" in body:
            proof = str(body.get("proof") or "").strip()
            if len(proof) > 300:
                return {"ok": False, "error": "Proof/note must be 300 characters or fewer."}
        if "status" in body:
            if body["status"] not in TODO_STATUSES:
                return {"ok": False, "error": "Invalid status."}
            if body["status"] != status:
                dismissed_to = ""
            status = body["status"]
            audit_detail = f"#{tid} -> {status}"

        now = self.clock()
        if body.get("accept_suggestion"):
            if not cur_sug:
                return {"ok": False, "error": "No active suggestion to accept."}
            status = cur_sug["to"]
            dismissed_to = ""
            if status == "done" and not proof:
                day_str = time.strftime("%Y-%m-%d", time.localtime(now))
                proof = f"Confirmed ({day_str}): {cur_sug['why']}"[:300]
            audit_action = "todo_accept"
            audit_detail = f"#{tid} -> {status}"
        elif body.get("dismiss_suggestion"):
            if not cur_sug:
                return {"ok": False, "error": "No active suggestion to dismiss."}
            dismissed_to = cur_sug["to"]
            audit_action = "todo_dismiss"
            audit_detail = f"#{tid} dismissed {dismissed_to}"

        with self.db_lock:
            self.db.execute(
                "UPDATE todos SET title=?, track=?, owner=?, status=?, at_pi=?, proof=?, dismissed_to=?, updated_at=?, updated_by=? WHERE id=?",
                (title, track, owner, status, at_pi, proof, dismissed_to, now, me["user"], tid),
            )
            updated_row = self._row_cur().execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()
            self.db.commit()
        self._audit(me, "hub", audit_action, True, audit_detail)
        sig2 = self._signal_ctx(roles)
        return {"ok": True, "todo": self._eval_todo_row(updated_row, sig2)}

    def todo_delete(self, me: dict, body: dict) -> dict:
        self.record_login(me)
        if me["role"] not in C.OPS:
            self._audit(me, "hub", "todo_delete", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not delete todos."}
        try:
            tid = int(body.get("id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Todo id is required."}
        with self.db_lock:
            row = self._row_cur().execute("SELECT id, title FROM todos WHERE id=?", (tid,)).fetchone()
            if not row:
                return {"ok": False, "error": "Todo not found."}
            self.db.execute("DELETE FROM todos WHERE id=?", (tid,))
            self.db.commit()
        self._audit(me, "hub", "todo_delete", True, f"#{tid} {row['title'][:60]}")
        return {"ok": True, "id": tid}

    # --- actions
    def act(self, me: dict, pi: str, action: str, args: dict | None = None, want_file: bool = False) -> dict:
        a = C.ACTIONS.get(action)
        if pi not in C.FLEET or a is None:
            return {"ok": False, "error": "Unknown machine or action."}
        if a.machines_only and pi not in C.FRED_MACHINES:
            return {"ok": False, "error": f"{a.label} only works on a FrED machine."}
        if me["role"] not in a.roles:
            self._audit(me, pi, action, False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me['role']}) may not {a.label.lower()}."}
        cid = uuid.uuid4().hex
        w = {"event": threading.Event(), "file_event": threading.Event(), "reply": None}
        with self.lock:
            self.waiters[cid] = w
        cmd = {"id": cid, "action": action, "args": args or {}, "user": me["user"], "role": me["role"], "ts": self.clock()}
        self._audit(me, pi, action, None, "sent" + (f" {json.dumps(args)}" if args else ""))
        self.publish(C.topic(pi, "cmd"), json.dumps(cmd))
        if action == "stop":      # after it is on its way: cancelling cards never delays a Stop
            self.party_mode = False
            self.voice.drop_waiting(me, [pi])
        try:
            if not w["event"].wait(a.timeout_s):
                self._audit(me, pi, action, False, "no answer")
                return {"ok": False, "error": f"{pi} did not answer within {int(a.timeout_s)} s. "
                        + ("If anything might be running, use the 12 V switch." if action == "stop" else "")}
            reply = w["reply"]
            if want_file and reply.get("ok"):
                w["file_event"].wait(10)
                with self.lock:
                    reply = {**reply, "data": self.files.pop(cid, None)}
            self._audit(me, pi, action, reply.get("ok"), reply.get("error") or reply.get("note") or "")
            return reply
        finally:
            with self.lock:
                self.waiters.pop(cid, None)

    def stop_all(self, me: dict) -> dict:
        self.party_mode = False
        with ThreadPoolExecutor(len(C.FRED_MACHINES)) as ex:
            futs = {p: ex.submit(self.act, me, p, "stop") for p in C.FRED_MACHINES}
        return {p: f.result() for p, f in futs.items()}

    def snapshot(self, pi: str) -> tuple[bytes | None, float | None]:
        with self.lock:
            return self.snapshots.get(pi), self.pis.get(pi, {}).get("snapshot_ts")


# ------------------------------------------------------------------ team tab
def render_markdown(text: str) -> str:
    try:
        import markdown
        out = markdown.markdown(text, extensions=["tables"])
    except ImportError:
        return f"<pre>{html.escape(text)}</pre>"
    return (out.replace("<li>[ ] ", '<li class="todo">').replace("<li>[x] ", '<li class="done">')
               .replace("<li>[X] ", '<li class="done">'))


def team_payload(docs_dir: Path) -> dict:
    out = {"links": LINKS, "sections": []}
    for name, title in (("TEAM.md", "Who does what"), ("TODO.md", "Checklist")):
        p = docs_dir / name
        if p.exists():
            st = p.stat()
            out["sections"].append({"title": title, "file": name, "mtime": st.st_mtime,
                                    "html": render_markdown(p.read_text(encoding="utf-8"))})
    return out


# ------------------------------------------------------------------ HTTP
SPEECH_STREAM_TYPE = "application/x-fred-wav-stream"    # = fleet.voice.speech.STREAM_TYPE (format: tts_server.py)
CSP = "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
# Learning-log chart pages (self-contained HTML from jarvis): their own script and styles run in a sandbox, they can
# fetch nothing, and only the hub's own pages may frame them. Sent INSTEAD of CSP: a second header could only tighten.
SANDBOX_CSP = ("sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
               "img-src data:; frame-ancestors 'self'")
FRAMED_CSP = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")    # /kiosk inside /screen


def make_handler(hub: Hub, roles_path: str, docs_dir: Path, kiosk: bool):
    class Handler(BaseHTTPRequestHandler):
        server_version = "fred-hub"

        def log_message(self, fmt, *args):
            log.debug("%s " + fmt, self.address_string(), *args)

        def me(self) -> dict:
            m = identify(self.headers, load_roles(roles_path), kiosk)
            hub.record_login(m)
            return m

        def send(self, code, body: bytes, ctype: str, extra: dict | None = None, csp: str = CSP):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", csp)
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def speech_stream(self, pieces):
            """Pass spoken phrases on as Piper makes them, without waiting for the whole reply: each WAV file goes out
            at once as a 4-byte big-endian length and the file, then a length of 0 when all came (the format of
            fleet/voice/tts_server.py). No Content-Length: the connection closes at the end. A break-off leaves the
            0 out, and the page plays what it got. Always closes `pieces`, which holds the speech lock."""
            try:
                self.send_response(200)
                self.send_header("Content-Type", SPEECH_STREAM_TYPE)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", CSP)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                for wav in pieces:
                    self.wfile.write(struct.pack(">I", len(wav)) + wav)
                self.wfile.write(struct.pack(">I", 0))
            except OSError:                     # the page hung up (a new reply, Stop, Quiet): nothing to say
                pass
            except Exception as e:  # noqa: BLE001  the speech stream broke off: the page plays what came
                log.info("speech stream cut off: %s", e)
            finally:
                pieces.close()
                self.close_connection = True

        def json(self, obj, code=200):
            self.send(code, json.dumps(obj).encode(), "application/json")

        def answer(self, r: dict):
            """A queue answer: its optional "http" key becomes the status code."""
            r = dict(r)
            return self.json(r, int(r.pop("http", 200)))

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path in ("/", "/index.html"):
                return self.static("kiosk.html" if kiosk else "index.html")
            if u.path in ("/kiosk", "/screen"):    # /screen frames /kiosk at 800x480: the touchscreen, on a laptop
                return self.static("screen.html") if u.path == "/screen" else self.static("kiosk.html", FRAMED_CSP)
            if u.path.startswith("/static/"):
                return self.static(u.path[len("/static/"):])
            if u.path == "/api/state":
                return self.json(hub.view(self.me()))
            if u.path == "/api/history":
                return self.json(hub.history(q.get("pi", ""), min(float(q.get("minutes", 60)), 7 * 1440)))
            if u.path == "/api/team":
                return self.json(team_payload(docs_dir))
            if u.path == "/api/learnings":
                return self.json(hub.learn.payload(self.me()))
            if u.path == "/api/learnings/marks":
                return self.json(hub.learn.marks(self.me()))
            if u.path == "/api/learnings/notes":
                return self.json(hub.learn.notes(self.me()))
            if u.path.startswith("/learnings/file/"):
                got = hub.learn.file(u.path[len("/learnings/file/"):])
                return self.send(200, got[0], got[1]) if got else self.send(404, b"no such file", "text/plain")
            if u.path.startswith("/learnings/chart/"):
                page = hub.learn.chart(u.path[len("/learnings/chart/"):])
                if not page:
                    return self.send(404, b"no such chart", "text/plain")
                return self.send(200, page, "text/html; charset=utf-8", csp=SANDBOX_CSP)
            if u.path == "/api/queue/history":
                try:
                    days = max(1.0, min(float(q.get("days", 7)), 30.0))
                except ValueError:
                    days = 7.0
                return self.answer(hub.queue.history(days))
            if u.path == "/api/storage":
                return self.json(hub.storage.view())
            if u.path == "/api/todos":
                roles = load_roles(roles_path)
                m = identify(self.headers, roles, kiosk)
                hub.record_login(m)
                return self.json({
                    "todos": hub.todos(roles),
                    "tracks": list(TODO_TRACKS),
                    "owners": list(TODO_OWNERS),
                    "statuses": list(TODO_STATUSES),
                    "can_edit": m["role"] in C.OPS,
                })
            if u.path == "/api/audit":
                return self.json(hub.audit(200))
            if u.path == "/api/snapshot":
                data, _ = hub.snapshot(q.get("pi", ""))
                if not data:
                    return self.send(404, b"no photo yet", "text/plain")
                return self.send(200, data, "image/jpeg")
            if u.path.startswith("/api/doctor/"):   # doctor mode (fleet/hub/doctor_routes.py)
                return doctor_routes.get(self, hub, u, q)
            if u.path == "/api/voice/turns":
                return self.json(hub.voice.turns(self.me(), q.get("since", 0)))
            if u.path == "/api/core/history":
                return self.json(hub.core.history(q.get("pi", ""), q.get("minutes", 10)))
            if u.path == "/api/core/frame":
                data = hub.core.frame(q.get("pi", ""))
                if not data:
                    return self.send(404, b"no frame yet", "text/plain")
                return self.send(200, data, "image/jpeg")
            if u.path == "/api/core/rules":
                return self.json({"rules": hub.core.list_learned_rules(), "recent_runs": hub.core.recent_run_summaries(max_runs=6)})
            if u.path == "/api/file":
                r = hub.act(self.me(), q.get("pi", ""), "get_log", {"name": q.get("name", "")}, want_file=True)
                if not r.get("ok") or not r.get("data"):
                    return self.json({"ok": False, "error": r.get("error") or "No data."}, 400)
                fname = os.path.basename(q.get("name", "log.csv")).replace('"', "")
                return self.send(200, r["data"], "text/csv",
                                 {"Content-Disposition": f'attachment; filename="{q.get("pi")}-{fname}"'})
            return self.send(404, b"not found", "text/plain")

        def do_POST(self):
            # Same-origin only: a custom header forces a CORS preflight that other sites can't pass.
            if self.headers.get("X-Fred") != "1":
                return self.json({"ok": False, "error": "Missing X-Fred header."}, 403)
            u = urlparse(self.path)
            if u.path.startswith("/api/doctor/"):   # doctor mode; some bodies are raw sound (doctor_routes.py)
                return doctor_routes.post(self, hub, u)
            if u.path in ("/api/voice/audio", "/api/voice/dictate"):    # raw WAV body, own size cap (voice/contract.py)
                return self.voice_audio(u)
            if u.path == "/api/voice/stream":      # raw PCM pieces while the person speaks (voice_stream.py)
                return self.voice_piece(u)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            except ValueError:
                return self.json({"ok": False, "error": "Bad JSON."}, 400)
            if not isinstance(body, dict):
                return self.json({"ok": False, "error": "JSON body must be an object."}, 400)
            roles = load_roles(roles_path)
            me = identify(self.headers, roles, kiosk)
            hub.record_login(me)
            if u.path == "/api/act":
                r = hub.act(me, str(body.get("pi", "")), C.public_action(body.get("action")), body.get("args") or {})
                return self.json(r)
            if u.path == "/api/stop_all":
                return self.json(hub.stop_all(me))
            if u.path == "/api/core/setpoints":
                return self.json(hub.core.set_setpoints(me, str(body.get("pi", "")), body.get("changes")))
            if u.path == "/api/core/request":
                return self.json(hub.core.request(me, str(body.get("pi", "")), str(body.get("action", ""))))
            if u.path == "/api/core/limits":
                return self.json(hub.core.request(me, str(body.get("pi", "")), "set_limits", body.get("limits")))
            if u.path == "/api/core/mode":
                return self.json(hub.core.set_mode(me, body.get("mode")))
            if u.path == "/api/core/tier2":
                return self.json(hub.core.set_tier2_enabled(me, str(body.get("pi", "")), bool(body.get("enabled"))))
            if u.path == "/api/core/rules/remove":
                return self.json(hub.core.remove_learned_rule(me, str(body.get("id", ""))))
            if u.path == "/api/party":
                r = hub.set_party(bool(body.get("on", not hub.party_mode)), me=me)
                return self.json(r, 200 if r.get("ok") else 403)
            if u.path == "/api/learnings/mark":
                return self.json(hub.learn.mark(me, body.get("id"), body.get("mark"), body.get("on")))
            if u.path == "/api/learnings/view":
                return self.json(hub.learn.view(me, body.get("what"), body.get("id")))
            if u.path == "/api/learnings/note":
                return self.json(hub.learn.note(me, body.get("text"), body.get("group")))
            if u.path.startswith("/api/queue/"):
                fn = {"join": hub.queue.join, "beat": hub.queue.beat, "finish": hub.queue.finish,
                      "cancel": hub.queue.cancel, "first": hub.queue.first,
                      "pause": hub.queue.pause}.get(u.path[len("/api/queue/"):])
                if fn is None:
                    return self.json({"ok": False, "error": "Unknown endpoint."}, 404)
                if me["role"] == "kiosk":
                    return self.json({"ok": False, "error": "The touchscreen can only look at the queue."}, 403)
                return self.answer(fn(me, body if isinstance(body, dict) else {}))
            if u.path == "/api/voice/say":
                return self.json(hub.voice.say(me, body.get("text"), body.get("via"), body.get("target")))
            if u.path == "/api/voice/answer":
                return self.json(hub.voice.answer(me, body.get("id"), body.get("answer")))
            if u.path == "/api/voice/undo":
                return self.json(hub.voice.undo(me, body.get("id")))
            if u.path == "/api/voice/switch":
                return self.json(hub.voice.switch(me, body.get("name"), body.get("on")))
            if u.path == "/api/voice/speak" and body.get("stream") is True:     # phrase by phrase (voice.js)
                r = hub.voice.speak_stream(me, body.get("id"))
                return self.json(r) if isinstance(r, dict) else self.speech_stream(r)
            if u.path == "/api/voice/speak":
                r = hub.voice.speak(me, body.get("id"))
                if isinstance(r, (bytes, bytearray)):
                    return self.send(200, bytes(r), "audio/wav")
                return self.json(r)
            if u.path.startswith(("/api/tier3/", "/api/model/", "/api/notes/")):
                return advisor_routes.post(self, hub, me, u, body)
            if u.path in ("/api/todos/add", "/api/todos/update", "/api/todos/delete"):
                if u.path == "/api/todos/add":
                    r = hub.todo_add(me, body, roles)
                elif u.path == "/api/todos/update":
                    r = hub.todo_update(me, body, roles)
                else:
                    r = hub.todo_delete(me, body)
                code = 200 if r.get("ok") else (403 if "may not" in (r.get("error") or "").lower() else (404 if "not found" in (r.get("error") or "").lower() else 400))
                return self.json(r, code)
            return self.json({"ok": False, "error": "Unknown endpoint."}, 404)

        def voice_audio(self, u):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n <= 0:
                return self.json({"ok": False, "error": "No sound was sent."}, 400)
            if n > VC.MAX_AUDIO_BYTES:
                return self.json({"ok": False, "error": f"Too long: keep it under {int(VC.MAX_AUDIO_S)} s."}, 413)
            data = self.rfile.read(n)
            target = {k: v[0] for k, v in parse_qs(u.query).items()}.get("target") or None
            return self.json(hub.voice.audio(self.me(), data, target, dictate=u.path.endswith("dictate")))

        def voice_piece(self, u):
            """?sid=<hex>&seq=<n>[&target=<pi>][&end=1][&cancel=1], body: 16 kHz mono 16-bit PCM (may be empty)."""
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_PIECE_BYTES:
                self.close_connection = True
                return self.json({"ok": False, "error": "Bad piece."}, 413)
            data = self.rfile.read(n) if n else b""
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            return self.json(hub.voice_stream.piece(self.me(), q.get("sid"), q.get("seq"), data, q.get("target"),
                                                    end=q.get("end") == "1", cancel=q.get("cancel") == "1", peek=q.get("peek") == "1"))

        def static(self, rel: str, csp: str = CSP):
            p = (STATIC / rel).resolve()
            if STATIC.resolve() not in p.parents or not p.is_file():
                return self.send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if p.suffix == ".js":
                ctype = "text/javascript"
            return self.send(200, p.read_bytes(), ctype, csp=csp)

    return Handler


def main() -> None:
    import paho.mqtt.client as mqtt

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    roles_path = os.environ.get("FRED_ROLES", "/etc/fred-fleet/roles.toml")
    docs_dir = Path(os.environ.get("FRED_DOCS", "/opt/fred-fleet/docs"))
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fred-hub")
    client.username_pw_set("hub", os.environ["FRED_MQTT_PASS"])
    hub = Hub(os.environ.get("FRED_DB", "/var/lib/fred-hub/hub.sqlite"),
              publish=lambda t, p: client.publish(t, p, qos=1))
    client.on_connect = lambda c, *a: c.subscribe("fred/#", qos=1)
    client.on_message = lambda c, u, m: hub.on_mqtt(m.topic, m.payload)
    client.reconnect_delay_set(1, 10)
    client.connect_async(os.environ.get("FRED_BROKER", "127.0.0.1"), 1883, keepalive=10)
    client.loop_start()
    threading.Thread(target=hub.core.run_heartbeat, kwargs={"connected": client.is_connected},
                     name="core-heartbeat", daemon=True).start()
    hub.doctor.start()               # background: capture results and idle ends (fleet/hub/doctor.py)
    hub.voice.start()                # background: speech/model health every 10 s, so /api/state never waits on it

    advisor_routes.start(hub, os.environ.get("FRED_LLM_URL"))   # the advisor and the model switch

    servers = [
        ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("FRED_SITE_PORT", 8080))),
                            make_handler(hub, roles_path, docs_dir, kiosk=False)),
        ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("FRED_KIOSK_PORT", 8081))),
                            make_handler(hub, roles_path, docs_dir, kiosk=True)),
    ]
    for s in servers:
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, daemon=True).start()
    log.info("fred-hub up: site %s, kiosk %s", servers[0].server_address, servers[1].server_address)
    threading.Event().wait()


if __name__ == "__main__":
    main()

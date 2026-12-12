"""Notes from the help layer (static/help-layer.js): a person points at part of the screen, or at nothing in particular
while a machine runs, and writes or dictates what is wrong or worth remembering. Plain text in the hub's own database,
kept on host-pi. Nothing here drives hardware.

POST /api/notes/add   {page, tab, key, label, text, how, context}  any role (the touchscreen too)
POST /api/notes/list  {status: "open" | "all"}                      any role, newest first
POST /api/notes/done  {n, done}                                     operators and admins
X-Fred is already checked; the handler is hub.py's Handler (see advisor_routes.post, which passes these on).
"""
from __future__ import annotations

import re

from fleet.hub.learnings import privacy_problems

TEXT_MAX = 600
CONTEXT_MAX = 400
LIST_MAX = 200
KEEP_MAX = 3000           # the oldest finished notes go first when the table passes this
PER_HOUR = 60             # per person: a stuck key or a script must not fill the table
PAGES = ("laptop", "kiosk")
HOW = ("typed", "voice")
SHORT = re.compile(r"[^\x20-\x7e -￿]")          # control characters


def _short(value, limit: int) -> str:
    return SHORT.sub("", value).strip()[:limit] if isinstance(value, str) else ""


class UiNotes:
    def __init__(self, hub):
        self.hub = hub
        with hub.db_lock:
            hub.db.execute("""CREATE TABLE IF NOT EXISTS ui_notes(n INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL,
                user TEXT, role TEXT, page TEXT, tab TEXT, key TEXT, label TEXT, text TEXT, how TEXT, context TEXT,
                done INTEGER DEFAULT 0, done_by TEXT, done_ts REAL)""")
            hub.db.commit()

    def add(self, me: dict, body: dict) -> dict:
        text = _short(body.get("text"), TEXT_MAX + 1)
        if not text:
            return {"ok": False, "error": "Write the note first."}
        if len(text) > TEXT_MAX:
            return {"ok": False, "error": f"Too long: keep it to {TEXT_MAX} characters."}
        problems = privacy_problems(text)
        if problems:
            return {"ok": False, "error": f"Not saved: it has {', '.join(problems)}. Leave private details out."}
        page = body.get("page") if body.get("page") in PAGES else "laptop"
        how = body.get("how") if body.get("how") in HOW else "typed"
        row = (self.hub.clock(), me.get("user"), me.get("role"), page, _short(body.get("tab"), 30),
               _short(body.get("key"), 40), _short(body.get("label"), 80), text, how,
               _short(body.get("context"), CONTEXT_MAX))
        with self.hub.db_lock:
            recent = self.hub.db.execute("SELECT COUNT(*) FROM ui_notes WHERE user=? AND ts>?",
                                         (row[1], row[0] - 3600)).fetchone()[0]
            if recent >= PER_HOUR:
                return {"ok": False, "error": "That is a lot of notes in an hour. Wait a little."}
            n = self.hub.db.execute("""INSERT INTO ui_notes(ts, user, role, page, tab, key, label, text, how, context)
                VALUES (?,?,?,?,?,?,?,?,?,?)""", row).lastrowid
            self.hub.db.execute("""DELETE FROM ui_notes WHERE done=1 AND n NOT IN
                (SELECT n FROM ui_notes ORDER BY n DESC LIMIT ?)""", (KEEP_MAX,))
            self.hub.db.commit()
        self.hub._audit(me, "notes", "ui-note", True, f"note {n} on {row[3]}/{row[4] or '-'}/{row[5] or 'general'}")
        return {"ok": True, "note": self._row(self._get(n))}

    def list(self, me: dict, status: str = "open") -> dict:
        where = "WHERE done=0" if status != "all" else ""
        with self.hub.db_lock:
            rows = self.hub.db.execute(f"SELECT * FROM ui_notes {where} ORDER BY n DESC LIMIT ?", (LIST_MAX,)).fetchall()
            total = self.hub.db.execute("SELECT COUNT(*) FROM ui_notes WHERE done=0").fetchone()[0]
        return {"ok": True, "open": total, "notes": [self._row(r) for r in rows]}

    def done(self, me: dict, n, done) -> dict:
        if me.get("role") not in ("admin", "operator"):
            return {"ok": False, "error": f"Your role ({me.get('role')}) may not close notes."}
        if not isinstance(n, int) or isinstance(n, bool) or self._get(n) is None:
            return {"ok": False, "error": "Note not found."}
        flag = 1 if done is not False else 0
        with self.hub.db_lock:
            self.hub.db.execute("UPDATE ui_notes SET done=?, done_by=?, done_ts=? WHERE n=?",
                                (flag, me.get("user") if flag else None, self.hub.clock() if flag else None, n))
            self.hub.db.commit()
        self.hub._audit(me, "notes", "ui-note-done" if flag else "ui-note-reopen", True, f"note {n}")
        return {"ok": True, "note": self._row(self._get(n))}

    # ---------------------------------------------------------------- rows
    def _get(self, n: int):
        with self.hub.db_lock:
            return self.hub.db.execute("SELECT * FROM ui_notes WHERE n=?", (n,)).fetchone()

    @staticmethod
    def _row(r) -> dict | None:
        if r is None:
            return None
        n, ts, user, role, page, tab, key, label, text, how, context, done, done_by, done_ts = tuple(r)
        return {"n": n, "ts": ts, "user": user, "role": role, "page": page, "tab": tab, "key": key, "label": label,
                "text": text, "how": how, "context": context, "done": bool(done), "done_by": done_by}


def post(h, hub, me, u, body):
    if getattr(hub, "ui_notes", None) is None:
        hub.ui_notes = UiNotes(hub)
    notes, what = hub.ui_notes, u.path[len("/api/notes/"):]
    if what == "add":
        r = notes.add(me, body)
    elif what == "list":
        r = notes.list(me, str(body.get("status") or "open"))
    elif what == "done":
        r = notes.done(me, body.get("n"), body.get("done"))
    else:
        return h.json({"ok": False, "error": "Unknown endpoint."}, 404)
    return h.json(r, 200 if r.get("ok") else 403 if str(r.get("error", "")).startswith("Your role") else 400)

"""Doctor mode's items and notes in the hub's SQLite (the same file and lock as history and audit)."""
from __future__ import annotations

import json
import uuid

ITEM_COLS = ("id", "no", "session", "kind", "ts", "duration_s", "bytes", "machine", "who", "how", "source",
             "has_sound", "file", "telemetry", "callers", "state")
NOTE_COLS = ("id", "item", "ts", "who", "text", "text_state", "file", "offset_s", "state")
SCHEMA = """
CREATE TABLE IF NOT EXISTS doctor_items(id TEXT PRIMARY KEY, no INTEGER, session TEXT, kind TEXT, ts REAL,
    duration_s REAL, bytes INTEGER, machine TEXT, who TEXT, how TEXT, source TEXT, has_sound INTEGER, file TEXT,
    telemetry TEXT, callers TEXT, state TEXT);
CREATE INDEX IF NOT EXISTS doctor_items_ts ON doctor_items(ts);
CREATE TABLE IF NOT EXISTS doctor_notes(id TEXT PRIMARY KEY, item TEXT, ts REAL, who TEXT, text TEXT,
    text_state TEXT, file TEXT, offset_s REAL, state TEXT);
CREATE INDEX IF NOT EXISTS doctor_notes_item ON doctor_notes(item);
"""


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Store:
    """Item states: "recording", "ok", "failed", "deleted". Note states: "ok", "deleted"."""

    def __init__(self, db, lock):
        self.db, self.lock = db, lock
        with self.lock:
            self.db.executescript(SCHEMA)
            # a hub restart mid-recording leaves rows that will never finish
            self.db.execute("UPDATE doctor_items SET state='failed' WHERE state='recording'")
            self.db.commit()

    # ---- items
    def add_item(self, **f) -> dict:
        with self.lock:
            no = (self.db.execute("SELECT MAX(no) FROM doctor_items").fetchone()[0] or 0) + 1
            row = {"id": f.get("id") or new_id(), "no": no, "duration_s": None, "bytes": 0, "has_sound": 0,
                   "file": None, "telemetry": None, "callers": [], "state": "ok", **f}
            vals = [json.dumps(row[c]) if c in ("telemetry", "callers") else row[c] for c in ITEM_COLS]
            self.db.execute(f"INSERT INTO doctor_items VALUES ({','.join('?' * len(ITEM_COLS))})", vals)
            self.db.commit()
        return self.item(row["id"])

    def set_item(self, item_id: str, **f) -> None:
        if not f:
            return
        with self.lock:
            self.db.execute(f"UPDATE doctor_items SET {', '.join(k + '=?' for k in f)} WHERE id=?",
                            [*f.values(), item_id])
            self.db.commit()

    @staticmethod
    def _item(r) -> dict:
        d = dict(zip(ITEM_COLS, r))
        d["telemetry"] = json.loads(d["telemetry"]) if d["telemetry"] else None
        d["callers"] = json.loads(d["callers"]) if d["callers"] else []
        d["has_sound"] = bool(d["has_sound"])
        return d

    def item(self, item_id: str, deleted=False) -> dict | None:
        with self.lock:
            r = self.db.execute(f"SELECT {','.join(ITEM_COLS)} FROM doctor_items WHERE id=?", (item_id,)).fetchone()
        d = self._item(r) if r else None
        return d if d and (deleted or d["state"] != "deleted") else None

    def item_by_no(self, no: int) -> dict | None:
        with self.lock:
            r = self.db.execute(f"SELECT {','.join(ITEM_COLS)} FROM doctor_items WHERE no=? AND state!='deleted'",
                                (no,)).fetchone()
        return self._item(r) if r else None

    def newest(self, session: str, since: float) -> dict | None:
        """The session's newest item that is no older than `since` (for a note with no item named)."""
        with self.lock:
            r = self.db.execute(f"SELECT {','.join(ITEM_COLS)} FROM doctor_items WHERE session=? AND ts>=? "
                                "AND state IN ('ok','recording') ORDER BY ts DESC, no DESC LIMIT 1",
                                (session, since)).fetchone()
        return self._item(r) if r else None

    def items(self, limit=80) -> list[dict]:
        with self.lock:
            rows = self.db.execute(f"SELECT {','.join(ITEM_COLS)} FROM doctor_items WHERE state!='deleted' "
                                   "ORDER BY ts DESC, no DESC LIMIT ?", (limit,)).fetchall()
            ids = [r[0] for r in rows]
            notes = self.db.execute(
                f"SELECT {','.join(NOTE_COLS)} FROM doctor_notes WHERE state='ok' AND item IN "
                f"({','.join('?' * len(ids))}) ORDER BY ts", ids).fetchall() if ids else []
        by_item: dict[str, list] = {}
        for n in notes:
            by_item.setdefault(n[1], []).append(dict(zip(NOTE_COLS, n)))
        out = []
        for r in rows:
            d = self._item(r)
            d["notes"] = by_item.get(d["id"], [])
            out.append(d)
        return out

    # ---- notes
    def add_note(self, **f) -> dict:
        row = {"id": f.get("id") or new_id(), "text": "", "text_state": "typed", "file": None, "offset_s": None,
               "state": "ok", **f}
        with self.lock:
            self.db.execute(f"INSERT INTO doctor_notes VALUES ({','.join('?' * len(NOTE_COLS))})",
                            [row[c] for c in NOTE_COLS])
            self.db.commit()
        return row

    def set_note(self, note_id: str, **f) -> None:
        with self.lock:
            self.db.execute(f"UPDATE doctor_notes SET {', '.join(k + '=?' for k in f)} WHERE id=?",
                            [*f.values(), note_id])
            self.db.commit()

    def note(self, note_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute(f"SELECT {','.join(NOTE_COLS)} FROM doctor_notes WHERE id=? AND state='ok'",
                                (note_id,)).fetchone()
        return dict(zip(NOTE_COLS, r)) if r else None

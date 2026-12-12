"""Learning log, hub side. Contract: docs/learnings/FORMAT.md section 3 (branch hung/learnings); design:
docs/design-memos/learning-log/SYNTHESIS.md.

jarvis builds the findings into a bundle and copies it to host-pi in one swap (tools/learnings/bundle.py and
sync_learnings.sh); the hub only reads it. In data_dir (env FRED_LEARNINGS, default /var/lib/fred-hub/learnings):
    bundle.json          {"built", "findings": [...], "held_back": [{"id", "reason"}], "gaps"}
    sync.json            {"synced", "interval_s", "paused", "error", "held_back"}
    files/<name>         small evidence files, always served as plain text
    charts/<name>.html   chart pages, served by hub.py with SANDBOX_CSP instead of the hub's policy
The hub keeps in its own SQLite: Keep, Flag and Pin marks (admin only, each also written to `audit`), the view log
(tab and finding opens, posted by the page) and short notes (operators and admins). The jarvis sync reads marks and
notes back through GET /api/learnings/marks and /api/learnings/notes.
Standard library, plus the `markdown` package when it is installed (else a body is shown as plain paragraphs).
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import threading
from pathlib import Path

GROUPS = ("models", "cluster", "proc", "fred", "voice", "pis")    # FORMAT.md section 1, `group`
MARKS = ("keep", "flag", "pick")                                   # Keep, Flag, Pin (pick = a report pick)
VIEWS = ("tab", "finding")
NOTE_MAX = 280
NOTES_SHOWN = 50
STALE_TIMER_S = 3600          # copied by the 15-minute timer (interval_s > 0): Stale after 1 h
STALE_MANUAL_S = 86400        # copied by hand (interval_s 0): Stale after 24 h
SERVE_MAX = 1 << 20           # evidence files and chart pages are at most 200 KB by contract
TEXT = "text/plain; charset=utf-8"
NO_COPY = "No copy from jarvis yet"
ID_RE = re.compile(r"L-[0-9]{3}")
NAME_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")             # no slash, no leading dot: no "..", no hidden file
BLANK = {"keep": False, "flag": False, "pick": None, "changed": False, "by": None, "at": None}

# Private details: copied from tools/learnings/lint.py privacy_problems() (branch hung/learnings; the hub can't import
# it). Keep the two in step: notes are read back to jarvis, so the hub refuses whatever the lint refuses.
IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")
TAILNET = re.compile(r"\.ts\.net\b|tail[0-9a-f]{6}", re.I)
KEYLIKE = re.compile(r"\b(sk-|tskey-|ghp_|gho_|github_pat_|xox[bpa]-)[A-Za-z0-9_-]{8,}|-----BEGIN [A-Z ]*KEY|"
                     r"\b[0-9a-f]{40,}\b|\b[A-Za-z0-9+/]{48,}={0,2}")
SECRET_WORD = re.compile(r"\b(password|passwd|passphrase|api[_ -]?key|secret)\s*[:=]", re.I)
PRIVATE_PATH = re.compile(r"/\.claude/|\bmodulo\b", re.I)
MCQ = re.compile(r"\(A\).{0,400}\(B\).{0,400}\(C\)", re.S)          # a pasted multiple-choice (GPQA) question


def _private_ip(m: re.Match) -> bool:
    a, b, c, d = (int(x) for x in m.groups())
    return max(a, b, c, d) <= 255 and not ((a, b, c) == (10, 0, 0) and 1 <= d <= 5)   # the wired switch is public


def privacy_problems(text: str) -> list[str]:
    """The private details in the text, in plain words (without repeating them); empty when there are none."""
    checks = ((any(_private_ip(m) for m in IPV4.finditer(text)), "an IP address"),
              (EMAIL.search(text), "an email address"),
              (TAILNET.search(text), "a tailnet host name"),
              (KEYLIKE.search(text), "something that looks like a key or token"),
              (SECRET_WORD.search(text), "a password or secret label"),
              (PRIVATE_PATH.search(text), "a private path"),
              (MCQ.search(text), "what looks like a pasted test question"))
    return [words for hit, words in checks if hit]


# ------------------------------------------------------------------ finding bodies
def plain_html(text: str) -> str:
    """The text as escaped paragraphs (used when the markdown package is missing)."""
    return "".join(f"<p>{html.escape(p.strip())}</p>" for p in re.split(r"\n\s*\n", text or "") if p.strip())


_TAG = re.compile(r"<(a|img)\s[^>]*>")
_URL_ATTR = re.compile(r'\s(href|src)="([^"]*)"')
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*:")


def _clean_tag(m: re.Match) -> str:
    """A link keeps only a web or same-site target (web links open in a new tab and send no address); an image keeps
    only a same-site source. Any other target (javascript:, data:, mailto:) is dropped."""
    web = False

    def check(a: re.Match) -> str:
        nonlocal web
        url = re.sub(r"[\x00-\x20\x7f]+", "", html.unescape(a.group(2))).lower()
        is_web = url.startswith(("http://", "https://", "//"))
        if (not is_web and _SCHEME.match(url)) or (a.group(1) == "src" and is_web):
            return ""
        web = web or is_web
        return a.group(0)

    tag = _URL_ATTR.sub(check, m.group(0))
    return tag[:-1] + ' rel="noopener noreferrer" target="_blank">' if web else tag


def _renderer():
    """A function: markdown body -> HTML safe to put in the hub's page. Raw HTML in the file shows as text."""
    try:
        import markdown
        md = markdown.Markdown(extensions=["tables"])
        md.preprocessors.deregister("html_block")     # Python-Markdown 3's documented way to escape raw HTML
        md.inlinePatterns.deregister("html")
    except (ImportError, KeyError, ValueError):
        return plain_html
    return lambda text: _TAG.sub(_clean_tag, md.reset().convert(text)) if text else ""


def _epoch(text) -> float | None:
    """Seconds since 1970 from an ISO time; a time without a zone is local time (jarvis and host-pi share one)."""
    try:
        return dt.datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ the learning log
class Learnings:
    def __init__(self, hub, data_dir) -> None:
        self.hub = hub
        self.data_dir = Path(data_dir)       # read on every call: the practice hub points it elsewhere after start
        self._lock = threading.Lock()
        self._cache: tuple | None = None     # (bundle.json's identity, the bundle with every body rendered)
        with hub.db_lock:
            hub.db.executescript("""
                CREATE TABLE IF NOT EXISTS learn_marks(id TEXT, mark TEXT, on_ INTEGER, user TEXT, ts REAL,
                                                       checksum TEXT, PRIMARY KEY(id, mark));
                CREATE TABLE IF NOT EXISTS learn_views(ts REAL, user TEXT, role TEXT, what TEXT, id TEXT);
                CREATE TABLE IF NOT EXISTS learn_notes(n INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, user TEXT,
                                                       role TEXT, grp TEXT, text TEXT);
            """)

    # --- reading the copy from jarvis
    def _bundle(self) -> tuple[dict | None, str | None]:
        """(bundle, problem). bundle.json is read again only when it changes (another file, size or time)."""
        path = Path(self.data_dir) / "bundle.json"
        try:
            st = path.stat()
        except OSError:
            return None, NO_COPY
        key = (str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        with self._lock:
            cached = self._cache
        if cached and cached[0] == key:
            return cached[1], None
        try:
            raw = json.loads(path.read_bytes())
            findings = [f for f in raw["findings"] if isinstance(f, dict) and isinstance(f.get("id"), str)]
        except (OSError, ValueError, KeyError, TypeError):
            if cached and cached[0][0] == str(path):
                return cached[1], "The newest copy could not be read; showing the last good one"
            return None, "The copy on host-pi could not be read"
        render = _renderer()
        for f in findings:
            body = f.get("body") if isinstance(f.get("body"), str) else ""
            try:
                f["body_html"] = render(body)
            except Exception:                  # one odd body must not hide the whole log
                f["body_html"] = plain_html(body)
        held = raw.get("held_back")
        bundle = {"built": raw.get("built"), "findings": findings, "by_id": {f["id"]: f for f in findings},
                  "held_back": held if isinstance(held, list) else [], "gaps": raw.get("gaps")}
        with self._lock:
            self._cache = (key, bundle)
        return bundle, None

    def findings(self) -> list:
        """Every finding in the copy from jarvis ([] without one); the same list until the copy changes."""
        bundle, _ = self._bundle()
        return bundle["findings"] if bundle else []

    def _sync(self, bundle: dict | None, problem: str | None) -> dict:
        """How old the copy is and how the last copy went (sync.json, written by the sync on jarvis)."""
        s, unreadable = {}, None
        try:
            s = json.loads((Path(self.data_dir) / "sync.json").read_bytes())
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            unreadable = "The sync record on host-pi could not be read"
        if not isinstance(s, dict):
            s, unreadable = {}, "The sync record on host-pi could not be read"
        err = s.get("error")
        err = err.strip()[:300] if isinstance(err, str) and err.strip() else None
        if err and privacy_problems(err):
            err = "The last copy failed; its message names a private address or key, so it is shown only on jarvis"
        synced = (s.get("synced") or bundle.get("built")) if bundle else None   # no sync record: the build time
        synced = synced if isinstance(synced, str) else None
        ts = _epoch(synced)
        age = None if ts is None else max(0, round(self.hub.clock() - ts))
        interval = s.get("interval_s") if type(s.get("interval_s")) in (int, float) else 0
        held = s.get("held_back")
        if type(held) is not int:
            held = len(bundle["held_back"]) if bundle else 0
        return {"synced": synced, "age_s": age,
                "stale": age is None or age > (STALE_TIMER_S if interval > 0 else STALE_MANUAL_S),
                "paused": bool(s.get("paused")), "error": "; ".join(x for x in (problem, unreadable, err) if x) or None,
                "held_back": held, "interval_s": interval}

    def _mark_state(self, bundle: dict | None) -> dict:
        """{id: {"keep", "flag", "pick", "changed", "by", "at", "checksum"}} for every finding that has a mark.
        checksum = the file's checksum when it was last kept; changed = None when the finding is not in this copy."""
        with self.hub.db_lock:
            rows = self.hub.db.execute("SELECT id, mark, on_, user, ts, checksum FROM learn_marks").fetchall()
        by_id = bundle["by_id"] if bundle else {}
        out: dict[str, dict] = {}
        for fid, mark, on, user, ts, checksum in rows:
            m = out.setdefault(fid, {**BLANK, "checksum": None})
            m[mark] = bool(on)
            if mark == "keep":
                m["checksum"] = checksum
            if m["at"] is None or ts >= m["at"]:
                m["by"], m["at"] = user, ts
        for fid, m in out.items():
            f = by_id.get(fid)
            now = f.get("checksum") if f else None
            m["changed"] = bool(m["keep"] and now and m["checksum"] and now != m["checksum"]) if f else None
        return out

    def _notes(self, newest_first: bool, limit: int | None = None) -> list[dict]:
        sql = "SELECT n, ts, user, role, grp, text FROM learn_notes ORDER BY n " + ("DESC" if newest_first else "ASC")
        with self.hub.db_lock:
            rows = self.hub.db.execute(sql + (" LIMIT ?" if limit else ""), (limit,) if limit else ()).fetchall()
        return [dict(zip(("n", "ts", "user", "role", "group", "text"), r)) for r in rows]

    # --- GET /api/learnings (every role)
    def payload(self, me: dict) -> dict:
        bundle, problem = self._bundle()
        findings = bundle["findings"] if bundle else []
        state = self._mark_state(bundle)
        marks = {f["id"]: {k: (state.get(f["id"]) or BLANK)[k] for k in BLANK} for f in findings}
        return {"findings": list(findings), "marks": marks, "sync": self._sync(bundle, problem),
                "notes": self._notes(newest_first=True, limit=NOTES_SHOWN),
                "gaps": bundle.get("gaps") if bundle else None,
                "can_mark": me.get("role") == "admin", "can_note": me.get("role") in ("admin", "operator")}

    # --- POST /api/learnings/mark (admin only)
    def mark(self, me: dict, fid, mark, on) -> dict:
        """Keep, Flag or Pin. Keep stores the file's checksum: when the finding changes on jarvis, the mark shows
        changed until it is kept again (posting on: true again stores the new checksum)."""
        action = f"learn-{mark}" if mark in MARKS else "learn-mark"
        what = f"{str(fid)[:12]} {'on' if on is True else 'off'}"
        if me.get("role") != "admin":
            self.hub._audit(me, "learnings", action, False, f"{what}: not allowed for role")
            return {"ok": False, "error": f"Your role ({me.get('role')}) may not keep, flag or pin findings."}
        if mark not in MARKS:
            return {"ok": False, "error": "Unknown mark: use keep, flag or pick."}
        if not isinstance(on, bool):
            return {"ok": False, "error": "Say on or off (true or false)."}
        bundle, _ = self._bundle()
        f = bundle["by_id"].get(fid) if bundle and isinstance(fid, str) else None
        if f is None:
            return {"ok": False, "error": f"No finding {str(fid)[:12]} in the copy on host-pi."}
        with self.hub.db_lock:
            self.hub.db.execute("INSERT OR REPLACE INTO learn_marks VALUES (?,?,?,?,?,?)",
                                (fid, mark, int(on), me.get("user"), self.hub.clock(), f.get("checksum")))
            self.hub.db.commit()
        self.hub._audit(me, "learnings", action, True, what)
        m = self._mark_state(bundle)[fid]
        return {"ok": True, "id": fid, "mark": mark, "on": on, "marks": {k: m[k] for k in BLANK}}

    # --- POST /api/learnings/view (any role, the kiosk too)
    def view(self, me: dict, what, fid=None) -> dict:
        """The view log: the page posts one line when the tab or a finding is opened (scripts' reads don't count)."""
        if what not in VIEWS:
            return {"ok": False, "error": "Say what was opened: tab or finding."}
        if what == "finding" and not (isinstance(fid, str) and ID_RE.fullmatch(fid)):
            return {"ok": False, "error": "Which finding? Give its id, like L-001."}
        with self.hub.db_lock:
            self.hub.db.execute("INSERT INTO learn_views VALUES (?,?,?,?,?)",
                                (self.hub.clock(), me.get("user"), me.get("role"), what,
                                 fid if what == "finding" else None))
            self.hub.db.commit()
        return {"ok": True}

    # --- POST /api/learnings/note (operators and admins)
    def note(self, me: dict, text, group=None) -> dict:
        if me.get("role") not in ("admin", "operator"):
            self.hub._audit(me, "learnings", "learn-note", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me.get('role')}) may not add notes."}
        text = text.strip() if isinstance(text, str) else ""
        group = group or ""
        if not text:
            return {"ok": False, "error": "Write the note first."}
        if len(text) > NOTE_MAX:
            return {"ok": False, "error": f"Too long: {len(text)} characters; keep it to {NOTE_MAX}."}
        if group not in ("",) + GROUPS:
            return {"ok": False, "error": "Unknown group."}
        problems = privacy_problems(text)
        if problems:
            return {"ok": False, "error": f"Not saved: it has {', '.join(problems)}. Leave private details out."}
        now = self.hub.clock()
        with self.hub.db_lock:
            n = self.hub.db.execute("INSERT INTO learn_notes(ts, user, role, grp, text) VALUES (?,?,?,?,?)",
                                    (now, me.get("user"), me.get("role"), group, text)).lastrowid
            self.hub.db.commit()
        self.hub._audit(me, "learnings", "learn-note", True, f"note {n}" + (f" in {group}" if group else ""))
        return {"ok": True, "note": {"n": n, "ts": now, "user": me.get("user"), "role": me.get("role"),
                                     "group": group, "text": text}}

    # --- GET /api/learnings/marks and /api/learnings/notes (admin: the jarvis sync reads them back)
    def marks(self, me: dict) -> dict:
        """{"ok": true, "marks": {id: {"keep", "flag", "pick", "changed", "by", "at", "checksum"}}}, marked ids only."""
        if me.get("role") != "admin":
            return {"ok": False, "error": "Only an admin may read the marks."}
        return {"ok": True, "marks": self._mark_state(self._bundle()[0])}

    def notes(self, me: dict) -> dict:
        """{"ok": true, "notes": [{"n", "ts", "user", "role", "group", "text"}, ...]}, every note, oldest first."""
        if me.get("role") != "admin":
            return {"ok": False, "error": "Only an admin may read all notes."}
        return {"ok": True, "notes": self._notes(newest_first=False)}

    # --- GET /learnings/file/<name> and /learnings/chart/<name>.html
    def _read(self, folder: str, name) -> bytes | None:
        """A file directly inside data_dir/<folder>, by a plain name. None for anything else: no paths, no hidden
        files, no links that lead out of the folder."""
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            return None
        try:
            root = (Path(self.data_dir) / folder).resolve()
            path = (root / name).resolve()
            if path.parent != root or not path.is_file() or path.stat().st_size > SERVE_MAX:
                return None
            return path.read_bytes()
        except (OSError, RuntimeError):
            return None

    def file(self, name) -> tuple[bytes, str] | None:
        """An evidence file, always as plain text: nothing copied from jarvis runs in the hub's own pages."""
        data = self._read("files", name)
        return None if data is None else (data, TEXT)

    def chart(self, name) -> bytes | None:
        """A chart page; hub.py sends it with the sandbox policy (SANDBOX_CSP) instead of the hub's."""
        if not isinstance(name, str) or not name.endswith(".html"):
            return None
        return self._read("charts", name)

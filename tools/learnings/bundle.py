#!/usr/bin/env python3
"""FrED learning log: build the bundle that sync_learnings.sh copies to host-pi (docs/learnings/FORMAT.md section 2).

  python3 tools/learnings/bundle.py <out_dir> [--dir <findings folder>] [--state-dir <folder holding gaps.json>]

Every finding is linted. One with errors is held back (listed with its reason); a privacy problem in any finding
stops the whole bundle and nothing is written. Small text evidence files that pass the privacy check are copied into
files/, self-contained chart pages into charts/; everything else is shown as a path on jarvis.
Exit 0 = built (some findings may be held back), 1 = could not build, 2 = privacy problem (nothing written).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.learnings import findings as F  # noqa: E402
from tools.learnings import lint as L  # noqa: E402

REPO_URL = "https://github.com/hqh-mit/fred-copilot/blob/main/"
MAX_COPY = 200 * 1024                          # evidence copies and chart pages (the hub serves up to 1 MiB)
BUNDLE_NAMES = ("bundle.json", "sync.json", "files", "charts")
# A finding's keys in bundle.json, in this order (as in fleet/tests/fixtures/learnings); any other key follows.
FIRST_KEYS = ("id", "group", "kind", "title", "value", "method", "claim", "date", "date_label", "status", "tags",
              "report", "state", "written_by", "noticed_by", "why", "note", "replaced_by")
LATER_KEYS = ("thread", "evidence", "history", "body", "chart", "checksum")

# Chart pages: what makes a page reach outside itself, or lean on the colours of the app it was drawn in.
WEB_LINK = re.compile(r"\bhttps?:", re.I)                       # allowed only as http://www.w3.org/ (namespaces)
LOADS = [re.compile(r"""\bsrc\s*=\s*["']?\s*(?![\s"'>#]|data:)""", re.I),     # <img src=...>, script src, el.src =
         re.compile(r"<link\b[^>]*\bhref\s*=", re.I),                              # stylesheets, icons
         re.compile(r"""url\(\s*["']?\s*(?![\s"')#]|data:)"""),                    # CSS url(...) (not #id, data:)
         re.compile(r"@import\b", re.I),
         re.compile(r"\bfetch\s*\(|\bXMLHttpRequest\b|\bWebSocket\b|\bEventSource\b|\bimportScripts\b")]
THEME_VAR = re.compile(r"var\(\s*(--(?:chart-|foreground)[\w-]*)\s*([,)])")


class Parser(argparse.ArgumentParser):
    def error(self, message):            # exit 1, not argparse's 2: here 2 means a privacy problem
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: {message}\n")


def tilde(path: str) -> str:
    """A path under the home folder shown as ~/... (the home folder's name stays off the hub)."""
    home = os.path.expanduser("~").rstrip("/")
    if home and (path == home or path.startswith(home + "/")):
        return "~" + path[len(home):]
    return path


def safe_name(name: str) -> str:
    """A name the hub will serve: [A-Za-z0-9._-]+, never starting with a dot."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "file"


def unique(name: str, used: set) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    out, n = name, 2
    while out.lower() in used:
        out = f"{stem}-{n}" + (f".{ext}" if ext else "")
        n += 1
    used.add(out.lower())
    return out


def small_text(path: Path) -> tuple[bytes | None, str]:
    """(the bytes, "") for a text file of at most 200 KB, else (None, why not)."""
    try:
        if not path.is_file():
            return None, "not a file"
        if path.stat().st_size > MAX_COPY:
            return None, "over 200 KB"
        raw = path.read_bytes()
    except OSError as e:
        return None, f"can't be read ({e.strerror})"
    if len(raw) > MAX_COPY:
        return None, "over 200 KB"
    if b"\0" in raw:
        return None, "not text"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not text"
    return raw, ""


def chart_problem(text: str) -> str | None:
    """Why a chart page can't be copied, or None: it must link nothing outside itself and define its own colours."""
    for m in WEB_LINK.finditer(text):
        if not text.startswith("http://www.w3.org/", m.start()):
            return "it links to the internet"
    if any(rx.search(text) for rx in LOADS):
        return "it loads other files"
    for m in THEME_VAR.finditer(text):
        if m.group(2) == ")" and not re.search(re.escape(m.group(1)) + r"\s*:", text):
            return f"it uses the colour {m.group(1)} without defining it"
    if L.privacy_problems(text):
        return "it failed the privacy check"
    return None


class Builder:
    """Builds the bundle in memory; write() puts it on disk only when nothing failed the privacy check."""

    def __init__(self, root: Path, state_dir: Path):
        self.root, self.state_dir = root, state_dir
        self.files: dict[str, bytes] = {}      # name under files/  -> bytes
        self.charts: dict[str, bytes] = {}     # name under charts/ -> bytes
        self.used: set = set()
        self.privacy: list[tuple[str, str]] = []
        self.notes: list[str] = []             # printed after the build (what stayed on jarvis and why)
        self.bundle: dict = {}

    def evidence(self, fid: str, e: dict) -> dict:
        e = dict(e)
        path = str(e.get("path", ""))
        if path.startswith("repo:"):
            rp = path[len("repo:"):].strip().lstrip("/")
            e.update(path=rp, where="repo", url=REPO_URL + quote(rp, safe="/#"))
            return e
        if path.startswith("thread:"):
            e.update(path=path[len("thread:"):].strip(), where="thread")
            return e
        full = Path(os.path.expanduser(path))
        e["path"] = tilde(str(full))
        raw, why = small_text(full)
        if raw is not None and L.privacy_problems(raw.decode("utf-8")):
            raw = None
            self.notes.append(f"{fid}: {full.name} stays on jarvis (it failed the privacy check)")
        if raw is None:
            e["where"] = "jarvis"
            return e
        name = unique(f"{fid}-{safe_name(full.name)}", self.used)
        self.files[name] = raw                 # the bytes that were checked, not a second read
        e.update(where="copy", file=name)
        return e

    def chart(self, fid: str, ch: dict) -> dict:
        ch = dict(ch)
        page = ch.get("page")
        if not page:
            return ch
        full = Path(os.path.expanduser(str(page)))
        ch["page"] = tilde(str(full))
        raw, why = small_text(full)
        if raw is not None:
            why = chart_problem(raw.decode("utf-8")) or ""
        if why:
            self.notes.append(f"{fid}: chart page {full.name} not copied ({why})")
            return ch
        name = unique(f"{fid}-{safe_name(full.stem)}.html", self.used)
        self.charts[name] = raw
        ch["page_file"] = name
        return ch

    def finding(self, f: dict) -> dict:
        fid = f["id"]
        out: dict = {}
        for k in FIRST_KEYS:
            out[k] = F.display_date(str(f.get("date", ""))) if k == "date_label" else f.get(k, [] if k == "tags" else "")
        for k, v in f.items():
            if k not in out and k not in LATER_KEYS and k not in ("file", "error"):
                out[k] = v
        th = dict(f.get("thread") or {})
        th.setdefault("title", "")
        th.setdefault("date", "")
        th["date_label"] = F.display_date(str(th["date"]))
        out["thread"] = th
        out["evidence"] = [self.evidence(fid, e) for e in f.get("evidence") or []]
        out["history"] = [dict(h, date_label=F.display_date(str(h.get("date", "")))) for h in f.get("history") or []]
        out["body"] = f.get("body", "")
        if f.get("chart"):
            out["chart"] = self.chart(fid, f["chart"])
        out["checksum"] = f.get("checksum", "")
        return out

    def gaps(self):
        """gaps.json from tools/learnings/gaps.py, paths shown with ~; an entry that fails the privacy check is left out."""
        p = self.state_dir / "gaps.json"
        if not p.is_file():
            return None
        try:
            g = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            self.notes.append(f"gaps.json not read ({e})")
            return None
        if not isinstance(g, dict):
            self.notes.append("gaps.json is not an object; left out")
            return None
        rest = {k: v for k, v in g.items() if k != "files"}
        if L.privacy_problems(json.dumps(rest, ensure_ascii=False, default=str)):
            self.notes.append("gaps.json failed the privacy check; left out")
            return None
        files, dropped = [], 0
        for item in g.get("files") or []:
            if not isinstance(item, dict):
                continue
            item = dict(item)
            if isinstance(item.get("path"), str):
                item["path"] = tilde(item["path"])
            if L.privacy_problems(json.dumps(item, ensure_ascii=False, default=str)):
                dropped += 1
                continue
            files.append(item)
        if dropped:
            self.notes.append(f"gaps: {dropped} file{'s' if dropped > 1 else ''} left out (privacy check)")
        return dict(rest, files=files)

    def build(self) -> dict:
        seen: dict = {}
        kept, held = [], []
        for f in F.load_all(self.root):
            fid = f.get("id", "?")
            try:
                probs = L.lint_finding(f, seen)
            except Exception as e:             # a value the lint can't handle holds that finding back, not the copy
                probs = [("error", f"the lint could not check it ({e})")]
            self.privacy += [(fid, m) for level, m in probs if level == "privacy"]
            errors = [m for level, m in probs if level == "error"]
            if errors:
                held.append({"id": fid, "reason": "; ".join(errors)})
            else:
                kept.append(f)
        findings = [self.finding(f) for f in kept] if not self.privacy else []
        self.bundle = {"built": datetime.now().isoformat(timespec="seconds"), "findings": findings,
                       "held_back": held, "gaps": self.gaps() if not self.privacy else None}
        return self.bundle

    def write(self, out: Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        for name in BUNDLE_NAMES:              # an earlier bundle in the same folder is replaced whole
            p = out / name
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            elif p.exists() or p.is_symlink():
                p.unlink()
        for sub, items in (("files", self.files), ("charts", self.charts)):
            (out / sub).mkdir()
            for name, raw in items.items():
                (out / sub / name).write_bytes(raw)
        text = json.dumps(self.bundle, ensure_ascii=False, indent=1, default=str) + "\n"
        (out / "bundle.json").write_text(text, encoding="utf-8")


def check_out(out: Path) -> str | None:
    """The output folder must be new, empty, or hold only an earlier bundle (nothing else is ever deleted)."""
    if out.exists() and not out.is_dir():
        return f"{out} exists and is not a folder"
    if out.is_dir():
        other = sorted(p.name for p in out.iterdir() if p.name not in BUNDLE_NAMES)
        if other:
            return f"{out} holds other files ({', '.join(other[:5])}); give an empty folder"
    return None


def make(out: Path, root: Path, state_dir: Path) -> int:
    why = check_out(out)
    if why or not root.is_dir():
        print(f"bundle: {why or f'no findings folder at {root}'}", file=sys.stderr)
        return 1
    b = Builder(root, state_dir)
    bundle = b.build()
    if b.privacy:
        for fid, msg in b.privacy:
            print(f"PRIVACY {fid}: {msg}", file=sys.stderr)
        print("bundle: stopped by the privacy check, nothing was written. Fix the finding "
              "(python3 tools/learnings/lint.py shows it).", file=sys.stderr)
        return 2
    b.write(out)
    for h in bundle["held_back"]:
        print(f"HELD    {h['id']}: {h['reason']}")
    for note in b.notes:
        print(f"NOTE    {note}")
    print(f"bundle: {len(bundle['findings'])} findings, {len(bundle['held_back'])} held back, "
          f"{len(b.files)} files, {len(b.charts)} chart pages -> {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = Parser(prog="bundle.py", description="Build the learning-log bundle for the hub (docs/learnings/FORMAT.md §2).")
    ap.add_argument("out_dir", help="an empty or new folder (or one holding an earlier bundle)")
    ap.add_argument("--dir", help="findings folder (default: docs/learnings, or $FRED_FINDINGS)")
    ap.add_argument("--state-dir", help="folder with gaps.json (default: .state, or $FRED_LEARNINGS_STATE)")
    a = ap.parse_args(argv)
    root = Path(a.dir).expanduser() if a.dir else F.FINDINGS_DIR
    state = Path(a.state_dir).expanduser() if a.state_dir else F.STATE_DIR
    return make(Path(a.out_dir).expanduser(), root, state)


if __name__ == "__main__":
    sys.exit(main())

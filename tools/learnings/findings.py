"""FrED learning log: the finding file format (shared by log.py, lint.py, bundle.py, report_pack.py, gaps.py).

One file per finding, docs/learnings/L-<nnn>.md: a TOML header between "+++" lines, then an optional markdown body.
Read with tomllib; written by write_finding() below (a small writer for this schema only). See docs/learnings/FORMAT.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                      # the learnings checkout (~/fred-learnings)
FINDINGS_DIR = Path(os.environ.get("FRED_FINDINGS", ROOT / "docs" / "learnings"))
STATE_DIR = Path(os.environ.get("FRED_LEARNINGS_STATE", ROOT / ".state"))   # machine output, not committed

GROUPS = {"models": "Models", "cluster": "Pi cluster", "proc": "Processors, heat",
          "fred": "FrED and safety", "voice": "Voice and UI", "pis": "Pis and method"}
TAGS = ("processors", "function calling", "headless", "voice", "ui")
KINDS = ("measured", "decision", "gotcha", "dead end", "open question")
STATUSES = ("current", "open", "dead end")
METHODS = ("Pi", "jarvis", "real FrED", "Simulated", "Calculated", "web", "Decided")
WORDS = ("Decided", "Trap", "Dead end", "Open", "Works", "Fails")   # the value slot when there is no number
REPORT = ("", "rationale", "evidence", "data")
ID_RE = re.compile(r"^L-\d{3}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")
TITLE_MAX, CLAIM_MAX, VALUE_MAX = 40, 90, 18

# Order of keys when writing (anything else is kept, after these).
TOP_KEYS = ("id", "group", "kind", "title", "value", "method", "claim", "date", "status", "tags", "report", "state",
            "written_by", "noticed_by", "why", "note", "replaced_by")


class FindingError(ValueError):
    pass


def finding_path(fid: str, root: Path | None = None) -> Path:
    return (root or FINDINGS_DIR) / f"{fid}.md"


def split_text(text: str) -> tuple[str, str]:
    """Return (toml header, markdown body)."""
    if not text.startswith("+++\n"):
        raise FindingError("a finding file must start with a '+++' line")
    end = text.find("\n+++", 4)
    if end < 0:
        raise FindingError("no closing '+++' line")
    head = text[4:end + 1]
    body = text[end + 4:].lstrip("\n")
    return head, body


def parse_text(text: str) -> dict:
    head, body = split_text(text)
    try:
        data = tomllib.loads(head)
    except tomllib.TOMLDecodeError as e:
        raise FindingError(f"header is not valid TOML: {e}") from e
    data["body"] = body.rstrip("\n")
    return data


def read_finding(path: Path) -> dict:
    raw = path.read_bytes()
    data = parse_text(raw.decode("utf-8"))
    data["checksum"] = hashlib.sha256(raw).hexdigest()[:12]
    data["file"] = str(path)
    return data


def load_all(root: Path | None = None) -> list[dict]:
    """Every finding, sorted by id. A file that can't be parsed comes back as {"id", "file", "error"}."""
    out = []
    for p in sorted((root or FINDINGS_DIR).glob("L-*.md")):
        try:
            out.append(read_finding(p))
        except (FindingError, UnicodeDecodeError) as e:
            out.append({"id": p.stem, "file": str(p), "error": str(e)})
    return out


# ------------------------------------------------------------------ writing
def _q(s) -> str:
    return json.dumps(str(s), ensure_ascii=False)          # TOML basic strings accept JSON-style escapes


def _val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_val(x) for x in v) + "]"
    return _q(v)


def to_text(f: dict) -> str:
    lines = ["+++"]
    keys = [k for k in TOP_KEYS if k in f] + sorted(k for k in f if k not in TOP_KEYS
                                                    and k not in ("thread", "evidence", "history", "chart", "body", "checksum", "file", "error"))
    for k in keys:
        v = f[k]
        if v is None or v == "" and k not in ("value",):
            continue
        lines.append(f"{k} = {_val(v)}")
    if f.get("thread"):
        lines += ["", "[thread]"] + [f"{k} = {_val(v)}" for k, v in f["thread"].items() if v not in (None, "")]
    for ev in f.get("evidence") or []:
        lines += ["", "[[evidence]]"] + [f"{k} = {_val(v)}" for k, v in ev.items() if v not in (None, "")]
    for h in f.get("history") or []:
        lines += ["", "[[history]]"] + [f"{k} = {_val(v)}" for k, v in h.items() if v not in (None, "")]
    if f.get("chart"):
        lines += ["", "[chart]"] + [f"{k} = {_val(v)}" for k, v in f["chart"].items() if v not in (None, "")]
    lines.append("+++")
    text = "\n".join(lines) + "\n"
    if f.get("body"):
        text += "\n" + f["body"].rstrip("\n") + "\n"
    return text


def write_finding(f: dict, root: Path | None = None, exclusive: bool = False) -> Path:
    """Write a finding. exclusive=True fails if the file already exists (how new ids are claimed)."""
    p = finding_path(f["id"], root)
    text = to_text(f)
    parse_text(text)                                        # never write a file we can't read back
    if exclusive:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        tmp = p.with_suffix(".md.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    return p


def display_date(d: str) -> str:
    """'2026-12-04 10:36' -> '4 Dec 10:36'; '2026-12-04' -> '4 Dec'."""
    m = DATE_RE.match(d or "")
    if not m:
        return d or ""
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    y, mo, da = d[:10].split("-")
    out = f"{int(da)} {months[int(mo) - 1]}"
    return out + (d[10:] if len(d) > 10 else "")

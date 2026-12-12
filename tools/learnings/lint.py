"""FrED learning log: the lint. Every write (log.py) and every copy to host-pi (bundle.py) runs it.

Levels: "privacy" (fails closed: the whole copy stops), "error" (the finding is refused or held back), "warn".
Usage: python3 tools/learnings/lint.py [file or folder ...]   exit 2 = privacy problem, 1 = errors, 0 = clean.
"""
from __future__ import annotations

import os
import re
import sys
import tomllib
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.learnings import findings as F  # noqa: E402

_CFG = tomllib.loads((Path(__file__).with_name("units.toml")).read_text(encoding="utf-8"))
UNITS = sorted(_CFG["units"], key=len, reverse=True)
BANNED = [b.lower() for b in _CFG["banned"]]

IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?!\d|\.\d)")   # "...20.log" counts too
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")
TAILNET = re.compile(r"\.ts\.net\b|tail[0-9a-f]{6}", re.I)
KEYLIKE = re.compile(r"\b(sk-|tskey-|ghp_|gho_|github_pat_|xox[bpa]-)[A-Za-z0-9_-]{8,}|-----BEGIN [A-Z ]*KEY|"
                     r"\b[0-9a-f]{40,}\b|\b[A-Za-z0-9+/]{48,}={0,2}")
SECRET_WORD = re.compile(r"\b(password|passwd|passphrase|api[_ -]?key|secret)\s*[:=]", re.I)
# Hung's private memory notes live in ~/.claude/ (a .claude folder directly in a home folder); a project's own
# .claude/worktrees/ checkouts are fine to cite.
PRIVATE_PATH = re.compile(r"(?<![\w.-])~/\.claude/|/home/[^/\s]+/\.claude/|\bmodulo\b", re.I)
MCQ = re.compile(r"\(A\).{0,400}\(B\).{0,400}\(C\)", re.S)          # a pasted multiple-choice (GPQA) question


def privacy_problems(text: str) -> list[str]:
    """Private details in any text: addresses, emails, tailnet names, keys, private paths, pasted test questions."""
    out = []
    for m in IPV4.finditer(text or ""):
        a, b, c, d = (int(x) for x in m.groups())
        if max(a, b, c, d) > 255:
            continue
        if (a, b, c) == (10, 0, 0) and 1 <= d <= 5:        # the wired switch, already in AGENTS.md
            continue
        out.append(f"IP address {m.group(0)}")
    if EMAIL.search(text or ""):
        out.append("an email address")
    if TAILNET.search(text or ""):
        out.append("a tailnet host name")
    if KEYLIKE.search(text or ""):
        out.append("something that looks like a key or token")
    if SECRET_WORD.search(text or ""):
        out.append("a password or secret label")
    if PRIVATE_PATH.search(text or ""):
        out.append("a private path (memory notes or a personal project)")
    if MCQ.search(text or ""):
        out.append("what looks like a pasted test question (GPQA questions must not be republished)")
    return out


def _tokens(s: str) -> list[str]:
    return re.findall(r"\S+", (s or "").lower())


def banned_forms(s: str) -> list[str]:
    toks = _tokens(s)
    return sorted({b for b in BANNED if b in toks or any(t.startswith(b) and b.endswith("/") for t in toks)})


def value_ok(value: str, kind: str) -> str | None:
    """None if the value is fine, else the reason."""
    v = (value or "").strip()
    if not v:
        return "value is empty: give a number with its unit, or one of " + ", ".join(F.WORDS)
    if len(v) > F.VALUE_MAX:
        return f"value is {len(v)} characters (at most {F.VALUE_MAX})"
    if v in F.WORDS:
        if kind == "measured" and v not in ("Works", "Fails"):
            return f"a measured finding needs a number (or Works / Fails), not '{v}'"
        return None
    if not re.search(r"\d", v):
        return "value has no number and is not one of " + ", ".join(F.WORDS)
    if "%" in v or "×" in v or re.search(r"\d+ of \d+", v):
        return None
    tail = re.sub(r"[)\].,]+$", "", v)
    if any(tail.endswith((" " + u) if u[0].isalnum() else u) or tail.endswith(" " + u) for u in UNITS):
        return None
    return f"value '{v}' has no unit from units.toml (tokens/s, °C, GB, min, ...)"


def lint_finding(f: dict, seen_titles: dict | None = None) -> list[tuple[str, str]]:
    """Problems with one finding (as read by findings.read_finding)."""
    p: list[tuple[str, str]] = []
    if f.get("error"):
        return [("error", f["error"])]
    fid = f.get("id", "")
    if not F.ID_RE.match(fid):
        p.append(("error", f"id '{fid}' is not L-<3 digits>"))
    if f.get("file") and Path(f["file"]).stem != fid:
        p.append(("error", f"file name {Path(f['file']).name} doesn't match id {fid}"))
    for key, allowed in (("group", tuple(F.GROUPS)), ("kind", F.KINDS), ("status", F.STATUSES), ("method", F.METHODS)):
        if f.get(key) not in allowed:
            p.append(("error", f"{key} '{f.get(key)}' is not one of: " + ", ".join(allowed)))
    if f.get("report", "") not in F.REPORT:
        p.append(("error", "report must be rationale, evidence or data (or left out)"))
    bad_tags = [t for t in f.get("tags", []) if t not in F.TAGS]
    if bad_tags:
        p.append(("error", f"unknown tags {bad_tags}; allowed: " + ", ".join(F.TAGS)))
    title, claim, value = f.get("title", ""), f.get("claim", ""), f.get("value", "")
    if not title:
        p.append(("error", "title is empty"))
    elif len(title) > F.TITLE_MAX:
        p.append(("error", f"title is {len(title)} characters (at most {F.TITLE_MAX}): '{title}'"))
    if not claim:
        p.append(("error", "claim is empty"))
    elif len(claim) > F.CLAIM_MAX:
        p.append(("error", f"claim is {len(claim)} characters (at most {F.CLAIM_MAX})"))
    why = value_ok(value, f.get("kind", ""))
    if why:
        p.append(("error", why))
    if value and value not in F.WORDS and re.search(r"\d", value) and value.lower() in title.lower():
        p.append(("error", "the title repeats the number; the number goes only in value"))
    for field in ("title", "claim", "value"):
        b = banned_forms(f.get(field, ""))
        if b:
            p.append(("error", f"{field} uses short forms {b}; write plain words"))
    if f.get("kind") == "open question" and f.get("status") != "open":
        p.append(("error", "an open question needs status = \"open\""))
    if f.get("kind") == "dead end" and f.get("status") != "dead end":
        p.append(("error", "a dead end needs status = \"dead end\""))
    rb = f.get("replaced_by", "")
    if rb and not F.ID_RE.match(rb):
        p.append(("error", f"replaced_by '{rb}' is not an id"))
    date = f.get("date", "")
    if not F.DATE_RE.match(date):
        p.append(("error", f"date '{date}' is not YYYY-MM-DD or YYYY-MM-DD HH:MM"))
    for h in f.get("history") or []:
        hd = h.get("date", "")
        if not F.DATE_RE.match(hd):
            p.append(("error", f"history date '{hd}' is not YYYY-MM-DD[ HH:MM]"))
        elif F.DATE_RE.match(date) and hd > date:
            p.append(("error", f"history entry {hd} is later than the current version ({date})"))
        if not (h.get("value") or h.get("claim")):
            p.append(("error", "a history entry needs a value or a claim"))
        if not h.get("why"):
            p.append(("error", "a history entry needs why it changed"))
    th = f.get("thread") or {}
    if not th.get("title"):
        p.append(("error", "[thread] title is missing (the thread that found it)"))
    ev = f.get("evidence") or []
    if f.get("kind") == "measured" and not ev:
        p.append(("error", "a measured finding needs at least one [[evidence]] entry"))
    for e in ev:
        path = e.get("path", "")
        if not e.get("label") or not path:
            p.append(("error", "every [[evidence]] needs a label and a path"))
            continue
        if path.startswith(("repo:", "thread:")):
            continue
        full = os.path.expanduser(path)
        if not os.path.isabs(full):
            p.append(("error", f"evidence path '{path}' must be absolute, ~/..., repo:<path> or thread:<title>"))
        elif not os.path.exists(full):
            p.append(("error", f"evidence file not found: {path}"))
    ch = f.get("chart")
    if ch:
        bars = ch.get("bars") or []
        if bars and not all(isinstance(b, list) and len(b) >= 2 and isinstance(b[1], (int, float)) for b in bars):
            p.append(("error", "chart bars must be [label, number] or [label, number, \"hi\"|\"base\"]"))
        if ch.get("page") and not os.path.exists(os.path.expanduser(ch["page"])):
            p.append(("error", f"chart page not found: {ch['page']}"))
        if not ch.get("caption"):
            p.append(("error", "a chart needs a caption saying where its numbers come from"))
    # privacy: every text field, every evidence label and path, the body
    texts = [str(f.get(k, "")) for k in F.TOP_KEYS] + [f.get("body", ""), str(th)]
    texts += [f"{e.get('label', '')} {e.get('path', '')}" for e in ev]
    texts += [str(h) for h in f.get("history") or []] + [str(ch or "")]
    for msg in privacy_problems("\n".join(texts)):
        p.append(("privacy", msg))
    if seen_titles is not None and title:
        key = title.lower()
        if key in seen_titles and seen_titles[key] != fid:
            p.append(("error", f"same title as {seen_titles[key]}: add a version there instead"))
        seen_titles.setdefault(key, fid)
    return p


def lint_all(root: Path | None = None) -> dict[str, list[tuple[str, str]]]:
    seen: dict = {}
    out = {}
    for f in F.load_all(root):
        out[f.get("id", "?")] = lint_finding(f, seen)
    return out


def main(argv: list[str]) -> int:
    paths = [Path(a) for a in argv] or [F.FINDINGS_DIR]
    worst = 0
    for path in paths:
        results = lint_all(path) if path.is_dir() else {path.stem: lint_finding(F.read_finding(path), {})}
        for fid, probs in results.items():
            for level, msg in probs:
                print(f"{level.upper():7s} {fid}: {msg}")
                worst = max(worst, 2 if level == "privacy" else 1 if level == "error" else 0)
    print("lint: clean" if worst == 0 else "lint: problems found")
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

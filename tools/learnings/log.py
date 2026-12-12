#!/usr/bin/env python3
"""FrED learning log: the one tool every model uses to record what the project learned.

  log.py find "9B speed"        every word must appear in the id, title, claim, value or tags
  log.py new --group cluster --kind measured --title "Qwen 9B on 4 Pis, best: 3 cores" --value "2.32 tokens/s" \\
      --method Pi --claim "..." --thread-title "..." --evidence "results.md|/mnt/models/fred-llm/q9b/RESULTS.md"
  log.py add-version L-002 --value "2.40 tokens/s" --why "re-run with the fan on"
  log.py lint

Every write runs the lint first and refuses a bad line (exit 1, or 2 for a privacy problem): nothing is written.
New ids are claimed with an exclusive create, so two sessions never take the same number. It works from any folder:
python3 ~/fred-learnings/tools/learnings/log.py ... (--dir picks another findings folder). See docs/learnings/FORMAT.md.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.learnings import findings as F  # noqa: E402
from tools.learnings import lint as L  # noqa: E402

FIRST_NEW = 200   # L-001..L-199 were the seed ranges (builders C1 and C2); findings written later start at L-200
KIND_WORD = {"decision": "Decided", "gotcha": "Trap", "dead end": "Dead end", "open question": "Open"}
KIND_STATUS = {"open question": "open", "dead end": "dead end"}          # every other kind is "current"
HISTORY_KEYS = ("date", "value", "claim", "method", "why", "noticed_by", "written_by")
VERSION_KEYS = ("value", "claim", "method", "kind", "status")             # a new version must change one of these
NUMBER = re.compile(r"\d+(?:[.,]\d+)*(?:\s*[–-]\s*\d+(?:[.,]\d+)*)?")    # "2.32", "1,200", "8–9"


class Parser(argparse.ArgumentParser):
    def error(self, message):            # exit 1, not argparse's 2: here 2 means a privacy problem
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: {message}\n")


def _key(s: str) -> str:
    return re.sub(r"[-_\s]+", " ", s.strip().lower())


def _choice(values, what: str, aliases: dict | None = None):
    """An argparse type that accepts any capitalisation (pi, Pi, PI) and returns the canonical spelling."""
    table = {_key(v): v for v in values}
    table.update({_key(k): v for k, v in (aliases or {}).items()})

    def conv(s: str) -> str:
        if _key(s) in table:
            return table[_key(s)]
        raise argparse.ArgumentTypeError(f"{what} '{s}' is not one of: " + ", ".join(values))
    return conv


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def norm_id(s: str) -> str:
    """'L-2', 'l-002', '2' -> 'L-002'; anything else comes back unchanged (the lint names it)."""
    m = re.fullmatch(r"\s*(?:[lL]-?)?(\d{1,3})\s*", s or "")
    return f"L-{int(m.group(1)):03d}" if m else (s or "").strip()


def tilde(path: str) -> str:
    """Show a path under the home folder as ~/..., as the format asks."""
    home = str(Path.home()).rstrip("/")
    if home and (path == home or path.startswith(home + "/")):
        return "~" + path[len(home):]
    return path


def parse_evidence(items: list[str] | None) -> list[dict]:
    """--evidence "label|path" (a bare path takes its file name, or the thread title, as the label)."""
    out = []
    for raw in items or []:
        label, sep, path = raw.rpartition("|")
        path, label = path.strip(), (label.strip() if sep else "")
        if not path.startswith(("repo:", "thread:")):
            path = tilde(path)
        if not label:
            if path.startswith("thread:"):
                label = path[len("thread:"):].strip()
            else:
                bare = path[len("repo:"):] if path.startswith("repo:") else path
                label = Path(bare.rstrip("/")).name or bare
        out.append({"label": label, "path": path})
    return out


def writer(a) -> str:
    return ((a.written_by or "").strip() or os.environ.get("FRED_MODEL", "").strip() or "unknown model")


def _text(a, key: str):
    v = getattr(a, key, None)
    return None if v is None else v.strip()


# ------------------------------------------------------------------ checks and ids
def problems(f: dict, root: Path) -> list[tuple[str, str]]:
    """The lint's problems with this finding, including a title another finding already uses."""
    seen: dict = {}
    for g in F.load_all(root):
        if isinstance(g.get("title"), str) and g.get("id") != f.get("id"):
            seen.setdefault(g["title"].lower(), g["id"])
    try:
        return L.lint_finding(f, seen)
    except Exception as e:                  # a value the lint can't handle is still a refusal, not a crash
        return [("error", f"the lint could not check this line ({e})")]


def refuse(probs: list[tuple[str, str]]) -> int:
    """Print every problem; 0 if the line may be written, else the exit code (2 = privacy, 1 = errors)."""
    for level, msg in dict.fromkeys(probs):               # each problem once, in order
        print(f"{level.upper():7s} {msg}", file=sys.stderr)
    levels = {level for level, _ in probs}
    if not levels & {"privacy", "error"}:
        return 0
    print("Nothing was written. Fix the line and run it again (never change the lint).", file=sys.stderr)
    return 2 if "privacy" in levels else 1


def next_id(root: Path) -> str:
    """One past the highest id in the folder or in marks.json (so a deleted finding's id and marks are never reused)."""
    nums = [int(p.stem[2:]) for p in root.glob("L-*.md") if F.ID_RE.match(p.stem)]
    marks = root / "marks.json"
    if marks.is_file():
        nums += [int(n) for n in re.findall(r"\bL-(\d{3})\b", marks.read_text(encoding="utf-8", errors="replace"))]
    n = max([FIRST_NEW - 1, *nums]) + 1
    if n > 999:
        raise SystemExit("No free id left: L-999 is taken.")
    return f"L-{n:03d}"


def claim_new(f: dict, root: Path, tries: int = 50) -> str:
    """Write a new finding under the next free id. The exclusive create fails if another session took that id a
    moment earlier; then take the next one."""
    for _ in range(tries):
        f["id"] = next_id(root)
        try:
            F.write_finding(f, root, exclusive=True)
            return f["id"]
        except FileExistsError:
            continue
    raise SystemExit(f"Could not claim a free id after {tries} tries; run it again.")


# ------------------------------------------------------------------ commands
def cmd_find(a, root: Path) -> int:
    words = " ".join(a.words).lower().split()
    hits = []
    for f in F.load_all(root):
        if f.get("error"):
            continue
        hay = " ".join(str(x) for x in (f.get("id", ""), f.get("title", ""), f.get("claim", ""), f.get("value", ""),
                                        *(f.get("tags") or []))).lower()
        if all(w in hay for w in words):
            hits.append(f)
    for f in hits:
        print(f"{f.get('id', '')}  {str(f.get('value', '')):<18}  {str(f.get('title', '')):<40}  "
              f"{str(f.get('date', '')):<16}  {f.get('status', '')}")
    if not hits:
        print("No finding matches" + (f" '{' '.join(words)}'" if words else "") + ". If it is new: log.py new ...")
    else:
        n = len(hits)
        print(f"{n} finding{'' if n == 1 else 's'}. The same question? log.py add-version L-<nnn>. Otherwise: new.")
    return 0


def cmd_new(a, root: Path) -> int:
    kind = a.kind
    f = {"id": next_id(root), "group": a.group, "kind": kind, "title": a.title.strip(),
         "value": (a.value or "").strip() or KIND_WORD.get(kind, ""), "method": a.method, "claim": a.claim.strip(),
         "date": (a.date or "").strip() or now(), "status": a.status or KIND_STATUS.get(kind, "current")}
    tags = [t.strip() for t in (a.tags or "").split(",") if t.strip()]
    if tags:
        f["tags"] = tags
    for key in ("report", "state", "noticed_by", "why", "note"):
        if _text(a, key):
            f[key] = _text(a, key)
    if _text(a, "replaced_by"):
        f["replaced_by"] = norm_id(a.replaced_by)
    f["written_by"] = writer(a)
    if _text(a, "thread_title"):
        f["thread"] = {"title": _text(a, "thread_title"), "date": _text(a, "thread_date") or f["date"][:10]}
    evidence = parse_evidence(a.evidence)
    if evidence:
        f["evidence"] = evidence
    if _text(a, "body"):
        f["body"] = _text(a, "body")
    code = refuse(problems(f, root))
    if code:
        return code
    print(f"{claim_new(f, root)} added")
    return 0


def next_version(old: dict, a) -> tuple[dict, str | None]:
    """The finding with a's version on top and the old top moved to the end of [[history]] (oldest first)."""
    new = {k: v for k, v in old.items() if k not in ("checksum", "file")}
    old_kind = old.get("kind", "")
    kind = a.kind or old_kind
    new["kind"] = kind
    if a.status:
        new["status"] = a.status
    elif kind != old_kind:
        new["status"] = KIND_STATUS.get(kind, "current")
    if a.value is not None:
        new["value"] = a.value.strip() or KIND_WORD.get(kind, "")
    elif kind != old_kind and old.get("value") == KIND_WORD.get(old_kind):
        new["value"] = KIND_WORD.get(kind, "")          # an open question answered, or dropped: its word goes too
    for key in ("claim", "method", "title"):
        if _text(a, key):
            new[key] = _text(a, key)
    if all(new.get(k) == old.get(k) for k in VERSION_KEYS):
        return new, ("Nothing changed: a new version needs a different --value, --claim, --method or --kind. "
                     "To fix a typo in the current version, ask the lead.")
    num = NUMBER.search(str(old.get("value", "")))
    if (new.get("value") != old.get("value") and not _text(a, "claim") and num
            and re.search(r"(?<![\d.,])" + re.escape(num.group(0)) + r"(?!\d)", str(new.get("claim", "")))):
        return new, f"The claim still says {num.group(0)} (the old value). Give the new sentence with --claim."
    entry = {k: (old.get(k) or "first version") if k == "why" else old.get(k) for k in HISTORY_KEYS}
    new["history"] = list(old.get("history") or []) + [{k: v for k, v in entry.items() if v not in (None, "")}]
    new["date"] = (a.date or "").strip() or now()
    new["why"] = a.why.strip()
    new.pop("noticed_by", None)
    if _text(a, "noticed_by"):
        new["noticed_by"] = _text(a, "noticed_by")
    new["written_by"] = writer(a)
    for key in ("note", "state"):
        if getattr(a, key) is not None:
            new[key] = getattr(a, key).strip()          # an empty --note "" removes it
    if a.replaced_by is not None:
        new["replaced_by"] = norm_id(a.replaced_by) if a.replaced_by.strip() else ""
    evidence = list(new.get("evidence") or [])
    paths = {e.get("path") for e in evidence}
    evidence += [e for e in parse_evidence(a.evidence) if e["path"] not in paths]
    if evidence:
        new["evidence"] = evidence
    return new, None


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def cmd_add_version(a, root: Path) -> int:
    fid = norm_id(a.id)
    path = F.finding_path(fid, root)
    if not F.ID_RE.match(fid) or not path.is_file():
        print(f"No finding {fid} in {root}. Look for it with find, or add it with new.", file=sys.stderr)
        return 1
    if not a.why.strip():
        print("--why is required: say why this version differs from the last one.", file=sys.stderr)
        return 1
    for _ in range(5):
        try:
            old = F.read_finding(path)
        except (F.FindingError, UnicodeDecodeError) as e:
            print(f"{fid} can't be read ({e}); ask the lead to fix the file.", file=sys.stderr)
            return 1
        new, why_not = next_version(old, a)
        if why_not:
            print(why_not, file=sys.stderr)
            return 1
        code = refuse(problems(new, root))
        if code:
            return code
        if _checksum(path) != old["checksum"]:
            continue                        # another session changed it meanwhile: start again from its version
        F.write_finding(new, root)
        print(f"{fid} updated")
        return 0
    print(f"{fid} kept changing while this ran; run it again.", file=sys.stderr)
    return 1


def cmd_lint(a, root: Path) -> int:
    return L.main([str(root)])


# ------------------------------------------------------------------ command line
def build_parser() -> Parser:
    p = Parser(prog="log.py", description="FrED learning log: find, add or update a finding (docs/learnings/FORMAT.md).")
    p.add_argument("--dir", help="findings folder (default: docs/learnings next to this tool)")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    here = argparse.ArgumentParser(add_help=False)
    here.add_argument("--dir", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    group = _choice(tuple(F.GROUPS), "group", {label: key for key, label in F.GROUPS.items()})
    kind, method = _choice(F.KINDS, "kind"), _choice(F.METHODS, "method")
    status, report = _choice(F.STATUSES, "status"), _choice(F.REPORT[1:], "report")

    s = sub.add_parser("find", parents=[here], help="list findings whose id, title, claim, value or tags hold every word")
    s.add_argument("words", nargs="*")
    s.set_defaults(func=cmd_find)

    s = sub.add_parser("new", parents=[here], help="add a finding under the next free id")
    s.add_argument("--group", required=True, type=group, help=" · ".join(F.GROUPS))
    s.add_argument("--kind", required=True, type=kind, help=" · ".join(F.KINDS))
    s.add_argument("--title", required=True, help="at most 40 characters: what was measured or asked, never the number")
    s.add_argument("--value", help="a number with its unit (2.32 tokens/s); left out: the kind's word (Decided, Trap...)")
    s.add_argument("--method", required=True, type=method, help=" · ".join(F.METHODS))
    s.add_argument("--claim", required=True, help="at most 90 characters: the full sentence, number included")
    s.add_argument("--date", help='"YYYY-MM-DD HH:MM" (default: now)')
    s.add_argument("--status", type=status, help="default from the kind")
    s.add_argument("--tags", help="comma-separated: " + ", ".join(F.TAGS))
    s.add_argument("--report", type=report, help="suggest it for the report: rationale · evidence · data")
    for flag in ("--note", "--why", "--noticed-by", "--state", "--replaced-by", "--thread-title", "--thread-date",
                 "--body"):
        s.add_argument(flag)
    s.add_argument("--evidence", action="append", help='"label|path" (repeat): /abs/path, ~/path, repo:<path>, thread:<title>')
    s.add_argument("--written-by", help="default: $FRED_MODEL, else 'unknown model'")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("add-version", parents=[here], help="a new version of a finding; the current one moves to history")
    s.add_argument("id")
    s.add_argument("--why", required=True, help="why this version differs from the last one")
    s.add_argument("--value")
    s.add_argument("--claim")
    s.add_argument("--method", type=method)
    s.add_argument("--kind", type=kind)
    s.add_argument("--status", type=status)
    for flag in ("--title", "--date", "--noticed-by", "--note", "--state", "--replaced-by", "--written-by"):
        s.add_argument(flag)
    s.add_argument("--evidence", action="append", help='"label|path" (repeat); added to the list')
    s.set_defaults(func=cmd_add_version)

    s = sub.add_parser("lint", parents=[here], help="check every finding in the folder")
    s.set_defaults(func=cmd_lint)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    root = Path(a.dir).expanduser() if a.dir else F.FINDINGS_DIR
    if not root.is_dir():
        print(f"No findings folder at {root}", file=sys.stderr)
        return 1
    return a.func(a, root)


if __name__ == "__main__":
    sys.exit(main())

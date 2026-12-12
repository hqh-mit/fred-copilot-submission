"""FrED learning log: the gap list (run on jarvis).

    python3 tools/learnings/gaps.py [--days 2]

Lists result files changed in the last N days that no finding points at, so a session that skipped the AGENTS.md
learning-log rule gets noticed. Result files: REPORT.md, RESULTS.md, NOTEBOOK.md, COMPARISON.md, BENCHMARKS.md,
MATH.md and results.md under /mnt/models/fred-llm/ (caches, venvs and build folders skipped), plus docs/DECISIONS.md
and docs/design-memos/*/SYNTHESIS.md in the main checkout (~/.t3/projects/fred-copilot).

A file is covered when some finding's evidence path is that file (after ~ expansion; `repo:<path>` means the file in
the main checkout or in this one) and the newest such finding is at most a day older than the file. A finding dated
with no time counts as the end of that day. Writes $STATE_DIR/gaps.json = {"run": "<ISO>", "files": [{"path",
"mtime"}]} (paths with ~ for the home folder, newest first); bundle.py ships it to the hub. A path that fails the
privacy check is left out of the file and only counted in the printed summary.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.learnings import findings as F  # noqa: E402
from tools.learnings import lint as L  # noqa: E402

RESULT_ROOT = Path("/mnt/models/fred-llm")
RESULT_NAMES = frozenset({"REPORT.md", "RESULTS.md", "NOTEBOOK.md", "COMPARISON.md", "BENCHMARKS.md", "MATH.md",
                          "results.md"})
SKIP_DIRS = frozenset({"hf-cache", "build", "dllama", "llama-build", "triton-cache", "venvs", ".git", "__pycache__",
                       "node_modules"})
DAY = 86400.0


def main_repo() -> Path:
    return Path.home() / ".t3" / "projects" / "fred-copilot"


def tilde(p) -> str:
    s, home = str(p), str(Path.home())
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _skip(parent: str, name: str) -> bool:
    """Caches, build folders and Python virtual environments (by name, or by their pyvenv.cfg)."""
    return (name in SKIP_DIRS or name.endswith(("venv", "venvs"))
            or os.path.exists(os.path.join(parent, name, "pyvenv.cfg")))


def result_files(root: Path | None = None, repo: Path | None = None) -> list[Path]:
    """Every result file that exists now (os.walk doesn't follow symlinked folders)."""
    root = RESULT_ROOT if root is None else Path(root)
    repo = main_repo() if repo is None else Path(repo)
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not _skip(d, x))
        out += [Path(d, x) for x in sorted(files) if x in RESULT_NAMES]
    out.append(repo / "docs" / "DECISIONS.md")
    out += sorted((repo / "docs" / "design-memos").glob("*/SYNTHESIS.md"))
    return [p for p in out if p.is_file()]


def finding_time(date: str) -> float | None:
    """A finding's date as seconds; a date with no time counts as the end of that day."""
    try:
        if len(date) > 10:
            return datetime.strptime(date, "%Y-%m-%d %H:%M").timestamp()
        return datetime.strptime(date, "%Y-%m-%d").timestamp() + DAY - 60
    except ValueError:
        return None


def _targets(path: str, repo: Path) -> list[str]:
    """The real file paths an evidence path can mean."""
    if not path or path.startswith("thread:"):
        return []
    if path.startswith("repo:"):
        rel = path[len("repo:"):].lstrip("/")
        return [os.path.realpath(repo / rel), os.path.realpath(F.ROOT / rel)]
    full = os.path.expanduser(path)
    return [os.path.realpath(full)] if os.path.isabs(full) else []


def cited(findings: list[dict], repo: Path) -> dict[str, tuple[float, str]]:
    """Real path -> (date of the newest finding whose evidence points at it, that finding's id)."""
    out: dict[str, tuple[float, str]] = {}
    for f in findings:
        t = finding_time(str(f.get("date") or ""))
        if t is None:
            continue
        for e in f.get("evidence") or []:
            for key in _targets(str(e.get("path") or ""), repo):
                if key not in out or t > out[key][0]:
                    out[key] = (t, f.get("id", "?"))
    return out


def find_gaps(days: float = 2.0, now: float | None = None, root: Path | None = None, repo: Path | None = None,
              findings_dir: Path | None = None) -> tuple[list[dict], int]:
    """(gaps newest first: {"path", "mtime", "seconds", "last"}, how many paths the privacy check left out).
    "last" is (id, date) of the newest finding that cites the file but is more than a day older, or None."""
    now = time.time() if now is None else now
    repo = main_repo() if repo is None else Path(repo)
    index = cited(F.load_all(findings_dir), repo)
    gaps, private = [], 0
    for p in result_files(root, repo):
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue                              # removed while we looked
        if mtime < now - days * DAY:
            continue
        hit = index.get(os.path.realpath(p))
        if hit and hit[0] >= mtime - DAY:
            continue
        shown = tilde(p)
        if L.privacy_problems(shown):
            private += 1
            continue
        gaps.append({"path": shown, "mtime": _iso(mtime), "seconds": mtime, "last": hit and (hit[1], _iso(hit[0]))})
    gaps.sort(key=lambda g: (-g["seconds"], g["path"]))
    return gaps, private


def write_gaps(gaps: list[dict], state_dir: Path | None = None, run: str | None = None) -> Path:
    """Write gaps.json in the shape bundle.py and the hub expect, in one swap."""
    state = F.STATE_DIR if state_dir is None else Path(state_dir)
    state.mkdir(parents=True, exist_ok=True)
    doc = {"run": run or datetime.now().isoformat(timespec="seconds"),
           "files": [{"path": g["path"], "mtime": g["mtime"]} for g in gaps]}
    out = state / "gaps.json"
    tmp = out.with_name("gaps.json.tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    return out


def summary(gaps: list[dict], private: int, days: float, shown: int = 20) -> str:
    span = f"{days:g} day" + ("" if days == 1 else "s")
    if not gaps:
        lines = [f"Gap list: none. Every result file changed in the last {span} has a finding."]
    else:
        many = len(gaps) != 1
        lines = [f"Gap list: {len(gaps)} result file{'s' * many} changed in the last {span} with no finding "
                 f"pointing at {'them' if many else 'it'}:"]
        for g in gaps[:shown]:
            when = F.display_date(g["mtime"][:16].replace("T", " "))
            last = f"; last cited by {g['last'][0]}, {F.display_date(g['last'][1][:16].replace('T', ' '))}" \
                if g.get("last") else ""
            lines.append(f"  {g['path']} (changed {when}{last})")
        if len(gaps) > shown:
            lines.append(f"  and {len(gaps) - shown} more")
    if private:
        lines.append(f"  {private} path{'s' * (private != 1)} left out by the privacy check")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="List result files changed recently that no finding points at.")
    ap.add_argument("--days", type=float, default=2.0, help="how many days back to look (default 2)")
    a = ap.parse_args(argv)
    if a.days <= 0:
        ap.error("--days must be more than 0")
    gaps, private = find_gaps(a.days)
    out = write_gaps(gaps)
    print(summary(gaps, private, a.days))
    print(f"Written to {tilde(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""FrED learning log: the report pack for the 9 Dec report (run on jarvis; reads the findings, never changes them).

    python3 tools/learnings/report_pack.py <out_dir> [--marks <path>]

The report is a 4-page summary, the data you can re-analyse and an AI-use disclosure; the rubric gives 65 of 100
points to rationale (20), evidence (25) and data (20). This writes, under <out_dir>:
- report-pack.md: the report picks by pillar and group, each with its number and where it was measured, how it
  changed, its evidence and whether Hung kept it; then the figures, the data files and the AI-use counts.
- figures/<id>.svg: a print figure for each pick with chart bars (white background, own colours, no script).
- data/<id>-<name>: copies of the picks' data files (.csv .tsv .json .jsonl, each up to 20 MB, privacy-checked).
A report pick is a finding Hung picked on the site, or one whose `report` is set that Hung hasn't removed. Hung's
marks come from docs/learnings/marks.json (the sync writes it); no file means no marks. A re-run deletes only the
files the previous run wrote (listed in <out_dir>/.report-pack-files.json), so a removed pick leaves nothing behind.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.learnings import findings as F  # noqa: E402
from tools.learnings import lint as L  # noqa: E402

PILLARS = (("rationale", "Rationale", 20), ("evidence", "Evidence", 25), ("data", "Data", 20))
DATA_EXT = (".csv", ".tsv", ".json", ".jsonl")
DATA_MAX = 20 * 1024 * 1024
MANIFEST = ".report-pack-files.json"
WHERE = {"Pi": "measured on the Pis", "jarvis": "measured on jarvis", "real FrED": "measured on a real FrED",
         "Simulated": "from simulated data, not measured on real hardware",
         "Calculated": "worked out, not measured", "web": "from the web, not our own measurement",
         "Decided": "a decision, not a measurement"}
LABELLED = ("Simulated", "Calculated")         # always written in bold, in full

# Who wrote or noticed something. Quoted words are dropped first (Hung's questions are often quoted).
MODEL = re.compile(r"\b(claude|opus|sonnet|haiku|fable|gpt|codex|gemini|neon|luna|antigravity|qwen|models?|agents?|"
                   r"council|lead|thread|helper|builder|ai)\b", re.I)
TEAM = re.compile(r"\b(isaac|baran|christian|yoon|teammate|team)\b", re.I)
HUNG = re.compile(r"\bHung\b")                 # the name, capitalised (not the verb)
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")
NOTICERS = ("Hung", "Hung with a model", "a model", "a teammate", "other", "not recorded")

# Print figure colours (dataviz: highlight one bar, grey the rest; text only in ink colours).
FONT = "system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
INK, INK2, MUTED, AXIS = "#0b0b0b", "#52514e", "#898781", "#c3c2b7"
BAR_HI, BAR, BAR_BASE = "#2a78d6", "#898781", "#c3c2b7"        # this finding · the others · a baseline
XML_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


# ------------------------------------------------------------------ small helpers
def _tilde(p) -> str:
    s, home = str(p), str(Path.home())
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} bytes"
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024))} KB"
    return f"{n / 1048576:.1f}".rstrip("0").rstrip(".") + " MB"


def _when(at) -> str:
    """A mark's time (ISO text or seconds) as '4 Dec 13:10', or '' if it can't be read."""
    try:
        if isinstance(at, (int, float)) and not isinstance(at, bool):
            at = datetime.fromtimestamp(at).isoformat()
    except (ValueError, OSError, OverflowError):
        return ""
    s = str(at or "")[:16].replace("T", " ")
    return F.display_date(s) if F.DATE_RE.match(s) else ""


def _cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _rekeep(n: int) -> str:
    return f"{n} more {'was' if n == 1 else 'were'} kept but {'has' if n == 1 else 'have'} changed since"


def where_md(method: str) -> str:
    if method in LABELLED:
        return f"**{method}**: {WHERE[method]}"
    return WHERE.get(method, method or "where it was measured is not recorded")


def pillar(f: dict) -> str:
    r = str(f.get("report") or "").strip().lower()
    return r if r in ("rationale", "evidence", "data") else ""


def writer_name(w) -> str:
    """'Claude Opus 5.5 (Pi 4 CPU thread)' -> 'Claude Opus 5.5'."""
    return str(w or "").split(" (", 1)[0].strip() or "not recorded"


def noticer_kind(text) -> str:
    """Who noticed a correction, in plain words (one of NOTICERS)."""
    raw = str(text or "").strip()
    if not raw:
        return "not recorded"
    s = QUOTED.sub("", raw)
    h, m = bool(HUNG.search(s)), bool(MODEL.search(s))
    if h:
        return "Hung with a model" if m else "Hung"
    if m:
        return "a model"
    return "a teammate" if TEAM.search(s) else "other"


# ------------------------------------------------------------------ Hung's marks
def _state(v):
    """One mark -> True (on), False (set off) or None (never set). A mark may be a bool, a number, "true", or a
    dict whose `on` (or `on_`) value says so."""
    if isinstance(v, dict):
        v = v["on"] if "on" in v else v.get("on_")
    if v is None:
        return None
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def load_marks(path: Path) -> tuple[dict, str]:
    """Hung's marks by id: {"keep", "flag", "pick" (True, False or None = not decided), "at", "checksum",
    "changed"}, and one line saying where they came from. A missing or broken file counts as no marks.

    The sync writes {"marks": {id: {"keep": bool, "flag": bool, "pick": bool|null, "changed": bool|null,
    "by": user|null, "at": seconds|null, "checksum": 12 hex|null}}} (only marked ids). Also accepted: {"on": ...}
    or {"on_": ...} objects per mark, and a list of hub rows. `by` is never shown (a login can be an email)."""
    path = Path(path)
    if not path.is_file():
        return {}, f"no marks file yet (`{_tilde(path)}`), so none of Hung's Keep or report choices are counted"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return {}, f"the marks file `{_tilde(path)}` could not be read ({e}); counted as no marks"
    rows = raw.get("marks", raw) if isinstance(raw, dict) else raw
    if isinstance(rows, list):                  # rows as the hub stores them: {"id", "mark", "on", ...}
        by_id: dict = {}
        for r in rows:
            if isinstance(r, dict) and r.get("id") and r.get("mark"):
                by_id.setdefault(str(r["id"]), {})[str(r["mark"])] = r
        rows = by_id
    out = {}
    for fid, m in (rows.items() if isinstance(rows, dict) else ()):
        if not isinstance(m, dict) or not F.ID_RE.match(str(fid)):
            continue
        keep = m.get("keep")
        kd = keep if isinstance(keep, dict) else {}
        out[str(fid)] = {"keep": bool(_state(keep)), "flag": bool(_state(m.get("flag"))),
                         "pick": _state(m.get("pick")), "at": kd.get("at", m.get("at")),
                         "checksum": kd.get("checksum") or m.get("checksum"),
                         "changed": bool(_state(m.get("changed")) or _state(kd.get("changed")))}
    dated = F.display_date(datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M"))
    return out, f"Hung's marks from `{_tilde(path)}` (file dated {dated}), {len(out)} findings marked"


def is_kept(f: dict, m: dict) -> bool:
    """Kept by Hung and unchanged since. A kept finding whose file changed after the mark (the hub says `changed`,
    or the file's checksum no longer matches the mark's) counts as not kept."""
    if not m.get("keep") or m.get("changed"):
        return False
    return not (m.get("checksum") and f.get("checksum") and m["checksum"] != f["checksum"])


def kept_line(f: dict, m: dict) -> str:
    if not m.get("keep"):
        return "Kept by Hung: not yet"
    if not is_kept(f, m):
        return ("Kept by Hung: not now. An earlier version was kept; the finding has changed since, so it needs "
                "Keep again")
    when = _when(m.get("at"))
    return "Kept by Hung: yes" + (f" (last marked {when})" if when else "")


# ------------------------------------------------------------------ choosing the picks
def select(findings: list[dict], marks: dict) -> tuple[list[dict], list[dict], list[tuple[str, str]]]:
    """(picks, removed, held). picks: Hung picked it, or `report` is set and Hung hasn't removed it. removed: Hung
    took a suggestion out. held: kept out of the pack, with the reason (can't be read, or private details)."""
    picks, removed, held = [], [], []
    for f in findings:
        if f.get("error"):
            held.append((f.get("id", "?"), f"could not be read ({f['error']})"))
            continue
        choice = marks.get(f.get("id"), {}).get("pick")
        if choice is False:
            if pillar(f):
                removed.append(f)
            continue
        if not (choice is True or pillar(f)):
            continue
        private = sorted({msg for level, msg in L.lint_finding(f) if level == "privacy"})
        if private:
            held.append((f["id"], "the privacy check found " + "; ".join(private)))
        else:
            picks.append(f)
    return picks, removed, held


# ------------------------------------------------------------------ data files
def _source(path: str) -> Path | None:
    """The file an evidence path names on this computer, or None (a thread, or a path that isn't absolute)."""
    if not path or path.startswith("thread:"):
        return None
    if path.startswith("repo:"):
        return F.ROOT / path[len("repo:"):].lstrip("/")
    p = Path(os.path.expanduser(path))
    return p if p.is_absolute() else None


def copy_data(picks: list[dict], out: Path) -> tuple[list[dict], list[dict]]:
    """Copy each pick's data files to out/data/<id>-<name>. Returns (copies, not copied with the reason)."""
    copies, skipped, taken = [], [], set()
    for f in sorted(picks, key=lambda x: x["id"]):
        for e in f.get("evidence") or []:
            shown = str(e.get("path", ""))
            src = _source(shown)
            if src is None or src.suffix.lower() not in DATA_EXT:
                continue
            item = {"id": f["id"], "src": shown}
            if not src.is_file():
                skipped.append({**item, "why": "not found on this computer"})
                continue
            size = src.stat().st_size
            if size > DATA_MAX:
                skipped.append({**item, "why": f"{_size(size)}, over the {_size(DATA_MAX)} limit; copy it by hand "
                                               "if the report needs it"})
                continue
            data = src.read_bytes()
            private = sorted(set(L.privacy_problems(data.decode("utf-8", errors="replace"))))
            if private:
                skipped.append({**item, "why": "held back by the privacy check (" + "; ".join(private) + "); "
                                               "check it and copy it by hand"})
                continue
            stem, n, name = f"{f['id']}-{src.stem}", 2, f"{f['id']}-{src.name}"
            while name in taken:                 # two files of one finding with the same name
                name, n = f"{stem}-{n}{src.suffix}", n + 1
            taken.add(name)
            (out / "data").mkdir(exist_ok=True)
            (out / "data" / name).write_bytes(data)
            copies.append({**item, "file": f"data/{name}", "size": size})
    return copies, skipped


# ------------------------------------------------------------------ print figures
def _x(s) -> str:
    """Text for an SVG text node."""
    return escape(XML_BAD.sub("", str(s)))


def _num(v) -> str:
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        v = int(v)
    return f"{v:,}"


def _text_w(s: str, size: float = 12, bold: bool = False) -> float:
    """Rough width of s in a system sans font, erring wide so a label is never clipped."""
    em = sum(0.32 if c in " .,:;'|!il1" else 0.95 if c in "MWmw%@" else 0.8 if c.isupper() else
             0.6 if c.isdigit() else 0.58 for c in s)
    return em * size * (1.08 if bold else 1.0)


def _wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for w in str(text).split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    return lines + [cur] if cur else (lines or [""])


def _bar(xa: float, xb: float, y: float, h: float) -> str:
    """A bar from the baseline xa to the value xb: square at the baseline, rounded (4 px) at the value end."""
    w = abs(xb - xa)
    if w < 0.5:
        return ""
    r = min(4.0, w, h / 2)
    s = 1 if xb > xa else -1
    xe, sw = xb - s * r, 1 if s > 0 else 0
    return (f"M{xa:.1f} {y:.1f}H{xe:.1f}A{r:.1f} {r:.1f} 0 0 {sw} {xb:.1f} {y + r:.1f}V{y + h - r:.1f}"
            f"A{r:.1f} {r:.1f} 0 0 {sw} {xe:.1f} {y + h:.1f}H{xa:.1f}Z")


def svg_figure(f: dict) -> str | None:
    """A self-contained print figure (SVG) from the finding's chart bars, or None if it has no bars. White
    background, its own colours, presentation attributes only, no script, system fonts."""
    ch = f.get("chart") or {}
    bars = [b for b in ch.get("bars") or [] if isinstance(b, (list, tuple)) and len(b) >= 2
            and isinstance(b[1], (int, float)) and not isinstance(b[1], bool)]
    if not bars:
        return None
    fid, unit, method = f.get("id", ""), str(ch.get("unit") or ""), f.get("method", "")
    heading = f"{fid} · {f.get('title', '')}"
    fs, pad = 12, 24                                            # font size, margin
    kinds = [str(b[2]) if len(b) > 2 else "" for b in bars]
    vtext = [_num(b[1]) + unit + (" · baseline" if k == "base" else "") for b, k in zip(bars, kinds)]
    labels = []
    for b in bars:
        ls = _wrap(str(b[0]), 30)
        rest = " ".join(ls[1:])
        labels.append(ls[:1] + ([rest if len(rest) <= 30 else rest[:29] + "…"] if rest else []))
    label_w = max(_text_w(s, fs, k == "hi") for ls, k in zip(labels, kinds) for s in ls)   # "hi" text is bold
    value_w = max(_text_w(t, fs, k == "hi") for t, k in zip(vtext, kinds)) + 8
    vals = [float(b[1]) for b in bars]
    cap_max = ch.get("max")
    top = [float(cap_max)] if isinstance(cap_max, (int, float)) and not isinstance(cap_max, bool) else []
    lo, hi = min([0.0] + vals), max([0.0] + vals + top)
    hi = hi if hi > lo else lo + 1.0
    x0 = pad + label_w + 12 + (value_w if lo < 0 else 0)        # negative bars need room left of the baseline
    W = int(max(680, x0 + 200 + value_w + pad))
    x1 = W - pad - value_w

    def X(v: float) -> float:
        return x0 + (v - lo) / (hi - lo) * (x1 - x0)

    row, bh, y0 = (38 if any(len(ls) > 1 for ls in labels) else 30), 20, 72
    yb = y0 + row * len(bars)
    cap = _wrap(ch.get("caption") or "", int((W - 2 * pad) / _text_w("n", 11)))
    foot_y = yb + 24 + 15 * len(cap) + 6
    H = foot_y + 14
    if method in LABELLED:
        sub = f'<tspan font-weight="700">{method}</tspan>{_x(": " + WHERE[method])}'
    else:
        w = WHERE.get(method, method)
        sub = _x(w[:1].upper() + w[1:])
    xid = re.sub(r"[^A-Za-z0-9_-]", "", str(fid)) or "figure"      # safe inside an XML id attribute
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
           f'aria-labelledby="{xid}-t {xid}-d" font-family="{FONT}" font-size="{fs}">',
           f'<title id="{xid}-t">{_x(heading)}</title>',
           f'<desc id="{xid}-d">{_x(ch.get("caption") or "")}</desc>',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="{pad}" y="32" font-size="16" font-weight="600" fill="{INK}">{_x(heading)}</text>',
           f'<text x="{pad}" y="52" fill="{INK2}">{sub}</text>']
    lx = pad + label_w
    for i, (b, ls, k, vt) in enumerate(zip(bars, labels, kinds, vtext)):
        y, v = y0 + i * row, float(b[1])
        mid = y + row / 2
        weight = ' font-weight="600"' if k == "hi" else ""
        out.append(f"<g><title>{_x(str(b[0]) + ': ' + vt)}</title>")
        for j, s in enumerate(ls):
            ty = mid + 4 if len(ls) == 1 else mid - 3 + 13 * j
            out.append(f'<text x="{lx:.1f}" y="{ty:.1f}" text-anchor="end" fill="{INK2}"{weight}>{_x(s)}</text>')
        path = _bar(X(0), X(v), y + (row - bh) / 2, bh)
        if path:
            colour = BAR_HI if k == "hi" else BAR_BASE if k == "base" else BAR
            out.append(f'<path d="{path}" fill="{colour}"/>')
        vx, anchor = (X(v) + 6, "start") if v >= 0 else (X(v) - 6, "end")
        out.append(f'<text x="{vx:.1f}" y="{mid + 4:.1f}" text-anchor="{anchor}" fill="{INK}"{weight}>{_x(vt)}</text>')
        out.append("</g>")
    out.append(f'<line x1="{X(0):.1f}" y1="{y0 - 4}" x2="{X(0):.1f}" y2="{yb + 4}" stroke="{AXIS}" stroke-width="1"/>')
    for j, s in enumerate(cap):
        out.append(f'<text x="{pad}" y="{yb + 24 + 15 * j}" font-size="11" fill="{INK2}">{_x(s)}</text>')
    foot = f"FrED learning log, finding {fid}, version of {F.display_date(str(f.get('date', '')))}"
    out.append(f'<text x="{pad}" y="{foot_y}" font-size="10" fill="{MUTED}">{_x(foot)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ AI-use counts
def ai_use(findings: list[dict], marks: dict, picks: list[dict]) -> dict:
    """Counts for the AI-use disclosure, over every finding that could be read."""
    ok = [f for f in findings if not f.get("error")]
    pick_ids = {f["id"] for f in picks}
    writers: dict[str, list[int]] = {}
    noticed: Counter = Counter()
    corrections = corrected = 0
    dates = []
    for f in ok:
        m = marks.get(f["id"], {})
        row = writers.setdefault(writer_name(f.get("written_by")), [0, 0, 0])
        row[0] += 1
        row[1] += is_kept(f, m)
        row[2] += f["id"] in pick_ids
        hist = [h for h in f.get("history") or [] if isinstance(h, dict)]
        dates += [str(d)[:10] for d in [f.get("date")] + [h.get("date") for h in hist] if F.DATE_RE.match(str(d or ""))]
        if hist:
            corrected += 1
            for later in hist[1:] + [f]:          # each later version: who noticed the change that led to it
                corrections += 1
                noticed[noticer_kind(later.get("noticed_by"))] += 1
    return {"findings": len(ok), "writers": writers,
            "by_model": sum(r[0] for w, r in writers.items() if MODEL.search(QUOTED.sub("", w))),
            "kept": sum(is_kept(f, marks.get(f["id"], {})) for f in ok),
            "kept_picks": sum(is_kept(f, marks.get(f["id"], {})) for f in picks),
            "rekeep": sum(bool(marks.get(f["id"], {}).get("keep")) and not is_kept(f, marks.get(f["id"], {}))
                          for f in ok),
            "flagged": sum(bool(marks.get(f["id"], {}).get("flag")) for f in ok),
            "corrections": corrections, "corrected": corrected, "noticed": noticed,
            "first": min(dates) if dates else "", "last": max(dates) if dates else ""}


# ------------------------------------------------------------------ the markdown
def _answer(v: dict) -> str:
    value, claim, method = v.get("value") or "", v.get("claim") or "", v.get("method") or ""
    text = f"{value}: {claim}" if value and claim else value or claim or "(no answer recorded)"
    return text + (f" ({method})" if method else "")


def pick_block(f: dict, m: dict, figure: str | None, copied: dict) -> list[str]:
    lines = [f"#### {f['id']} · {f.get('title', '')}", "",
             f"- **{f.get('value') or '(no number)'}** · {where_md(f.get('method', ''))}",
             f"- Claim: {f.get('claim', '')}", f"- {kept_line(f, m)}"]
    if m.get("flag"):
        lines.append("- **Flagged** by Hung: check it before using it.")
    lines.append("- In the pack because: " + ("Hung picked it for the report" if m.get("pick") is True else
                                              f"the agent that wrote it suggested it for {pillar(f).title()}, "
                                              "and Hung hasn't removed it"))
    if f.get("status") == "open":
        lines.append("- Status: an open question")
    elif f.get("status") == "dead end":
        lines.append("- Status: a dead end" + (f", replaced by {f['replaced_by']}" if f.get("replaced_by") else ""))
    for key, word in (("state", "State"), ("note", "Note")):
        if f.get(key):
            lines.append(f"- {word}: {f[key]}")
    hist = [h for h in f.get("history") or [] if isinstance(h, dict)]
    if hist:
        lines.append("- How it changed (oldest first):")
        current = {"value": f.get("value"), "claim": "" if f.get("value") else f.get("claim"),
                   "method": f.get("method")}
        for v in hist + [f]:
            answer = _answer(current) + ", now" if v is f else _answer(v)
            parts = [F.display_date(str(v.get("date", ""))), answer]
            parts += [v["why"]] if v.get("why") else []
            parts += [f"noticed by {v['noticed_by']}"] if v.get("noticed_by") else []
            lines.append("  - " + " · ".join(p for p in parts if p))
    else:
        lines.append(f"- How it changed: one version so far ({F.display_date(str(f.get('date', '')))})")
    ev = f.get("evidence") or []
    lines.append("- Evidence:" if ev else "- Evidence: none listed")
    for e in ev:
        path = str(e.get("path", ""))
        if path.startswith("thread:"):
            where = f"the chat thread \"{path[len('thread:'):]}\""
        elif path.startswith("repo:"):
            where = f"in the repo, `{path[len('repo:'):]}`"
        else:
            src = _source(path)
            where = f"`{path}`" + ("" if src and src.exists() else " (not found on this computer)")
        if (f["id"], path) in copied:
            where += f", copied as `{copied[(f['id'], path)]}`"
        lines.append(f"  - {e.get('label', '')}: {where}")
    if figure:
        lines.append(f"- Figure: `{figure}`")
    if (f.get("chart") or {}).get("page"):
        lines.append(f"- Chart page (opens in a browser): `{f['chart']['page']}`")
    th = f.get("thread") or {}
    found = f"Found in the thread \"{th['title']}\"" + (f" ({F.display_date(str(th['date']))})" if th.get("date")
                                                       else "") + "; " \
        if th.get("title") else ""
    lines.append(f"- {found}written by {f.get('written_by') or 'someone not recorded'}.")
    if f.get("body"):
        lines += [""] + [("> " + ln) if ln.strip() else ">" for ln in str(f["body"]).splitlines()]
    return lines + [""]


def render(findings, picks, removed, held, marks, marks_line, figures, copies, skipped, root, now) -> str:
    ok = [f for f in findings if not f.get("error")]

    def mk(f: dict) -> dict:
        return marks.get(f["id"], {})

    by_hung = sum(mk(f).get("pick") is True for f in picks)
    kept = sum(is_kept(f, mk(f)) for f in picks)
    rekeep = sum(bool(mk(f).get("keep")) and not is_kept(f, mk(f)) for f in picks)
    copied = {(c["id"], c["src"]): c["file"] for c in copies}
    out = ["# Report pack: FrED learning log", "",
           f"Built {now.day} {now:%b %Y %H:%M} from {len(ok)} findings in `{_tilde(root)}`, for the 9 Dec report "
           "(a 4-page summary, the data you can re-analyse and an AI-use disclosure).", "",
           f"- **{len(picks)} report picks**: {by_hung} picked by Hung, {len(picks) - by_hung} suggested by the agent "
           f"that wrote them and not removed by Hung. Hung kept {kept} of the {len(picks)}"
           + (f"; {_rekeep(rekeep)}, so {'it needs' if rekeep == 1 else 'they need'} Keep again." if rekeep
              else ".")]
    if removed:
        out.append(f"- Hung removed {len(removed)} suggestion{'s' * (len(removed) != 1)}: "
                   + ", ".join(f["id"] for f in removed) + ".")
    if held:
        out.append(f"- {len(held)} held back (listed at the end).")
    out += [f"- {marks_line[:1].upper() + marks_line[1:]}.",
            "- Every number says where it was measured. **Simulated** = from simulated data, not measured on real "
            "hardware. **Calculated** = worked out, not measured.", ""]
    sections = [(key, f"{name} ({pts} of 100 points)") for key, name, pts in PILLARS]
    if any(not pillar(f) for f in picks):
        sections.append(("", "Picked by Hung, no pillar suggested"))
    for key, heading in sections:
        out += [f"## {heading}", ""]
        mine = [f for f in picks if pillar(f) == key]
        if not mine:
            out += ["No picks yet.", ""]
        for g in list(F.GROUPS) + sorted({f.get("group", "") for f in mine} - set(F.GROUPS)):
            in_group = sorted((f for f in mine if f.get("group", "") == g), key=lambda x: x["id"])
            if in_group:
                out += [f"### {F.GROUPS.get(g, g or 'No group')}", ""]
                for f in in_group:
                    out += pick_block(f, mk(f), figures.get(f["id"]), copied)
    out += ["## Figures", ""]
    if figures:
        out += ["Print figures drawn from each pick's chart numbers (white background, their own colours, no "
                "script). The highlighted bar is the finding itself; each caption says where the numbers come from.",
                "", "| Figure | Finding | Where measured | Caption |", "|---|---|---|---|"]
        for f in sorted((f for f in picks if f["id"] in figures), key=lambda x: x["id"]):
            method = f.get("method", "")
            out.append(f"| `{figures[f['id']]}` | {f['id']} {_cell(f.get('title', ''))} | "
                       f"{'**' + method + '**' if method in LABELLED else _cell(method)} | "
                       f"{_cell((f.get('chart') or {}).get('caption', ''))} |")
    else:
        out.append("No pick has chart numbers yet.")
    out += ["", "## Data you can re-analyse", ""]
    if copies:
        out += ["Copies of the picks' data files (CSV, TSV, JSON, JSON Lines; each 20 MB or less, privacy-checked), "
                "named `data/<finding>-<file name>`.", "",
                "| File in this pack | Finding | Size | Copied from |", "|---|---|---|---|"]
        out += [f"| `{c['file']}` | {c['id']} | {_size(c['size'])} | `{c['src']}` |" for c in copies]
    else:
        out.append("No data files copied yet.")
    if skipped:
        out += ["", "Not copied:"] + [f"- `{s['src']}` ({s['id']}): {s['why']}." for s in skipped]
    out += ai_use_lines(ai_use(findings, marks, picks), len(picks))
    if held:
        out += ["", "## Held back", "",
                "Not in this pack. Fix the finding, then run `python3 tools/learnings/lint.py` and this pack "
                "again.", ""]
        out += [f"- {fid}: {why}." for fid, why in held]
    return "\n".join(out).rstrip("\n") + "\n"


def ai_use_lines(a: dict, n_picks: int) -> list[str]:
    span = f" ({F.display_date(a['first'])} to {F.display_date(a['last'])})" if a["first"] else ""
    out = ["", "## AI-use counts", "",
           f"Over all {a['findings']} findings in the log{span}, not only the picks.", "",
           "| Written by | Findings | Kept by Hung | Report picks |", "|---|---|---|---|"]
    for name, (n, k, p) in sorted(a["writers"].items(), key=lambda kv: (-kv[1][0], kv[0])):
        out.append(f"| {_cell(name)} | {n} | {k} | {p} |")
    noticed = " · ".join(f"{who} {a['noticed'][who]}" for who in NOTICERS if a["noticed"].get(who))
    out += ["",
            f"- Written by a model: {a['by_model']} of {a['findings']} (the model named in each finding's "
            "`written_by`).",
            f"- Hung kept {a['kept']} of the {a['findings']} findings ({a['kept_picks']} of the {n_picks} report "
            f"picks) and flagged {a['flagged']}."
            + (f" {_rekeep(a['rekeep'])}; not counted as kept." if a["rekeep"] else ""),
            f"- Corrections: {a['corrections']} in {a['corrected']} findings. A correction is a later version of a "
            "finding: its number or answer changed after it was first written."]
    if noticed:
        notes = [w for k, w in (("other", "\"other\" = a test, a log or a check"),
                                ("not recorded", "\"not recorded\" = the finding doesn't say"))
                 if a["noticed"].get(k)]
        out.append(f"- Who noticed them: {noticed}." + (f" ({'; '.join(notes)})" if notes else ""))
    return out


# ------------------------------------------------------------------ the run
def _clear_last_run(out: Path) -> None:
    """Delete the figures and data files the previous run wrote, and only those."""
    try:
        old = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for rel in old if isinstance(old, list) else []:
        p = Path(str(rel))
        if p.is_absolute() or ".." in p.parts or p.parts[:1] not in (("figures",), ("data",)):
            continue
        try:
            (out / p).unlink()
        except OSError:
            pass


def build(out_dir, findings_dir=None, marks_path=None, now: datetime | None = None) -> dict:
    """Write the pack into out_dir. Returns what was written (for the summary line and the tests)."""
    out = Path(out_dir)
    root = Path(findings_dir) if findings_dir else F.FINDINGS_DIR
    findings = F.load_all(root)
    marks, marks_line = load_marks(Path(marks_path) if marks_path else root / "marks.json")
    picks, removed, held = select(findings, marks)
    out.mkdir(parents=True, exist_ok=True)
    _clear_last_run(out)
    figures = {}
    for f in picks:
        svg = svg_figure(f)
        if svg:
            (out / "figures").mkdir(exist_ok=True)
            figures[f["id"]] = f"figures/{f['id']}.svg"
            (out / figures[f["id"]]).write_text(svg, encoding="utf-8")
    copies, skipped = copy_data(picks, out)
    text = render(findings, picks, removed, held, marks, marks_line, figures, copies, skipped, root,
                  now or datetime.now())
    (out / "report-pack.md").write_text(text, encoding="utf-8")
    written = sorted(list(figures.values()) + [c["file"] for c in copies])
    (out / MANIFEST).write_text(json.dumps(written, indent=1) + "\n", encoding="utf-8")
    return {"path": out / "report-pack.md", "picks": [f["id"] for f in picks], "removed": [f["id"] for f in removed],
            "held": held, "figures": figures, "copies": copies, "skipped": skipped}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write the report pack (picks, figures, data, AI-use counts) for the "
                                             "9 Dec report.")
    ap.add_argument("out_dir", help="folder for report-pack.md, figures/ and data/")
    ap.add_argument("--marks", help="Hung's marks (default: docs/learnings/marks.json)")
    a = ap.parse_args(argv)
    r = build(a.out_dir, marks_path=a.marks)
    n = {k: len(r[k]) for k in ("picks", "figures", "copies")}
    print(f"Report pack: {n['picks']} pick{'s' * (n['picks'] != 1)}, {n['figures']} figure{'s' * (n['figures'] != 1)}"
          f", {n['copies']} data file{'s' * (n['copies'] != 1)} -> {r['path']}")
    if r["skipped"]:
        k = len(r["skipped"])
        print(f"  {k} data file{'s' * (k != 1)} not copied (listed under 'Data you can re-analyse')")
    if r["held"]:
        k = len(r["held"])
        print(f"  {k} finding{'s' * (k != 1)} held back (listed at the end of report-pack.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

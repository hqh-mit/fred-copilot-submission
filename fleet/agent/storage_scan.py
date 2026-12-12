"""What is on this Pi: every thing in a home folder or in /opt, its size, its label and who has it open.

Runs inside fred-agent (as root) every STORAGE_PERIOD_S and is published, retained, on fred/<pi>/storage.
Pure standard library and read-only: it never changes or deletes a file.

Items
- Each direct child of every real home folder (/home/<user>, symlinked homes skipped) and of /opt.
- The children of Desktop, Documents and Downloads are items too: people put real work there.
- A ".label" file deeper inside an item makes that folder or file an extra, indented row (a "child").

Labels (docs: fleet/README.md, "Storage labels")
- A folder's label is the file ".label" inside it. A file's label is "<name>.label" next to it.
- Text lines "key: value" with keys what, who, used-by, kind (model, backup, code, data, other).
  A label with no keys is read as one line: what it is.
- Standard Raspberry Pi folders (Desktop, .config, .cache, ...) and top-level dot-files are labelled
  automatically as "standard" unless a real label says otherwise.
"""
from __future__ import annotations

import os
import shutil
import stat
import time
from pathlib import Path

LABEL = ".label"
LABEL_KEYS = {"what", "who", "used-by", "kind", "notes"}
KINDS = {"model", "backup", "code", "data", "other"}
MAX_LABEL_BYTES = 4096
MAX_CHILDREN_PER_ITEM = 50
EXPAND = {"Desktop", "Documents", "Downloads"}
STANDARD = {
    "Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos", "Bookshelf",
    ".config", ".cache", ".local", ".ssh", ".pki", ".gnupg", ".dbus", ".vnc", ".mozilla", ".thumbnails",
    "WidevineCdm", "vc", "pigpio",
}


def parse_label(text: str) -> dict:
    """'what: 9B model\\nwho: Hung' -> {'what': ..., 'who': ...}. No keys -> the first line is 'what'."""
    out: dict = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    for ln in lines:
        key, sep, val = ln.partition(":")
        key = key.strip().lower()
        if sep and key in LABEL_KEYS and val.strip():
            out[key] = val.strip()[:300]
    if not out and lines:
        out["what"] = lines[0][:300]
    if out.get("kind") and out["kind"].lower() not in KINDS:
        out["kind"] = "other"
    elif out.get("kind"):
        out["kind"] = out["kind"].lower()
    return out


def read_label(path: Path) -> dict | None:
    try:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_LABEL_BYTES:
            return None
        return parse_label(path.read_text(errors="replace")) or None
    except OSError:
        return None


def label_for(path: Path, is_dir: bool) -> dict | None:
    return read_label(path / LABEL) if is_dir else read_label(path.with_name(path.name + LABEL))


class _Walker:
    """du-style sizes: blocks on disk, each inode once, never following symlinks or leaving the file system."""

    def __init__(self):
        self.seen: set = set()

    def size(self, path: Path, dev: int, labels: list | None = None, top: Path | None = None) -> tuple[int, int, float]:
        """(bytes, file count, newest mtime) of path. Collects deeper .label paths into labels."""
        total, files, newest = 0, 0, 0.0
        stack = [path]
        while stack:
            p = stack.pop()
            try:
                st = p.lstat()
            except OSError:
                continue
            if st.st_dev != dev:
                continue
            key = (st.st_dev, st.st_ino)
            if key in self.seen:
                continue
            self.seen.add(key)
            total += st.st_blocks * 512
            newest = max(newest, st.st_mtime)
            if stat.S_ISDIR(st.st_mode):
                try:
                    with os.scandir(p) as it:
                        for e in it:
                            stack.append(Path(e.path))
                except OSError:
                    pass
            else:
                files += 1
                if labels is not None and p.name.endswith(LABEL) and p.parent != top:
                    labels.append(p)
        return total, files, newest


def _in_use(roots: list[Path], proc: Path = Path("/proc")) -> dict[str, set[str]]:
    """Open or memory-mapped paths under the roots -> names of the programs holding them."""
    out: dict[str, set[str]] = {}
    prefixes = tuple(str(r).rstrip("/") + "/" for r in roots)
    for d in proc.glob("[0-9]*"):
        try:
            comm = (d / "comm").read_text().strip()
        except OSError:
            continue
        paths = set()
        try:
            for fd in (d / "fd").iterdir():
                try:
                    paths.add(os.readlink(fd))
                except OSError:
                    pass
        except OSError:
            pass
        try:
            for line in (d / "maps").read_text(errors="replace").splitlines():
                parts = line.split(None, 5)
                if len(parts) == 6 and parts[5].startswith("/"):
                    paths.add(parts[5])
        except OSError:
            pass
        try:
            paths.add(os.readlink(d / "cwd"))
        except OSError:
            pass
        for p in paths:
            if p.startswith(prefixes):
                out.setdefault(p, set()).add(comm)
    return out


def _users_of(path: str, is_dir: bool, in_use: dict[str, set[str]]) -> list[str]:
    if not is_dir:
        return sorted(in_use.get(path, ()))
    pre = path.rstrip("/") + "/"
    names: set[str] = set()
    for p, comms in in_use.items():
        if p == path or p.startswith(pre):
            names |= comms
    return sorted(names)


def default_roots(home: Path = Path("/home"), opt: Path = Path("/opt")) -> list[Path]:
    roots = []
    try:
        for d in sorted(home.iterdir()):
            if d.is_dir() and not d.is_symlink():
                roots.append(d)
    except OSError:
        pass
    if opt.is_dir():
        roots.append(opt)
    return roots


def _show(path: Path, root: Path) -> str:
    """/home/hung-user/fred-llm -> ~hung-user/fred-llm; /opt/x stays /opt/x."""
    s = str(path)
    if root.parent == Path("/home") or root.parent.name == "home":
        return "~" + root.name + s[len(str(root)):]
    return s


def scan(roots: list[Path] | None = None, disk_path: str = "/", proc: Path = Path("/proc"),
         clock=time.time) -> dict:
    """One full scan. Returns the payload published on fred/<pi>/storage."""
    t0 = clock()
    roots = default_roots() if roots is None else roots
    walker = _Walker()
    in_use = _in_use(roots, proc)
    items = []
    for root in roots:
        try:
            dev = root.lstat().st_dev
            entries = sorted(root.iterdir())
        except OSError:
            continue
        todo = []
        for e in entries:
            if e.name.endswith(LABEL) or e.is_symlink():
                continue
            if e.name in EXPAND and e.is_dir():
                try:
                    todo += [(c, e) for c in sorted(e.iterdir()) if not c.is_symlink() and not c.name.endswith(LABEL)]
                except OSError:
                    pass
            todo.append((e, None))
        for path, parent in todo:
            items.append(_item(path, root, dev, walker, in_use, parent is not None))
    try:
        du = shutil.disk_usage(disk_path)
        disk = {"total": du.total, "used": du.used, "free": du.free}
    except OSError:
        disk = None
    return {"ts": clock(), "took_s": round(clock() - t0, 1), "disk": disk, "items": items,
            "roots": [str(r) for r in roots]}


def _item(path: Path, root: Path, dev: int, walker: _Walker, in_use: dict, in_expanded: bool) -> dict:
    try:
        st = path.lstat()
    except OSError:
        return {"path": _show(path, root), "error": "unreadable"}
    is_dir = stat.S_ISDIR(st.st_mode)
    labels: list[Path] = []
    size, files, newest = walker.size(path, dev, labels, top=path if is_dir else None)
    label = label_for(path, is_dir)
    standard = label is None and not in_expanded and (path.name in STANDARD or (path.name.startswith(".") and not is_dir))
    item = {"path": _show(path, root), "dir": is_dir, "size": size, "files": files,
            "mtime": round(max(newest, st.st_mtime)), "label": label, "standard": standard,
            "in_use": _users_of(str(path), is_dir, in_use), "children": []}
    for lp in sorted(labels)[:MAX_CHILDREN_PER_ITEM]:
        target = lp.parent if lp.name == LABEL else lp.with_name(lp.name[: -len(LABEL)])
        try:
            tst = target.lstat()
        except OSError:
            continue
        t_dir = stat.S_ISDIR(tst.st_mode)
        csize, cfiles, _ = _Walker().size(target, dev)
        item["children"].append({"path": _show(target, root), "dir": t_dir, "size": csize, "files": cfiles,
                                 "label": label_for(target, t_dir),
                                 "in_use": _users_of(str(target), t_dir, in_use)})
    return item

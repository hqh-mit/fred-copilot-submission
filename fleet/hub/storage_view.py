"""Hub side of the Storage tab: keeps each Pi's latest storage list (fred/<pi>/storage, retained) and serves
GET /api/storage for the page and for agents. Read-only: nothing here can change a Pi."""
from __future__ import annotations

import json
import os
import threading
import time

from fleet import common as C

STALE_S = 25 * 60          # agents send every 10 min; two missed scans greys that Pi
COPY_MIN_BYTES = 1_000_000  # "copies" are matched by name and size; tiny files would match by chance


class StorageStore:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.latest: dict[str, dict] = {}   # pi -> {"received": ts, "data": payload}

    def on_mqtt(self, pi: str, payload: bytes) -> None:
        try:
            data = json.loads(payload)
        except ValueError:
            return
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return
        with self.lock:
            self.latest[pi] = {"received": self.clock(), "data": data}

    def view(self) -> dict:
        now = self.clock()
        with self.lock:
            latest = {p: v for p, v in self.latest.items()}
        where: dict[tuple, list] = {}
        for pi, v in latest.items():
            for it in _rows(v["data"].get("items", [])):
                k = _copy_key(it)
                if k:
                    where.setdefault(k, []).append(pi)
        pis = {}
        for pi in C.FLEET:
            v = latest.get(pi)
            if not v:
                pis[pi] = {"known": False}
                continue
            d = v["data"]
            age = now - v["received"]
            items = []
            for it in d.get("items", []):
                it = dict(it, copies=_others(where, it, pi),
                          children=[dict(c, copies=_others(where, c, pi)) for c in it.get("children") or []])
                items.append(it)
            pis[pi] = {"known": True, "age_s": round(age), "stale": age > STALE_S, "scanned": d.get("ts"),
                       "took_s": d.get("took_s"), "disk": d.get("disk"), "items": items}
        return {"ts": now, "stale_after_s": STALE_S, "pis": pis,
                "copies_rule": f"same name and same size (files and folders of {COPY_MIN_BYTES // 1_000_000} MB or more)"}


def _rows(items):
    for it in items:
        yield it
        yield from it.get("children") or []


def _copy_key(it: dict):
    size = it.get("size") or 0
    if size < COPY_MIN_BYTES or not it.get("path"):
        return None
    return (os.path.basename(it["path"].rstrip("/")), bool(it.get("dir")), size)


def _others(where: dict, it: dict, pi: str) -> list[str]:
    k = _copy_key(it)
    return sorted({p for p in where.get(k, []) if p != pi}) if k else []

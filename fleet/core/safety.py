"""The safety limits a person may change on the host-pi screen, one set per FrED: checking new values and keeping
them across restarts. Their names, ranges and defaults are api.SAFETY. Only the spool jam limit can be off (0)."""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path

from fleet.core import api
from fleet.core.tripfile import write_json

log = logging.getLogger("fred-core.safety")

FILE_NAME = "limits.json"          # beside trip.json


def defaults() -> dict:
    return {name: default for name, (_lo, _hi, default) in api.SAFETY.items()}


def _checked(name: str, value):
    """(value, None) if it may be used for this limit, else (None, why not)."""
    lo, hi, default = api.SAFETY[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None, f"{name} is not a number"
    if not lo <= value <= hi:
        return None, f"{name} {value:g} is outside {lo:g} to {hi:g}"
    if isinstance(default, int):                     # a count of readings
        if value != int(value):
            return None, f"{name} must be a whole number"
        return int(value), None
    return float(value), None


def validate(changes, current: dict) -> tuple[dict | None, str | None]:
    """Merge `changes` into a copy of `current`. One bad entry rejects them all."""
    if not isinstance(changes, dict) or not changes:
        return None, "No changes."
    new = dict(current)
    for name, value in changes.items():
        if name not in api.SAFETY:
            return None, f"Unknown limit: {name}"
        value, err = _checked(name, value)
        if err:
            return None, err
        new[name] = value
    return new, None


def load(path) -> dict:
    """The saved limits, with the default for anything missing, damaged or out of range. Never raises."""
    values = defaults()
    if path is None:
        return values
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        items = saved.items()
    except FileNotFoundError:
        return values
    except (OSError, ValueError, AttributeError) as e:
        log.error("can't use %s (%s): default safety limits", path, e)
        return values
    for name, value in items:
        if name in api.SAFETY:
            value, err = _checked(name, value)
            if err:
                log.error("%s: %s: using the default", path, err)
            else:
                values[name] = value
    return values


def save(path, values: dict) -> bool:
    return write_json(Path(path), values)

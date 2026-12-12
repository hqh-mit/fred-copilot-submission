"""Keeps a latched trip on disk, so a restart of fred-core (crash, watchdog kill, reboot) can't forget it.

The file is small JSON: {"trip": "<reason>" or null, "ts": <wall-clock time it was written>}. It is written
atomically (a temporary file in the same folder, flushed to disk, then renamed over the old one), so a power cut
leaves either the old file or the new one, never half of one.

Reading it at start:
- no file: no trip (a fresh install, or the trip was cleared and the file removed by hand);
- a file that can't be read or parsed: a trip (UNREADABLE_TRIP). Fail safe: a damaged file may be hiding a real
  trip, and clearing costs one press of Clear trip once the machine is below CLEAR_BELOW_C.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

log = logging.getLogger("fred-core.tripfile")

DEFAULT_STATE_DIR = "/var/lib/fred-core"     # systemd StateDirectory=fred-core (deploy/fred-core.service)
FILE_NAME = "trip.json"
DIRECTION_FILE_NAME = "extruder.json"    # beside trip.json: {"flipped": true or false}
UNREADABLE_TRIP = "Saved trip state unreadable after a restart: check the machine, then clear the trip"


def default_path(env: dict | None = None, environ=os.environ) -> Path:
    """FRED_CORE_TRIP_FILE from agent.env if set, else trip.json in systemd's STATE_DIRECTORY, else the default."""
    env = env or {}
    if env.get("FRED_CORE_TRIP_FILE"):
        return Path(env["FRED_CORE_TRIP_FILE"])
    state_dir = (environ.get("STATE_DIRECTORY") or "").split(":")[0] or DEFAULT_STATE_DIR
    return Path(state_dir) / FILE_NAME


class TripFile:
    def __init__(self, path):
        self.path = Path(path)

    def load(self) -> str | None:
        """The saved trip reason, or None. Never raises."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as e:
            log.error("can't read %s (%s): starting tripped", self.path, e)
            return UNREADABLE_TRIP
        try:
            trip = json.loads(text)["trip"]
        except (ValueError, TypeError, KeyError) as e:
            log.error("%s is damaged (%s): starting tripped", self.path, e)
            return UNREADABLE_TRIP
        if trip is None:
            return None
        if not isinstance(trip, str) or not trip.strip():
            log.error("%s holds an odd trip value %r: starting tripped", self.path, trip)
            return UNREADABLE_TRIP
        return trip

    def save(self, trip: str | None, ts: float | None = None) -> bool:
        """Write the trip (None = no trip). True if it reached the disk. Never raises."""
        return write_json(self.path, {"trip": trip, "ts": ts})


def load_flipped(path) -> bool:
    """Whether this FrED's extruder direction was flipped. No file or a damaged one: not flipped. Never raises."""
    if path is None:
        return False
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))["flipped"] is True
    except FileNotFoundError:
        return False
    except (OSError, ValueError, TypeError, KeyError) as e:
        log.error("can't read %s (%s): extruder direction is normal", path, e)
        return False


def write_json(path: Path, value: dict) -> bool:
    """Replace a small JSON file so a power cut leaves the old one or the new one. True if it reached the disk.
    Never raises."""
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".state-", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)               # the rename itself reaches the disk
        finally:
            os.close(dfd)
        return True
    except OSError as e:
        log.error("can't save %s: %s", path, e)
        return False
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass

"""The stock-app check for fred-core (deploy/fred-core.service and fred_core.main()).

    python -m fleet.core.preflight --check-stock-app

exits EXIT_STOCK_APP_RUNNING (75) if the stock FrED app (fred-device/main.py) is running, else 0. fred-core and the
stock app drive the same pins and SPI bus, so fred-core must never start while the app runs, and the service's
pinctrl lines must not force the app's heater, fan and spool pins low. The service runs pinctrl only when this
check does NOT exit 75: any other result (0, or a broken Python) still drives the pins low. fred_core.main() exits
with the same code, which the service lists in RestartPreventExitStatus, so systemd doesn't retry every 2 s.

The detection rule is the fleet agent's (fleet/agent/fred_agent.py Hardware.app_pids): a python process whose
argv ends in main.py, with fred-device in its working folder or its arguments. Here /proc is a parameter, so tests
can use a fake process table. Run as root (as the service does) so the working folder of every user's process can
be read.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

EXIT_STOCK_APP_RUNNING = 75    # EX_TEMPFAIL; also in deploy/fred-core.service


def stock_app_pids(proc_root: str = "/proc") -> list[int]:
    """PIDs of running stock FrED apps."""
    pids = []
    root = Path(proc_root)
    try:
        entries = list(root.iterdir())
    except OSError:
        return pids
    for d in entries:
        if not d.name.isdigit():
            continue
        try:
            argv = [a.decode(errors="replace") for a in (d / "cmdline").read_bytes().split(b"\0") if a]
        except OSError:
            continue           # the process ended while we looked
        if not argv or "python" not in os.path.basename(argv[0]):
            continue
        if not any(a.endswith("main.py") for a in argv[1:]):
            continue
        try:
            cwd = os.readlink(d / "cwd")
        except OSError:
            cwd = ""
        if "fred-device" in cwd or any("fred-device" in a for a in argv):
            pids.append(int(d.name))
    return sorted(pids)


def check_stock_app(proc_root: str = "/proc", out=sys.stderr) -> int:
    """0 if the stock app is not running, else EXIT_STOCK_APP_RUNNING (with a message for the journal)."""
    pids = stock_app_pids(proc_root)
    if pids:
        print(f"fred-core not started: the stock FrED app is running (pid {', '.join(map(str, pids))}). "
              "Stop it first: both drive the same pins.", file=out)
        return EXIT_STOCK_APP_RUNNING
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["--check-stock-app"]:
        print("usage: python -m fleet.core.preflight --check-stock-app", file=sys.stderr)
        return 2
    return check_stock_app()


if __name__ == "__main__":
    sys.exit(main())

"""Tests for fred-core's systemd watchdog (fleet/core/sdnotify.py, run_loop in fleet/core/fred_core.py), the
stock-app check run before it starts (fleet/core/preflight.py) and the matching lines in deploy/fred-core.service.
No hardware, no broker, no systemd: a real unix socket in a temporary folder stands in for systemd."""
import io
import logging
import os
import shlex
import socket
import subprocess
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

from fleet.core import api, preflight
from fleet.core.fred_core import Core, run_loop
from fleet.core.sdnotify import Notifier, socket_address
from fleet.tests.test_core import Clock, StubHW, stub_deps

SERVICE = Path(__file__).resolve().parents[2] / "deploy" / "fred-core.service"


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class SdNotify(unittest.TestCase):
    def test_unset_is_a_no_op(self):
        n = Notifier(env={})
        self.assertFalse(n.enabled)
        self.assertFalse(n.ready())
        self.assertFalse(n.ping())

    def test_address_forms(self):
        self.assertEqual(socket_address("/run/systemd/notify"), "/run/systemd/notify")
        self.assertEqual(socket_address("@abc"), "\0abc")
        self.assertIsNone(socket_address(""))
        self.assertIsNone(socket_address(None))
        self.assertIsNone(socket_address("vsock:2:1234"))

    def listen(self, addr):
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        srv.bind(addr)
        srv.settimeout(2)
        self.addCleanup(srv.close)
        return srv

    def test_sends_to_a_path_socket(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notify")
            srv = self.listen(path)
            n = Notifier(env={"NOTIFY_SOCKET": path})
            self.assertTrue(n.ready())
            self.assertTrue(n.ping())
            self.assertEqual([srv.recv(64), srv.recv(64)], [b"READY=1", b"WATCHDOG=1"])
            n.close()

    def test_sends_to_an_abstract_socket(self):
        name = f"fred-core-test-{os.getpid()}-{id(self)}"
        srv = self.listen("\0" + name)
        n = Notifier(env={"NOTIFY_SOCKET": "@" + name})
        self.assertTrue(n.ping())
        self.assertEqual(srv.recv(64), b"WATCHDOG=1")
        n.close()

    def test_missing_socket_never_raises(self):
        n = Notifier(env={"NOTIFY_SOCKET": "/nonexistent/fred-core-notify"})
        self.assertFalse(n.ping())
        self.assertFalse(n.ping())


class FakeNotifier:
    def __init__(self): self.pings = 0
    def ping(self): self.pings += 1


class FakeTime:
    """monotonic() and sleep() for run_loop: sleeping moves the clock; stop after `ticks` loop passes."""

    def __init__(self, running, ticks):
        self.t, self.running, self.left = 0.0, running, ticks

    def monotonic(self): return self.t

    def sleep(self, s):
        self.t += s
        self.left -= 1
        if self.left <= 0:
            self.running.clear()


class RunLoop(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.hw = StubHW()
        self.sent = []
        self.core = Core("hung-pi", self.hw, lambda k, p: self.sent.append((k, p)), clock=self.clock,
                         deps=stub_deps())
        self.running = threading.Event()
        self.running.set()
        self.notifier = FakeNotifier()

    def run_ticks(self, n):
        ft = FakeTime(self.running, n)
        run_loop(self.core, self.running, self.notifier, monotonic=ft.monotonic, sleep=ft.sleep)

    def test_every_good_tick_pings(self):
        self.run_ticks(10)
        self.assertEqual(self.notifier.pings, 10)
        self.assertEqual(sum(1 for k, _ in self.sent if k == "telemetry"),
                         10 // round(api.TELEMETRY_PERIOD_S / api.CONTROL_PERIOD_S))

    def test_a_tick_that_raises_does_not_ping(self):
        def broken_guard(*a, **kw): raise RuntimeError("guard bug")
        self.core.guard.check = broken_guard        # every tick now fails inside _tick
        self.run_ticks(25)
        self.assertEqual(self.notifier.pings, 0)    # systemd would kill fred-core after WatchdogSec
        self.assertIn("error", [p["kind"] for k, p in self.sent if k == "event"])
        self.assertEqual(self.hw.heater, 0)

    def test_only_the_failed_ticks_miss_their_ping(self):
        real = self.core.guard.check
        calls = [0]

        def flaky(*a, **kw):
            calls[0] += 1
            if calls[0] in (3, 4):
                raise RuntimeError("one bad moment")
            return real(*a, **kw)
        self.core.guard.check = flaky
        self.run_ticks(10)
        self.assertEqual(self.notifier.pings, 8)

    def test_tick_reports_success(self):
        self.assertTrue(self.core.tick(self.clock.t))


class StockAppCheck(unittest.TestCase):
    """A fake /proc: one folder per process with cmdline (NUL-separated argv) and a cwd symlink."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proc = Path(self.tmp.name)
        (self.proc / "self").mkdir()                       # non-numeric entries are skipped
        (self.proc / "dev").mkdir()
        self.add(1, ["/sbin/init"], "/")

    def add(self, pid, argv, cwd):
        d = self.proc / str(pid)
        d.mkdir()
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
        # The cwd link points at a folder of the same path under the temporary folder (only its name matters).
        real = self.proc / "dev" / cwd.strip("/")
        real.mkdir(parents=True, exist_ok=True)
        os.symlink(real, d / "cwd")

    def test_nothing_running(self):
        self.add(200, ["/usr/bin/python3", "-m", "fleet.core.preflight", "--check-stock-app"], "/opt/fred-fleet")
        self.add(201, ["/usr/bin/python3", "other/main.py"], "/home/isaac/project")   # someone else's main.py
        self.add(202, ["/bin/bash", "fred-device/main.py"], "/home/isaac")            # not python
        self.assertEqual(preflight.stock_app_pids(str(self.proc)), [])
        self.assertEqual(preflight.check_stock_app(str(self.proc), out=io.StringIO()), 0)

    def test_stock_app_by_working_folder(self):
        self.add(300, ["/home/baran/fred-venv/bin/python", "main.py"], "/home/baran/fred-device")
        self.assertEqual(preflight.stock_app_pids(str(self.proc)), [300])
        out = io.StringIO()
        self.assertEqual(preflight.check_stock_app(str(self.proc), out=out), preflight.EXIT_STOCK_APP_RUNNING)
        self.assertIn("300", out.getvalue())

    def test_stock_app_by_argument(self):
        self.add(301, ["python3", "/home/hung/fred-copilot/fred-device/main.py"], "/home/hung")
        self.assertEqual(preflight.stock_app_pids(str(self.proc)), [301])

    def test_unreadable_process_is_skipped(self):
        (self.proc / "999").mkdir()                        # the process ended: no cmdline
        self.assertEqual(preflight.stock_app_pids(str(self.proc)), [])

    def test_missing_proc(self):
        self.assertEqual(preflight.stock_app_pids(str(self.proc / "nope")), [])

    def test_usage(self):
        with unittest.mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(preflight.main([]), 2)


class ServiceFile(unittest.TestCase):
    PINCTRL = "/usr/bin/pinctrl set 5,6,13,20 op dl"

    def lines(self):
        return [ln.strip() for ln in SERVICE.read_text().splitlines() if ln.strip() and not ln.startswith("#")]

    def value(self, key):
        return [ln.split("=", 1)[1] for ln in self.lines() if ln.startswith(key + "=")]

    def test_watchdog_settings(self):
        lines = self.lines()
        for want in ("Type=notify", "NotifyAccess=main", "WatchdogSec=2", "StateDirectory=fred-core"):
            self.assertIn(want, lines)

    def test_pins_low_before_start_and_after_stop(self):
        for key in ("ExecStartPre", "ExecStopPost"):
            cmds = self.value(key)
            self.assertEqual(len(cmds), 1, key)
            self.assertIn(self.PINCTRL, cmds[0])
            self.assertTrue(cmds[0].startswith("/bin/sh -c "), key)    # ExecStopPost needs an absolute path

    def test_no_restart_loop_while_the_stock_app_runs(self):
        codes = self.value("RestartPreventExitStatus")[0].split()
        self.assertIn(str(preflight.EXIT_STOCK_APP_RUNNING), codes)
        self.assertIn("78", codes)
        self.assertEqual(self.value("Restart"), ["always"])           # a crash still restarts

    def run_guarded(self, key, check_rc):
        """Run the unit's shell line with a fake python (exits check_rc; None: missing) and a fake pinctrl.
        True if pinctrl ran."""
        cmd = shlex.split(self.value(key)[0].replace("$$", "$"))
        self.assertEqual(cmd[:2], ["/bin/sh", "-c"])
        with tempfile.TemporaryDirectory() as d:
            py, pc, mark = Path(d, "python"), Path(d, "pinctrl"), Path(d, "ran")
            if check_rc is not None:
                py.write_text(f"#!/bin/sh\nexit {check_rc}\n")
                py.chmod(0o755)
            pc.write_text(f'#!/bin/sh\necho "$@" > {mark}\n')
            pc.chmod(0o755)
            script = cmd[2].replace("@FRED_PYTHON@", str(py)).replace("/usr/bin/pinctrl", str(pc))
            subprocess.run(["/bin/sh", "-c", script], capture_output=True, timeout=10)
            if mark.exists():
                self.assertEqual(mark.read_text().split(), "set 5,6,13,20 op dl".split())
                return True
            return False

    @unittest.skipUnless(os.path.exists("/bin/sh"), "needs /bin/sh")
    def test_pinctrl_skipped_only_while_the_stock_app_runs(self):
        for key in ("ExecStartPre", "ExecStopPost"):
            self.assertFalse(self.run_guarded(key, preflight.EXIT_STOCK_APP_RUNNING), key)
            for rc in (0, 1, 2, None):         # no stock app, a Python error, bad usage, python missing
                self.assertTrue(self.run_guarded(key, rc), (key, rc))

    def test_check_exit_code(self):
        self.assertEqual(preflight.EXIT_STOCK_APP_RUNNING, 75)


if __name__ == "__main__":
    unittest.main()

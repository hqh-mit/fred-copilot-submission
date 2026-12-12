"""Regression tests for fred-core's clocks, restarts and mode rule: the real Core, guard and control code driving
FakeHardware (no stubs, no broker).

- Wall-clock jumps (the Pis have no real-time clock; NTP can step it by hours) must not touch any safety timer.
- A latched trip survives a restart (fleet/core/tripfile.py).
- Start is refused until the hub has named the mode since this process started.
"""
import inspect
import json
import logging
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fleet import common as C
from fleet.core import api, fred_core, tripfile
from fleet.core.control import MAX_DT_S, TemperatureLoop
from fleet.core.fred_core import Core
from fleet.core.hardware import FakeHardware
from fleet.core.tripfile import UNREADABLE_TRIP, TripFile


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Rig:
    """One FrED: a monotonic clock, a wall clock that can jump, FakeHardware and a real Core."""

    def __init__(self, mode="normal", trip_file=None, temp_c=120.0, hb_mode=True):
        self.mono = Clock(5000.0)
        self.wall = Clock(1_800_000_000.0)
        self.hub_wall = Clock(self.wall.t)       # the hub's clock, which stays right
        self.hw = FakeHardware(ambient_c=22.0, speedup=1.0)
        self.sent = []
        self.core = Core("isaac-pi", self.hw, lambda k, p: self.sent.append((k, p)), clock=self.mono,
                         wall=self.wall, trip_file=trip_file)
        self.seq = 0
        first = {"temp_c": temp_c}
        if hb_mode:
            first["mode"] = mode
        self.heartbeat(**first)

    def heartbeat(self, **kw):
        self.seq += 1
        self.core.on_setpoints({"seq": self.seq, "ts": self.hub_wall.t, "user": "hub", **kw})

    def run(self, seconds, heartbeat=True):
        for i in range(int(round(seconds / api.CONTROL_PERIOD_S))):
            for c in (self.mono, self.wall, self.hub_wall):
                c.t += api.CONTROL_PERIOD_S
            self.hw.advance(api.CONTROL_PERIOD_S)
            if heartbeat and i % 5 == 0:
                self.heartbeat()
            self.core.tick()

    def request(self, action, rid=None):
        self.seq += 1
        role = api.START_ROLE if action in api.START_ACTIONS else "admin"
        self.core.on_request({"id": rid or f"r{self.seq}", "ts": self.hub_wall.t, "user": "hung",
                              "role": role, "action": action})
        return [p for k, p in self.sent if k == "reply"][-1]

    def start(self):
        self.run(0.3)
        r = self.request("start")
        assert r["ok"], r
        self.run(api.CONFIRM_MIN_S + 0.2)
        r = self.request("confirm")
        assert r["ok"], r
        assert self.core.state == "running", self.core.state

    def events(self):
        return [p["kind"] for k, p in self.sent if k == "event"]


# ---------------------------------------------------------------- finding 1: wall-clock jumps
class WallClockJump(unittest.TestCase):
    def test_defaults_are_monotonic_for_timers_and_wall_for_timestamps(self):
        self.assertIs(inspect.signature(Core).parameters["clock"].default, time.monotonic)
        core = Core("x", FakeHardware(), lambda k, p: None)
        self.assertIs(core.clock, time.monotonic)
        self.assertIs(core.wall, time.time)

    def test_clock_back_an_hour_in_shared_mode_still_loses_the_link(self):
        r = Rig(mode="shared")
        r.start()
        r.run(10)
        r.wall.t -= 3600                       # NTP steps the Pi's clock back
        r.run(api.LINK_TIMEOUT_S + 1, heartbeat=False)     # then the hub goes quiet
        self.assertEqual(r.core.state, "idle")
        self.assertEqual(r.hw.heater, 0)
        self.assertIn("link_lost", r.events())

    def test_clock_jumps_change_nothing_in_the_control_loop(self):
        results = []
        for jump in (0, 3600, -3600):
            r = Rig(mode="normal")
            r.start()
            r.run(60)
            r.wall.t += jump
            r.run(60)
            results.append((round(r.hw.temp_c, 6), round(r.hw.heater, 6), round(r.core.loop.pid.integral, 6)))
        self.assertEqual(results[1], results[0])
        self.assertEqual(results[2], results[0])

    def test_arm_window_ignores_the_wall_clock(self):
        r = Rig()
        r.run(0.3)
        self.assertTrue(r.request("start")["ok"])
        r.wall.t -= 3600
        r.run(C.ARM_WINDOW_S + 1)
        self.assertEqual(r.core.state, "idle")
        self.assertIn("arm_expired", r.events())

    def test_stop_works_whatever_the_wall_clock_says(self):
        r = Rig()
        r.start()
        r.wall.t -= 3600                       # the Pi is an hour behind the hub now
        self.assertFalse(r.request("start")["ok"])         # a start must be fresh: refused
        self.assertTrue(r.request("stop")["ok"])
        self.assertEqual(r.core.state, "idle")
        self.assertEqual(r.hw.heater, 0)

        r = Rig()
        r.start()
        r.run(2.0)
        self.assertGreater(r.hw.heater, 0)
        r.wall.t += 3600                       # an hour ahead: the dashboard's Stop (agent cmd topic) still works
        r.core.on_agent_cmd({"id": "c1", "ts": r.hub_wall.t, "user": "Hung", "role": "kiosk", "action": "stop"})
        self.assertEqual(r.core.state, "idle")
        self.assertEqual(r.hw.heater, 0)

    def test_timestamps_are_wall_time_and_ages_monotonic(self):
        r = Rig()
        r.run(1.0)
        r.wall.t += 3600
        t = r.core.telemetry()
        self.assertEqual(t["ts"], r.wall.t)
        self.assertLess(t["link_age_s"], 1.0)
        r.core.event("error", "x")
        self.assertEqual(r.sent[-1][1]["ts"], r.wall.t)


class LoopTimeStep(unittest.TestCase):
    def test_long_gap_adds_at_most_max_dt_to_the_integral(self):
        loop = TemperatureLoop()
        loop.step(0.0, 25.0, 150.0, 1.0, 0.01, 0.0)
        loop.step(3600.0, 25.0, 150.0, 1.0, 0.01, 0.0)       # an hour between two ticks
        self.assertLessEqual(loop.pid.integral, 125.0 * (loop.period_s + MAX_DT_S) + 1e-9)

    def test_time_going_back_repeats_then_carries_on(self):
        loop = TemperatureLoop()
        loop.step(100.0, 25.0, 150.0, 1.0, 0.01, 0.0)
        before = loop.pid.integral
        out = loop.step(50.0, 25.0, 150.0, 1.0, 0.01, 0.0)    # back 50 s
        self.assertEqual(loop.pid.integral, before)
        self.assertEqual(out, loop.output)
        loop.step(50.1, 25.0, 150.0, 1.0, 0.01, 0.0)          # next tick: a normal 0.1 s step
        self.assertAlmostEqual(loop.pid.integral - before, 125.0 * 0.1, places=6)


# ---------------------------------------------------------------- finding 4: restarts
class TripSurvivesRestart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state" / "trip.json"

    def saved(self):
        return json.loads(self.path.read_text())["trip"]

    def test_trip_is_kept_until_cleared_when_cool(self):
        r = Rig(trip_file=self.path)
        r.start()
        r.hw.force_temp(api.CUTOFF_C + 10)
        r.run(2.5)
        self.assertEqual(r.core.state, "tripped")
        trip = r.core.guard.trip
        self.assertEqual(self.saved(), trip)

        r2 = Rig(trip_file=self.path)          # fred-core restarted (crash, watchdog, reboot)
        r2.hw.force_temp(api.CUTOFF_C + 10)
        self.assertEqual(r2.core.state, "tripped")
        self.assertEqual(r2.core.guard.trip, trip)
        self.assertIn("trip", r2.events())
        r2.run(0.5)
        self.assertEqual(r2.core.state, "tripped")
        self.assertEqual(r2.hw.heater, 0)
        self.assertFalse(r2.request("start")["ok"])
        r2.hw.force_temp(api.CLEAR_BELOW_C + 5)
        r2.run(2.5)
        self.assertFalse(r2.request("clear_trip")["ok"])      # still too hot to clear
        r2.hw.force_temp(30.0)
        r2.run(2.5)
        self.assertTrue(r2.request("clear_trip")["ok"])
        self.assertIsNone(self.saved())

        r3 = Rig(trip_file=self.path)
        self.assertEqual(r3.core.state, "idle")
        self.assertIsNone(r3.core.guard.trip)

    def test_missing_file_is_no_trip(self):
        self.assertEqual(Rig(trip_file=self.path).core.state, "idle")

    def test_damaged_file_starts_tripped(self):
        self.path.parent.mkdir(parents=True)
        for text in ("{not json", "", '{"trip": 5}', "[]"):
            self.path.write_text(text)
            r = Rig(trip_file=self.path)
            self.assertEqual(r.core.state, "tripped", text)
            self.assertEqual(r.core.guard.trip, UNREADABLE_TRIP)
        r.hw.force_temp(25.0)
        r.run(0.3)
        self.assertTrue(r.request("clear_trip")["ok"])
        self.assertIsNone(self.saved())

    def test_failed_save_is_reported(self):
        r = Rig(trip_file=self.path)
        r.start()
        r.hw.force_temp(api.CUTOFF_C + 10)
        with mock.patch.object(tripfile.os, "replace", side_effect=OSError("disk full")):
            r.run(2.5)
        self.assertEqual(r.core.state, "tripped")
        self.assertEqual(r.hw.heater, 0)
        self.assertTrue(any(k == "event" and p["kind"] == "error" and "save the trip" in p["detail"]
                            for k, p in r.sent))
        self.assertEqual(os.listdir(self.path.parent), [])     # the temporary file was removed

    def test_unreadable_path_starts_tripped(self):
        blocker = Path(self.tmp.name) / "blocker"
        blocker.write_text("a file where the folder should be")
        r = Rig(trip_file=blocker / "trip.json")
        self.assertEqual(r.core.state, "tripped")
        self.assertEqual(r.core.guard.trip, UNREADABLE_TRIP)

    def test_save_is_atomic_and_leaves_no_temporary_files(self):
        f = TripFile(self.path)
        self.assertTrue(f.save("Over temperature", ts=1.0))
        self.assertTrue(f.save(None, ts=2.0))
        self.assertEqual(sorted(os.listdir(self.path.parent)), ["trip.json"])
        self.assertIsNone(f.load())

    def test_default_path(self):
        self.assertEqual(tripfile.default_path({}, {}), Path("/var/lib/fred-core/trip.json"))
        self.assertEqual(tripfile.default_path({}, {"STATE_DIRECTORY": "/run/x:/run/y"}), Path("/run/x/trip.json"))
        self.assertEqual(tripfile.default_path({"FRED_CORE_TRIP_FILE": "/tmp/t.json"}, {}), Path("/tmp/t.json"))


class ModeAfterRestart(unittest.TestCase):
    def test_start_refused_until_the_hub_names_the_mode(self):
        r = Rig(hb_mode=False)                 # heartbeats without "mode"
        r.run(1.0)
        reply = r.request("start")
        self.assertFalse(reply["ok"])
        self.assertIn("No mode from the hub", reply["error"])
        self.assertEqual(r.core.state, "idle")
        r.heartbeat(mode="normal")
        self.assertTrue(r.request("start")["ok"])
        self.assertEqual(r.core.state, "armed")


# ---------------------------------------------------------------- finding 2: main() and the stock app
class MainRefusesWithStockApp(unittest.TestCase):
    def test_exits_75_before_touching_hardware(self):
        env = {"FRED_PI": "isaac-pi", "FRED_MACHINE": "1", "FRED_MQTT_PASS": "x"}
        with mock.patch.object(fred_core, "load_env", return_value=env), \
                mock.patch.object(fred_core.preflight, "check_stock_app", return_value=75), \
                mock.patch("fleet.core.hardware.RealHardware", side_effect=AssertionError("touched hardware")), \
                mock.patch("logging.basicConfig"):
            with self.assertRaises(SystemExit) as cm:
                fred_core.main()
        self.assertEqual(cm.exception.code, 75)


class MainLoadsTheCameraBeforeTheWatchdog(unittest.TestCase):
    """Loading OpenCV after READY=1 took over 2 s on a Pi whose memory the model had filled, so systemd killed
    fred-core again and again."""
    def test_camera_libraries_are_loaded_before_ready(self):
        calls = []
        camera, notifier = mock.Mock(), mock.Mock()
        camera.load.side_effect = lambda: calls.append("load")
        notifier.ready.side_effect = lambda: calls.append("ready")
        with tempfile.TemporaryDirectory() as tmp:
            env = {"FRED_PI": "isaac-pi", "FRED_MACHINE": "1", "FRED_MQTT_PASS": "x", "FRED_LEDS": "0",
                   "FRED_CORE_TRIP_FILE": str(Path(tmp) / "trip.json")}
            with mock.patch.object(fred_core, "load_env", return_value=env), \
                    mock.patch.object(fred_core.preflight, "check_stock_app", return_value=0), \
                    mock.patch.object(fred_core, "Notifier", return_value=notifier), \
                    mock.patch.object(fred_core, "run_loop", lambda core, running, *a, **k: running.clear()), \
                    mock.patch("fleet.core.hardware.RealHardware"), \
                    mock.patch("fleet.core.current_sensor.SpoolCurrent"), \
                    mock.patch("fleet.core.vision.Camera", return_value=camera), \
                    mock.patch("paho.mqtt.client.Client"), \
                    mock.patch.object(fred_core, "keep_in_ram"), \
                    mock.patch("faulthandler.enable"), mock.patch("signal.signal"), \
                    mock.patch("time.sleep"), mock.patch("logging.basicConfig"):
                fred_core.main()
        self.assertEqual(calls, ["load", "ready"])


if __name__ == "__main__":
    unittest.main()

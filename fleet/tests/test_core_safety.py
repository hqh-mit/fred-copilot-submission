"""Adjustable safety limits: who may change them, what is refused, that the guard uses them, and that they last."""
import json
import tempfile
import unittest
from pathlib import Path

from fleet.core import api, safety
from fleet.core.fred_core import Core
from fleet.core.guard import Guard
from fleet.core.hardware import FakeHardware

PI = "isaac-pi"


class Validate(unittest.TestCase):
    def test_defaults_are_the_200_degree_decision(self):
        self.assertEqual(safety.defaults()["cutoff_c"], 200.0)
        self.assertEqual(set(safety.defaults()), set(api.SAFETY))

    def test_one_bad_entry_changes_nothing(self):
        for bad in ({"cutoff_c": 201}, {"cutoff_c": 99}, {"cutoff_c": "190"}, {"cutoff_c": float("nan")},
                    {"cutoff_c": True}, {"sensor_reads": 2.5}, {"nonsense": 1}, {}, None,
                    {"link_s": 3, "no_rise_s": 10_000}):
            new, err = safety.validate(bad, safety.defaults())
            self.assertIsNone(new, bad)
            self.assertTrue(err, bad)

    def test_missing_or_damaged_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / safety.FILE_NAME
            self.assertEqual(safety.load(path), safety.defaults())
            path.write_text("{not json")
            self.assertEqual(safety.load(path), safety.defaults())
            path.write_text(json.dumps({"cutoff_c": 900}))
            self.assertEqual(safety.load(path), safety.defaults())


class GuardUsesLimits(unittest.TestCase):
    def guard(self, **changes):
        g = Guard()
        g.limits = {**safety.defaults(), **changes}
        return g

    def test_lower_cutoff_trips_and_clears_20_below_it(self):
        g = self.guard(cutoff_c=170.0)

        def held_at(temp_c):                              # 2 s of steady readings
            return [g.check(0.0, temp_c, "normal", None) for _ in range(api.AVERAGE_READS)][-1]

        self.assertIsNone(held_at(169.9).trip)
        self.assertIn("cutoff 170", held_at(170.1).trip)
        held_at(150.0)
        self.assertIsNotNone(g.clear(150.0))
        held_at(149.9)
        self.assertIsNone(g.clear(149.9))

    def test_sensor_reads(self):
        g = self.guard(sensor_reads=1)
        self.assertIsNotNone(g.check(0.0, None, "normal", None).trip)

    def test_link_timeout(self):
        g = self.guard(link_s=5.0)
        self.assertTrue(g.check(4.0, 25.0, "shared", 0.0).outputs_allowed)
        self.assertFalse(g.check(5.5, 25.0, "shared", 0.0).outputs_allowed)


class DismissSpoolWarning(unittest.TestCase):
    def setUp(self):
        self.sent, self.now = [], 100.0
        self.core = Core(PI, FakeHardware(), lambda *a, **k: self.sent.append(a),
                         clock=lambda: self.now, wall=lambda: self.now, trip_file=None)
        self.core.state = "running"
        self.core.out["spool_pct"] = 35.0

    def stall(self, seconds=api.SPOOL_WARN_AFTER_S + 1):
        self.core._spool_check(self.now, 0.0)
        self.now += seconds
        self.core._spool_check(self.now, 0.0)

    def ask(self, role="kiosk"):
        self.sent.clear()
        self.now += 1
        self.core.on_request({"id": f"a{self.now}", "action": "ack_alert", "role": role,
                              "user": "host-pi touchscreen", "ts": self.now})
        return self.sent[-1][1]

    def test_dismiss_quietens_until_the_run_ends(self):
        self.assertFalse(self.ask()["ok"])                       # nothing to dismiss yet
        self.stall()
        self.assertTrue(self.ask()["ok"])
        self.assertTrue(self.core.spool_warning and self.core.spool_seen)
        self.core._spool_check(self.now, None)
        self.assertTrue(self.core.spool_seen)
        self.core._set_state("idle")
        self.assertFalse(self.core.spool_seen)

    def test_working_encoder_makes_a_later_stall_news_again(self):
        self.stall()
        self.ask()
        self.core._spool_check(self.now, 30.0)
        self.stall()
        self.assertTrue(self.core.spool_warning)
        self.assertFalse(self.core.spool_seen)


class SpoolJam(unittest.TestCase):
    """The jam trip, on the guard alone: readings 0.25 s apart, as the sensor gives them."""

    def setUp(self):
        self.g = Guard()
        self.g.limits = {**safety.defaults(), "spool_jam_ma": 600}
        self.t = 0.0

    def feed(self, seconds, ma, spool=50.0, g=None):
        got = None
        for _ in range(int(round(seconds / 0.25))):
            self.t += 0.25
            got = (g or self.g).check(self.t, 25.0, "normal", None, spool_pct=spool, current=(ma, self.t))
        return got

    def test_off_until_a_limit_is_set(self):
        self.assertEqual(safety.defaults()["spool_jam_ma"], 0)
        self.assertIsNone(self.feed(10, 3000.0, g=Guard()).trip)

    def test_high_current_held_for_a_second_trips(self):
        self.assertIsNone(self.feed(5, 200.0).trip)
        self.assertIsNone(self.feed(1.0, 800.0).trip)             # 0.75 s from the first high reading
        got = self.feed(0.25, 800.0)
        self.assertIn("Spool jam: 800 mA", got.trip)
        self.assertFalse(got.outputs_allowed)

    def test_the_time_can_be_changed(self):
        self.g.limits["spool_jam_s"] = 3.0
        self.feed(5, 200.0)
        self.assertIsNone(self.feed(3.0, 800.0).trip)             # 2.75 s from the first high reading
        self.assertEqual(self.feed(0.25, 800.0).trip, "Spool jam: 800 mA for 3.0 s (limit 600 mA for 3 s)")

    def test_a_short_spike_does_not(self):
        self.feed(5, 200.0)
        for _ in range(10):
            self.feed(0.75, 800.0)
            self.feed(0.25, 200.0)
        self.assertIsNone(self.g.trip)

    def test_start_up_surge_is_ignored_but_a_jam_from_the_start_is_not(self):
        self.assertIsNone(self.feed(api.JAM_SETTLE_S, 900.0).trip)
        self.assertIsNotNone(self.feed(api.JAM_HOLD_S + 0.25, 900.0).trip)

    def test_turning_the_power_up_starts_the_settle_time_again(self):
        self.feed(5, 200.0, spool=30.0)
        self.assertIsNone(self.feed(api.JAM_SETTLE_S, 900.0, spool=60.0).trip)

    def test_small_power_changes_do_not_hide_a_jam(self):
        self.feed(5, 200.0, spool=50.0)
        got = None
        for i in range(12):
            got = self.feed(0.25, 900.0, spool=50.0 + (i % 2) * 2)
        self.assertIsNotNone(got.trip)

    def test_one_old_reading_repeated_never_trips(self):
        self.feed(5, 200.0)
        stuck = self.t
        for i in range(30):
            got = self.g.check(stuck + 0.1 * i, 25.0, "normal", None, spool_pct=50.0, current=(900.0, stuck))
        self.assertIsNone(got.trip)

    def test_nothing_with_the_spool_off_or_no_reading(self):
        self.assertIsNone(self.feed(10, 900.0, spool=0.0).trip)
        for i in range(40):
            got = self.g.check(20.0 + 0.25 * i, 25.0, "normal", None, spool_pct=50.0, current=None)
        self.assertIsNone(got.trip)

    def test_sensor_wired_backwards_still_trips(self):
        self.assertIsNotNone(self.feed(5, -900.0).trip)

    def test_clear_then_it_can_trip_again(self):
        self.feed(5, 900.0)
        self.assertIsNone(self.g.clear(25.0))
        self.assertIsNone(self.feed(api.JAM_SETTLE_S, 900.0).trip)
        self.assertIsNotNone(self.feed(2, 900.0).trip)


class FakeSensor:
    def __init__(self, clock):
        self.clock, self.ma, self.answers = clock, 200.0, True

    def sample(self):
        return (self.ma, self.clock()) if self.answers else None

    def latest(self):
        return (self.ma, 12.0) if self.answers else (None, None)


class CoreStopsAJam(unittest.TestCase):
    """The whole core with fake hardware: a jam switches every output off and stays latched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.trip_file = Path(tmp.name) / "trip.json"
        self.sent, self.now = [], 100.0
        self.sensor = FakeSensor(lambda: self.now)
        self.hw = FakeHardware()
        self.core = self.make()
        self.core.on_setpoints({"seq": 0, "ts": self.now, "user": "hub", "mode": "normal", "spool_pct": 50})
        self.press("set_limits", limits={"spool_jam_ma": 600})

    def make(self):
        return Core(PI, self.hw, lambda *a: self.sent.append(a), clock=lambda: self.now, wall=lambda: self.now,
                    trip_file=self.trip_file, current=self.sensor)

    def press(self, action, **extra):
        self.n = getattr(self, "n", 0) + 1
        self.core.on_request({"id": f"j{self.n}", "action": action, "role": api.START_ROLE,
                              "user": "host-pi touchscreen", "ts": self.now, **extra})
        reply = [a[1] for a in self.sent if a[0] == "reply"][-1]
        self.assertTrue(reply["ok"], (action, reply))

    def run_for(self, seconds):
        for _ in range(int(round(seconds / api.CONTROL_PERIOD_S))):
            self.now += api.CONTROL_PERIOD_S
            self.core.tick(self.now)

    def spool_on(self):
        self.run_for(0.2)
        self.press("start")
        self.run_for(1.0)
        self.press("confirm")
        self.press("spool_on")
        self.run_for(4.0)

    def errors(self):
        return [a[1]["detail"] for a in self.sent if a[0] == "event" and a[1]["kind"] == "error"]

    def test_jam_trips_everything_off_and_survives_a_restart(self):
        self.spool_on()
        self.assertEqual((self.core.state, self.core.out["spool_pct"]), ("running", 50.0))
        self.sensor.ma = 900.0
        self.run_for(1.5)
        self.assertEqual(self.core.state, "tripped")
        self.assertEqual(set(self.core.out.values()), {0.0})
        self.assertIn("Spool jam", self.core.telemetry()["trip"])
        self.assertEqual(self.make().state, "tripped")
        self.press("clear_trip")
        self.assertEqual(self.core.state, "idle")

    def test_says_when_it_cannot_see_the_current(self):
        self.spool_on()
        self.sensor.answers = False
        self.run_for(api.JAM_BLIND_S + 0.5)
        self.assertTrue(any("blind" in e for e in self.errors()))
        self.assertEqual(self.core.state, "running")


class CoreKeepsLimits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.trip_file = Path(tmp.name) / "trip.json"
        self.sent = []
        self.now = 100.0

    def core(self):
        return Core(PI, FakeHardware(), lambda *a, **k: self.sent.append(a),
                    clock=lambda: self.now, wall=lambda: self.now, trip_file=self.trip_file)

    def ask(self, core, limits, role="kiosk"):
        self.sent.clear()
        self.now += 1        # a new request id every time
        core.on_request({"id": f"r{self.now}", "action": "set_limits", "limits": limits, "role": role,
                             "user": "host-pi touchscreen", "ts": self.now})
        return json.dumps([list(a) for a in self.sent], default=str)

    def test_only_the_touchscreen(self):
        core = self.core()
        for role in ("admin", "operator", "voice"):
            self.ask(core, {"cutoff_c": 150}, role=role)
            self.assertEqual(core.safety["cutoff_c"], 200.0, role)

    def test_saved_applied_reported_and_kept_across_a_restart(self):
        core = self.core()
        self.ask(core, {"cutoff_c": 180, "link_s": 4})
        self.assertEqual(core.guard.limits["cutoff_c"], 180.0)
        self.assertEqual(core.telemetry()["safety"]["link_s"], 4.0)
        self.assertEqual(self.core().guard.limits["cutoff_c"], 180.0)

    def test_refused_value_keeps_the_old_one(self):
        core = self.core()
        self.assertIn("200", self.ask(core, {"cutoff_c": 250}))
        self.assertEqual(core.safety["cutoff_c"], 200.0)
        self.assertEqual(self.core().safety["cutoff_c"], 200.0)


if __name__ == "__main__":
    unittest.main()

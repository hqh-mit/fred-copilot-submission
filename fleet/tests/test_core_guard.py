"""Tests for fred-core's safety guard, setpoint check and control maths (fleet/core/guard.py, fleet/core/control.py).
Pure logic: no hardware, no MQTT, no clock."""
import importlib.util
import math
import unittest
from pathlib import Path

from fleet.core import api
from fleet.core.control import (PID, PULSES_PER_REVOLUTION, LoopTimer, LowPassFilter, SpoolRate,
                                TemperatureLoop)
from fleet.core.guard import NO_RISE_TRIP, Guard, validate_setpoints

STOCK_CONTROLLER = Path(__file__).resolve().parents[2] / "fred-device" / "controller.py"


def load_stock_controller():
    """The folder name has a hyphen, so it can't be imported normally."""
    spec = importlib.util.spec_from_file_location("stock_controller", STOCK_CONTROLLER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GOOD = 100.0   # a normal reading, well under the cutoff


class GuardTemperature(unittest.TestCase):
    def test_below_cutoff_allows_outputs(self):
        r = Guard().check(0.0, api.CUTOFF_C - 0.1, "normal", None)
        self.assertTrue(r.outputs_allowed)
        self.assertIsNone(r.trip)
        self.assertFalse(r.newly_tripped)

    def test_exactly_at_cutoff_trips_and_latches(self):
        g = Guard()
        r = g.check(0.0, api.CUTOFF_C, "normal", None)
        self.assertFalse(r.outputs_allowed)
        self.assertTrue(r.newly_tripped)
        self.assertEqual(r.trip, "Over temperature: 200.0 °C average (cutoff 200 °C)")
        # Cooling down does not release it on its own.
        r = g.check(0.1, 25.0, "normal", None)
        self.assertFalse(r.outputs_allowed)
        self.assertFalse(r.newly_tripped)
        self.assertEqual(r.trip, "Over temperature: 200.0 °C average (cutoff 200 °C)")

    def test_infinite_reading_trips(self):
        r = Guard().check(0.0, math.inf, "normal", None)
        self.assertFalse(r.outputs_allowed)
        self.assertTrue(r.trip.startswith("Over temperature"))

    def test_bad_reads_latch_after_limit(self):
        g = Guard()
        for i in range(api.THERMISTOR_FAULT_READS - 1):
            r = g.check(i, None, "normal", None)
            self.assertIsNone(r.trip)
            self.assertTrue(r.outputs_allowed)
        r = g.check(10, None, "normal", None)
        self.assertEqual(r.trip, "No temperature reading (thermistor open/shorted or ADC error)")
        self.assertTrue(r.newly_tripped)
        self.assertFalse(r.outputs_allowed)
        r = g.check(11, GOOD, "normal", None)
        self.assertFalse(r.outputs_allowed)

    def test_nan_counts_as_bad_read(self):
        g = Guard()
        for i in range(api.THERMISTOR_FAULT_READS):
            r = g.check(i, float("nan"), "normal", None)
        self.assertEqual(r.trip, "No temperature reading (thermistor open/shorted or ADC error)")

    def test_two_bad_then_good_does_not_trip(self):
        g = Guard()
        for _ in range(2):
            for i in range(api.THERMISTOR_FAULT_READS - 1):
                self.assertIsNone(g.check(i, None, "normal", None).trip)
            self.assertIsNone(g.check(5, GOOD, "normal", None).trip)
        self.assertEqual(g.bad_reads, 0)

    def test_first_trip_reason_is_kept(self):
        g = Guard()
        g.check(0, api.CUTOFF_C + 10, "normal", None)
        for i in range(5):
            r = g.check(i, None, "normal", None)
        self.assertTrue(r.trip.startswith("Over temperature: 210.0"))
        self.assertFalse(r.newly_tripped)


class GuardAverage(unittest.TestCase):
    """The thermistor sends single readings that are tens of °C wrong: only the 2 s average may trip the cutoff."""

    def feed(self, g, temp_c, n=api.AVERAGE_READS):
        r = None
        for i in range(n):
            r = g.check(i * 0.1, temp_c, "normal", None)
        return r

    def test_spikes_from_the_real_recording_do_not_trip(self):
        g = Guard()
        self.feed(g, 95.0)
        for c in (211.5, 96.5, 211.5, 93.6, 131.0):
            self.assertIsNone(g.check(5.0, c, "normal", None).trip)

    def test_real_overheat_trips_within_the_window(self):
        g = Guard()
        self.feed(g, 180.0)
        for n in range(1, api.AVERAGE_READS + 1):
            if g.check(5.0, 215.0, "normal", None).trip:
                break
        self.assertTrue(g.trip.startswith("Over temperature"))
        self.assertLessEqual(n, 12)

    def test_spike_after_clear_does_not_trip_again(self):
        g = Guard()
        self.feed(g, 210.0)
        self.feed(g, 95.0)
        self.assertIsNone(g.clear(95.0))
        self.assertIsNone(g.check(9.0, 211.5, "normal", None).trip)

    def test_clear_looks_at_the_average_not_one_low_reading(self):
        g = Guard()
        self.feed(g, 210.0)
        g.check(5.0, 95.0, "normal", None)
        self.assertIn("wait until below", g.clear(95.0))


class GuardNoRise(unittest.TestCase):
    """Heater on hard, temperature not rising: a thermistor that has come loose and reads room temperature."""
    SP = 100.0

    def feed(self, g, t0, t1, temp_at, heater=100.0, step=1.0):
        r, t = None, t0
        while t <= t1 + 1e-9:
            c = temp_at(t)
            r = g.check(t, c, "normal", None, heater_pct=heater, filtered_c=c, setpoint_c=self.SP)
            if r.trip:
                return r, t
            t += step
        return r, None

    def test_flat_reading_at_full_heat_trips_after_window(self):
        g = Guard()
        r, at = self.feed(g, 0.0, 300.0, lambda t: 22.0)
        self.assertEqual(r.trip, NO_RISE_TRIP)
        self.assertTrue(r.newly_tripped)
        self.assertFalse(r.outputs_allowed)
        self.assertAlmostEqual(at, api.NO_RISE_WINDOW_S)
        self.assertIsNone(g.clear(22.0))                     # cool, so it can be cleared

    def test_slow_but_real_rise_does_not_trip(self):
        rate = api.NO_RISE_MIN_C / api.NO_RISE_WINDOW_S * 1.2   # just fast enough
        r, at = self.feed(Guard(), 0.0, 600.0, lambda t: min(85.0, 22.0 + rate * t))
        self.assertIsNone(at, r.trip)

    def test_too_slow_rise_trips(self):
        rate = api.NO_RISE_MIN_C / api.NO_RISE_WINDOW_S * 0.8
        r, at = self.feed(Guard(), 0.0, 600.0, lambda t: 22.0 + rate * t)
        self.assertEqual(r.trip, NO_RISE_TRIP)

    def test_low_duty_never_trips(self):
        r, at = self.feed(Guard(), 0.0, 600.0, lambda t: 22.0, heater=api.NO_RISE_DUTY_PCT - 1)
        self.assertIsNone(at)

    def test_near_setpoint_never_trips(self):
        # Holding just under the setpoint at high duty (strong fan, say) is not a loose thermistor.
        r, at = self.feed(Guard(), 0.0, 600.0, lambda t: self.SP - api.NO_RISE_BELOW_SP_C + 1)
        self.assertIsNone(at)

    def test_a_dip_in_duty_restarts_the_window(self):
        g = Guard()
        self.feed(g, 0.0, api.NO_RISE_WINDOW_S - 10, lambda t: 22.0)
        g.check(200.0, 22.0, "normal", None, heater_pct=0.0, filtered_c=22.0, setpoint_c=self.SP)
        r, at = self.feed(g, 201.0, 201.0 + api.NO_RISE_WINDOW_S - 10, lambda t: 22.0)
        self.assertIsNone(at)

    def test_missing_values_never_trip(self):
        g = Guard()
        for t in range(0, 400):
            r = g.check(float(t), 22.0, "normal", None)           # old callers: no heater information
            r = g.check(t + 0.5, 22.0, "normal", None, heater_pct=100.0, filtered_c=None, setpoint_c=self.SP)
        self.assertIsNone(r.trip)


class GuardLink(unittest.TestCase):
    def test_timeout_blocks_in_linked_modes(self):
        for mode in api.LINKED_MODES:
            with self.subTest(mode=mode):
                g = Guard()
                r = g.check(10.0, GOOD, mode, 10.0 - api.LINK_TIMEOUT_S)    # exactly at the limit: still fine
                self.assertTrue(r.link_ok)
                self.assertTrue(r.outputs_allowed)
                self.assertAlmostEqual(r.link_age_s, api.LINK_TIMEOUT_S)
                r = g.check(10.01, GOOD, mode, 10.0 - api.LINK_TIMEOUT_S)
                self.assertFalse(r.link_ok)
                self.assertFalse(r.outputs_allowed)
                self.assertTrue(r.link_changed)
                self.assertIsNone(r.trip)                                    # not latched
                r = g.check(10.5, GOOD, mode, 10.4)                         # setpoints are back
                self.assertTrue(r.link_ok)
                self.assertTrue(r.outputs_allowed)
                self.assertTrue(r.link_changed)
                r = g.check(10.6, GOOD, mode, 10.4)
                self.assertFalse(r.link_changed)

    def test_timeout_ignored_in_normal(self):
        g = Guard()
        r = g.check(1000.0, GOOD, "normal", 0.0)
        self.assertTrue(r.link_ok)
        self.assertTrue(r.outputs_allowed)
        self.assertEqual(r.link_age_s, 1000.0)
        r = g.check(1001.0, GOOD, "normal", None)
        self.assertTrue(r.outputs_allowed)
        self.assertIsNone(r.link_age_s)

    def test_never_received_blocks_in_shared(self):
        r = Guard().check(0.0, GOOD, "shared", None)
        self.assertFalse(r.link_ok)
        self.assertFalse(r.outputs_allowed)
        self.assertIsNone(r.link_age_s)
        self.assertFalse(r.link_changed)        # the first check never reports a change

    def test_unknown_mode_fails_closed(self):
        r = Guard().check(0.0, GOOD, "bogus", None)
        self.assertFalse(r.outputs_allowed)

    def test_trip_blocks_even_with_good_link(self):
        g = Guard()
        g.check(0.0, 200.0, "shared", 0.0)
        r = g.check(0.1, GOOD, "shared", 0.1)
        self.assertTrue(r.link_ok)
        self.assertFalse(r.outputs_allowed)


class GuardClear(unittest.TestCase):
    def tripped(self):
        g = Guard()
        g.check(0.0, api.CUTOFF_C + 5, "normal", None)
        return g

    def read(self, g, temp_c):
        """2 s of steady readings, so the average is that temperature."""
        for i in range(api.AVERAGE_READS):
            g.check(1.0 + i * 0.1, temp_c, "normal", None)

    def test_clear_refused_at_and_above_limit(self):
        g = self.tripped()
        self.read(g, api.CLEAR_BELOW_C)
        reason = g.clear(api.CLEAR_BELOW_C)
        self.assertIn("180", reason)
        self.assertIsNotNone(g.trip)
        self.assertIsNotNone(g.clear(api.CLEAR_BELOW_C + 10))
        self.assertIsNotNone(g.trip)

    def test_clear_refused_without_reading(self):
        g = self.tripped()
        self.assertIsNotNone(g.clear(None))
        self.assertIsNotNone(g.clear(float("nan")))
        self.assertIsNotNone(g.trip)

    def test_clear_below_limit(self):
        g = self.tripped()
        self.read(g, api.CLEAR_BELOW_C - 0.1)
        self.assertIsNone(g.clear(api.CLEAR_BELOW_C - 0.1))
        self.assertIsNone(g.trip)
        r = g.check(1.0, GOOD, "normal", None)
        self.assertTrue(r.outputs_allowed)
        self.assertFalse(r.newly_tripped)

    def test_thermistor_trip_clears_with_good_reading(self):
        g = Guard()
        for i in range(api.THERMISTOR_FAULT_READS):
            g.check(i, None, "normal", None)
        self.assertIsNone(g.clear(30.0))
        self.assertEqual(g.bad_reads, 0)
        # The count starts again from zero after a clear.
        self.assertIsNone(g.check(9, None, "normal", None).trip)

    def test_clear_with_nothing_latched(self):
        self.assertIsNone(Guard().clear(200.0))


class ValidateSetpoints(unittest.TestCase):
    def current(self):
        return dict(api.DEFAULTS, mode="normal")

    def test_partial_update_keeps_other_values(self):
        new, err = validate_setpoints({"seq": 3, "ts": 1.0, "user": "hung", "temp_c": 120}, self.current())
        self.assertIsNone(err)
        self.assertEqual(new["temp_c"], 120.0)
        self.assertIsInstance(new["temp_c"], float)
        for k in api.LIMITS:
            if k != "temp_c":
                self.assertEqual(new[k], api.DEFAULTS[k])
        self.assertEqual(new["mode"], "normal")

    def test_does_not_change_current(self):
        cur = self.current()
        validate_setpoints({"fan_pct": 50}, cur)
        self.assertEqual(cur["fan_pct"], api.DEFAULTS["fan_pct"])

    def test_heartbeat_only(self):
        new, err = validate_setpoints({"seq": 1, "ts": 2.0, "user": "hub"}, self.current())
        self.assertIsNone(err)
        self.assertEqual(new, self.current())

    def test_limits_inclusive(self):
        for k, (lo, hi) in api.LIMITS.items():
            for v in (lo, hi):
                new, err = validate_setpoints({k: v}, self.current())
                self.assertIsNone(err, (k, v))
                self.assertEqual(new[k], v)

    def test_out_of_range_rejects_whole_message(self):
        new, err = validate_setpoints({"fan_pct": 50, "temp_c": 150.01}, self.current())
        self.assertIsNone(new)
        self.assertIn("temp_c", err)
        self.assertIsNone(validate_setpoints({"temp_c": 64.9}, self.current())[0])
        self.assertIsNone(validate_setpoints({"extruder_rpm": -1}, self.current())[0])

    def test_rejects_nan_inf_and_non_numbers(self):
        for v in (float("nan"), float("inf"), -float("inf"), "95", None, True, [95]):
            with self.subTest(v=v):
                new, err = validate_setpoints({"temp_c": v}, self.current())
                self.assertIsNone(new)
                self.assertIn("temp_c", err)

    def test_mode(self):
        new, err = validate_setpoints({"mode": "shared"}, self.current())
        self.assertIsNone(err)
        self.assertEqual(new["mode"], "shared")
        new, err = validate_setpoints({"mode": "turbo", "fan_pct": 10}, self.current())
        self.assertIsNone(new)
        self.assertIn("turbo", err)
        new, _ = validate_setpoints({}, dict(api.DEFAULTS))
        self.assertEqual(new["mode"], "normal")

    def test_unknown_keys_rejected(self):
        new, err = validate_setpoints({"heater_pct": 100}, self.current())
        self.assertIsNone(new)
        self.assertIn("heater_pct", err)

    def test_not_a_dict(self):
        self.assertIsNone(validate_setpoints([1, 2], self.current())[0])


class StockMatch(unittest.TestCase):
    """PID and LowPassFilter must behave exactly like the stock app's."""

    @classmethod
    def setUpClass(cls):
        cls.stock = load_stock_controller()

    def test_pid_matches_stock(self):
        temps = [25.0, 30.0, 41.5, 60.2, 80.0, 95.3, 104.0, 99.1, 97.0, 95.5, 94.8, 95.0]
        dts = [0.1, 0.11, 0.09, 0.1, 0.12, 0.1, 0.1, 0.08, 0.1, 0.1, 0.13, 0.1]
        for tau in (0.0, 0.3):
            ours = PID(0, 0, 0, 0.1, output_limits=(0, 100), tau=tau)
            theirs = self.stock.PID(0, 0, 0, 0.1, output_limits=(0, 100), tau=tau)
            for i, (t, dt) in enumerate(zip(temps, dts)):
                kp, ki, kd = (1.0, 0.001, 0.05) if i < 6 else (1.5, 0.01, 0.2)
                self.assertEqual(ours.update(95.0, t, dt, kp, ki, kd), theirs.update(95.0, t, dt, kp, ki, kd))
            ours.reset(); theirs.reset()
            self.assertEqual(ours.update(95.0, 50.0, 0.1, 1, 0, 0), theirs.update(95.0, 50.0, 0.1, 1, 0, 0))

    def test_lpf_matches_stock(self):
        ours = LowPassFilter(0.5, 0.1)
        theirs = self.stock.LowPassFilter(0.5, 0.1)
        for x, dt in [(25, 0.1), (30, 0.2), (40, 0.05), (39, 0.1)]:
            self.assertEqual(ours.update_dynamic(x, dt), theirs.update_dynamic(x, dt))
            self.assertEqual(ours.update(x), theirs.update(x))


class AntiWindup(unittest.TestCase):
    def test_integral_term_never_exceeds_full_duty(self):
        pid = PID(0, 0, 0, 0.1, output_limits=(0, 100))
        for _ in range(100_000):                    # about 3 hours stuck 70 °C below the setpoint
            pid.update(95.0, 25.0, 0.1, 0.0, 0.001, 0.0)
        self.assertAlmostEqual(pid.ki * pid.integral, 100.0)
        stock = load_stock_controller().PID(0, 0, 0, 0.1, output_limits=(0, 100))
        for _ in range(100_000):
            stock.update(95.0, 25.0, 0.1, 0.0, 0.001, 0.0)
        self.assertAlmostEqual(stock.ki * stock.integral, 700.0)   # stock: 7x full duty still to unwind

    def test_negative_side_bounded_too(self):
        pid = PID(0, 0, 0, 0.1, output_limits=(0, 100))
        for _ in range(10_000):
            pid.update(65.0, 150.0, 0.1, 0.0, 0.01, 0.0)
        self.assertAlmostEqual(pid.ki * pid.integral, -100.0)

    def test_raised_ki_applies_bound_at_once(self):
        pid = PID(0, 0, 0, 0.1, output_limits=(0, 100))
        for _ in range(1000):
            pid.update(95.0, 25.0, 0.1, 0.0, 0.0, 0.0)   # ki = 0: integral free (it has no effect)
        pid.update(95.0, 25.0, 0.1, 0.0, 1.0, 0.0)
        self.assertLessEqual(pid.ki * pid.integral, 100.0)

    def test_no_output_limit_no_bound(self):
        pid = PID(0, 0, 0, 0.1)
        for _ in range(1000):
            pid.update(95.0, 25.0, 0.1, 0.0, 1.0, 0.0)
        self.assertAlmostEqual(pid.integral, 7000.0)


class TemperatureLoopTests(unittest.TestCase):
    def test_none_returns_zero_and_keeps_integrator(self):
        loop = TemperatureLoop()
        loop.step(0.0, 80.0, 95.0, 1.0, 0.001, 0.05)
        integral, filtered = loop.pid.integral, loop.filtered
        self.assertEqual(loop.step(0.1, None, 95.0, 1.0, 0.001, 0.05), 0.0)
        self.assertEqual(loop.step(0.2, float("nan"), 95.0, 1.0, 0.001, 0.05), 0.0)
        self.assertEqual(loop.pid.integral, integral)
        self.assertEqual(loop.filtered, filtered)

    def test_none_before_any_reading(self):
        loop = TemperatureLoop()
        self.assertEqual(loop.step(0.0, None, 95.0, 1, 0, 0), 0.0)
        self.assertIsNone(loop.filtered)

    def test_matches_stock_after_seeding(self):
        """Same filter and PID sums as the stock loop, given the same starting point."""
        stock = load_stock_controller()
        lpf = stock.LowPassFilter(tau=0.5, dt=0.1)
        pid = stock.PID(0, 0, 0, 0.1, output_limits=(0, 100), tau=0.0)
        loop = TemperatureLoop()
        first = 30.0
        lpf.y = first
        pid.prev_measurement = first
        now, prev = 0.0, None
        for t in [first, 31.0, 33.5, 36.0, 40.0, 45.0]:
            dt = 0.1 if prev is None else now - prev
            want = pid.update(95.0, lpf.update_dynamic(t, dt), dt, 1.0, 0.001, 0.05)
            self.assertEqual(loop.step(now, t, 95.0, 1.0, 0.001, 0.05), want)
            self.assertEqual(loop.filtered, lpf.y)
            prev, now = now, now + 0.1

    def test_output_limits_and_reset(self):
        loop = TemperatureLoop()
        self.assertEqual(loop.step(0.0, 25.0, 150.0, 2.0, 0, 0), 100.0)
        loop.reset()
        self.assertEqual(loop.step(1.0, 149.0, 65.0, 2.0, 0, 0), 0.0)
        loop.reset()
        self.assertIsNone(loop.filtered)
        self.assertEqual(loop.pid.integral, 0.0)
        loop.step(5.0, 90.0, 95.0, 1.0, 0, 0)
        self.assertEqual(loop.filtered, 90.0)       # seeded from the first reading, not from 0

    def test_same_instant_repeats_last_output(self):
        loop = TemperatureLoop()
        out = loop.step(1.0, 80.0, 95.0, 1.0, 0.001, 0.0)
        self.assertEqual(loop.step(1.0, 10.0, 95.0, 1.0, 0.001, 0.0), out)


class SpoolRateTests(unittest.TestCase):
    def test_first_call_none_then_rpm(self):
        s = SpoolRate()
        self.assertIsNone(s.update(0.0, 1000))
        # A quarter turn in 0.5 s is 30 rpm.
        self.assertAlmostEqual(s.update(0.5, 1000 + PULSES_PER_REVOLUTION // 4), 30.0)

    def test_wrap(self):
        s = SpoolRate()
        s.update(0.0, 2**32 - 100)
        self.assertAlmostEqual(s.update(1.0, 0 + PULSES_PER_REVOLUTION // 4 - 100), 15.0)

    def test_clamp(self):
        s = SpoolRate()
        s.update(0.0, 5000)
        self.assertEqual(s.update(0.1, 0), 0.0)                              # backwards clamps to 0
        self.assertEqual(s.update(0.2, 10 * PULSES_PER_REVOLUTION), 60.0)    # too fast clamps to 60
        self.assertEqual(s.update(0.2, 0), 60.0)                             # no time passed: last value


class LoopTimerTests(unittest.TestCase):
    def test_mean_period(self):
        t = LoopTimer()
        self.assertIsNone(t.mean_period())
        t.tick(0.0)
        self.assertIsNone(t.mean_period())
        for i in range(1, 11):
            t.tick(i * 0.1)
        self.assertAlmostEqual(t.mean_period(), 0.1)
        t.tick(1.5)                                     # one slow tick
        self.assertAlmostEqual(t.mean_period(), 1.5 / 11)
        self.assertAlmostEqual(t.mean_period(window_s=0.2), 0.5)

    def test_old_ticks_dropped(self):
        t = LoopTimer()
        t.tick(0.0)
        t.tick(10.0)
        for i in range(1, 6):
            t.tick(100.0 + i)
        # The 10 s period (ending at t=10) is older than a minute and gone; 91 s and four 1 s periods remain.
        self.assertAlmostEqual(t.mean_period(), (91 + 4) / 5)
        self.assertAlmostEqual(t.mean_period(window_s=3.5), 1.0)


if __name__ == "__main__":
    unittest.main()

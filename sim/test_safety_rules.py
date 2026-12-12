"""python3 -m unittest discover sim"""
import unittest

from fault_sim import FAULTS, Fault, score, simulate
from safety_rules import SafetyCheck, guarded, stop_guard

SHORT = 500.0  # s; faults start at 200 s


def row(i, temp=95.0, duty=13.0, heater_set=95.0, spool_set=0.0, spool=0.0):
    """One hand-written log row (2 a second), with a little sensor noise."""
    return dict(t_s=i * 0.5, temp_c=temp + 0.1 * (i % 2), heater_duty=duty, heater_set_c=heater_set,
                diameter_mm=None, spool_set_rpm=spool_set, spool_rpm=spool)


def run(name, seed, severity=None):
    pol = guarded()
    res = simulate(Fault(name, severity), pol, seed=seed, duration=SHORT)
    stop = next((a["t_s"] for a in res.actions if a["action"] == "stop"), None)
    return res, stop, pol.fired


class SafetyRules(unittest.TestCase):
    def test_no_stop_on_any_other_fault(self):
        for name in FAULTS:
            if name in ("thermistor_out", "thermistor_open", "heater_stuck_on", "spool_stall", "log_frozen"):
                continue
            if name == "thermistor_bias":  # a reading climbing with the heater off looks like a stuck heater:
                continue                   # the stop is the safe side; checked in the test below
            for seed in (0, 1):
                _, stop, fired = run(name, seed)
                self.assertIsNone(stop, f"{name} seed {seed}: {fired}")

    def test_open_thermistor_stops_within_seconds(self):
        res, stop, fired = run("thermistor_open", 0)
        self.assertLess(stop - 200, 10)
        self.assertLess(max(x["true_temp_c"] for x in res.truth), 100)

    def test_slipped_thermistor_stops_before_the_block_runs_away(self):
        res, stop, fired = run("thermistor_out", 0)
        self.assertEqual(fired[0], "heat")
        self.assertLess(max(x["true_temp_c"] for x in res.truth), 115)
        nothing = simulate(Fault("thermistor_out"), None, seed=0, duration=SHORT)
        self.assertGreater(max(x["true_temp_c"] for x in nothing.truth), 130)

    def test_rules_keep_watching_after_a_call(self):
        """A policy that calls a person at once must not switch the stop rules off."""
        g = stop_guard()
        res = simulate(Fault("thermistor_out"), lambda rows: "hold_call", seed=0, duration=SHORT, guard=g)
        self.assertEqual([a["action"] for a in res.actions], ["hold_call", "stop"])
        self.assertEqual(g.fired[0], "heat")
        self.assertLess(max(x["true_temp_c"] for x in res.truth), 115)

    def test_each_new_rule_catches_its_fault_within_seconds(self):
        for name, rule, within in (("heater_stuck_on", "stuck", 45), ("spool_stall", "stall", 10),
                                   ("log_frozen", "frozen", 15)):
            for seed in (0, 1):
                g = stop_guard()
                res = simulate(Fault(name), None, seed=seed, duration=SHORT, guard=g)
                stop = next(a["t_s"] for a in res.actions if a["action"] == "stop")
                self.assertEqual(g.fired[0], rule, name)
                self.assertLess(stop - 200, within, name)

    def test_a_reading_drifting_up_with_the_heater_off_may_only_stop_as_stuck(self):
        for seed in range(4):
            _, stop, fired = run("thermistor_bias", seed)
            self.assertTrue(stop is None or fired[0] == "stuck", fired)

    def test_turning_the_spool_on_is_not_a_stall(self):
        """It read 0 rpm because it was off. It stalls only if it stays still for 5 s while set to turn."""
        check = SafetyCheck()
        rows = [row(i) for i in range(60)]
        for i in range(60, 69):
            rows.append(row(i, spool_set=36.0))
            self.assertIsNone(check(rows), i)
        rows.append(row(69, spool_set=36.0))
        self.assertEqual(check(rows)[0], "stall")

    def test_lowering_the_setpoint_while_heating_is_not_a_stuck_heater(self):
        check = SafetyCheck()
        rows = [row(i, temp=87 + i * 0.34, duty=100.0, heater_set=115.0) for i in range(40)]
        for i in range(40, 80):    # setpoint lowered: heater off, the block coasts a little higher
            rows.append(row(i, temp=100.6 + min(i - 40, 6) * 0.1, duty=0.0, heater_set=80.0))
            self.assertIsNone(check(rows), i)

    def test_a_stop_counts_as_calling_a_person(self):
        res, _, _ = run("thermistor_open", 0)
        self.assertEqual(score(res)["called_person"], 1)


if __name__ == "__main__":
    unittest.main()

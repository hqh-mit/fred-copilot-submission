"""python3 -m unittest discover sim"""
import math
import statistics
import unittest

from fault_sim import ACTIONS, FAULTS, LOG_COLUMNS, Fault, overlay, rules, score, simulate


def late_ratio(name, column="true_diameter_mm"):
    sick, well = simulate(Fault(name), vary=False), simulate(vary=False)
    pick = lambda r: [x[column] for x in r.truth[-300:]]
    return statistics.fmean(a / b for a, b in zip(pick(sick), pick(well)))


class FaultSim(unittest.TestCase):
    def test_diameter_follows_volume_balance(self):
        self.assertAlmostEqual(late_ratio("feed_slip"), math.sqrt(0.75), delta=0.01)
        self.assertAlmostEqual(late_ratio("spool_slip"), math.sqrt(1 / 0.75), delta=0.01)

    def test_healthy_machine_holds_the_stock_formula_diameter(self):
        d = statistics.fmean(x["true_diameter_mm"] for x in simulate(vary=False).truth)
        self.assertAlmostEqual(d, 0.350, delta=0.01)

    def test_sensor_faults_do_not_touch_the_fiber(self):
        for name in ("camera_scale", "camera_dropout"):
            self.assertAlmostEqual(late_ratio(name), 1.0, places=6)

    def test_thermistor_reading_high_makes_the_block_cold(self):
        temp = simulate(Fault("thermistor_bias"), vary=False).truth[-1]["true_temp_c"]
        self.assertAlmostEqual(temp, 80, delta=2)

    def test_every_fault_is_identical_to_healthy_before_onset(self):
        well = simulate(seed=3, duration=250).log
        for name in FAULTS:
            sick = simulate(Fault(name), seed=3, duration=250).log
            self.assertEqual(sick[:400], well[:400], name)
            if name != "none":
                self.assertNotEqual(sick[400:], well[400:], name)

    def test_log_holds_no_answers(self):
        self.assertEqual(list(simulate(duration=5).log[0]), LOG_COLUMNS)

    def test_gate_rejects_unknown_fast_and_out_of_range_actions(self):
        res = simulate(policy=lambda rows: "heater_to_300", duration=5)
        self.assertTrue(all(a["result"].startswith("rejected") for a in res.actions))
        res = simulate(policy=lambda rows: "spool_up", duration=400)
        self.assertEqual(res.actions[1]["result"], "rejected: too soon")
        self.assertIn("rejected: limit", {a["result"] for a in res.actions})
        self.assertLessEqual(max(r["spool_set_rpm"] for r in res.log), ACTIONS["spool_up"].high)

    def test_acting_fixes_a_slip_and_worsens_a_lying_camera(self):
        bad = lambda f, pol: score(simulate(Fault(f), pol, seed=1))["bad_mm_true"]
        self.assertLess(bad("spool_slip", rules), bad("spool_slip", None) / 4)
        self.assertGreater(bad("camera_scale", rules), bad("camera_scale", None) + 1000)

    def test_start_settings_set_the_operating_point(self):
        res = simulate(seed=3, duration=120, start=dict(feed_rpm=0.15, spool_rpm=25.0, fan_pct=50.0))
        last = res.log[-1]
        self.assertEqual((last["feed_rpm"], last["spool_set_rpm"], last["fan_pct"]), (0.15, 25.0, 50.0))
        # Thicker by the stock formula: 0.35 * sqrt((0.15 / 0.12) / (25 / 31)).
        self.assertAlmostEqual(statistics.median(r["true_diameter_mm"] for r in res.truth[-40:]),
                               0.35 * math.sqrt(1.25 * 31 / 25), delta=0.02)

    def test_overlay_changes_only_after_onset(self):
        real = [dict(t_s=str(1000 + i / 2), diameter_mm="0.36", temp_c="95") for i in range(800)]
        out = overlay(real, Fault("feed_slip", onset=200))
        self.assertTrue(all(float(r["diameter_mm"]) == 0.36 for r in out[:400]))
        self.assertAlmostEqual(statistics.median(r["diameter_mm"] for r in out[-100:]), 0.36 * math.sqrt(0.75), delta=0.01)


if __name__ == "__main__":
    unittest.main()

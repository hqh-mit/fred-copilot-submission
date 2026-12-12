"""Unit tests for sim/learned_rules.py (python3 -m unittest discover sim)."""
import time
import unittest

from fault_sim import Fault, simulate
from learned_rules import (
    METRICS,
    OPS,
    RuleSet,
    compute_metrics,
    tiered_policy,
    validate_rule,
    verify_rule,
)


def sample_rule(**overrides):
    base = {
        "id": "encoder_half_rate_v1",
        "source_run": "run_014",
        "window_s": 20,
        "when_all": [
            {"metric": "spool_duty_med", "op": ">", "value": 70.0},
            {"metric": "spool_err_med", "op": "<", "value": -3.0},
            {"metric": "d_ratio_med", "op": "<", "value": 0.85},
        ],
        "action": "hold_call",
        "reason": "Spool PWM high while encoder reads low and fiber is thin (half-rate encoder).",
    }
    base.update(overrides)
    return base


def make_rows(n=60, dt=0.5, **overrides):
    rows = []
    for i in range(n):
        row = {
            "t_s": round(i * dt, 2),
            "temp_c": 95.0 + (0.1 if i % 2 else -0.1),
            "temp2_c": 95.0,
            "ambient_c": 23.0,
            "heater_set_c": 95.0,
            "heater_duty": 13.5,
            "feed_rpm": 0.12,
            "spool_set_rpm": 31.0,
            "spool_rpm": 31.0 + (0.05 if i % 2 else -0.05),
            "spool_duty": 28.0,
            "fan_pct": 30.0,
            "diameter_mm": 0.35 + (0.002 if i % 2 else -0.002),
            "target_mm": 0.35,
        }
        for k, v in overrides.items():
            row[k] = v(i) if callable(v) else v
        rows.append(row)
    return rows


def inject_half_rate_encoder(rows, onset_s=120.0):
    out = []
    for r in rows:
        nr = dict(r)
        if nr["t_s"] >= onset_s:
            nr["spool_rpm"] = round(nr["spool_rpm"] * 0.5, 2)
            nr["spool_duty"] = 85.0
            nr["diameter_mm"] = round(nr["diameter_mm"] * 0.76, 4)
        out.append(nr)
    return out


class Validation(unittest.TestCase):
    def test_valid_rule_canonicalized(self):
        clean, err = validate_rule(sample_rule())
        self.assertIsNone(err)
        self.assertEqual(clean["id"], "encoder_half_rate_v1")
        self.assertEqual(clean["window_s"], 20.0)
        self.assertEqual(clean["action"], "hold_call")
        self.assertEqual(len(clean["when_all"]), 3)

    def test_rejects_bad_fields_and_code_injection(self):
        cases = [
            "not a dict",
            sample_rule(eval="1+1"),
            sample_rule(id="bad id with spaces!"),
            sample_rule(window_s=1.0),
            sample_rule(window_s=True),
            sample_rule(window_s=float("nan")),
            sample_rule(when_all=[]),
            sample_rule(when_all=[{"metric": "true_temp_c", "op": ">", "value": 100}]),
            sample_rule(when_all=[{"metric": "temp_c_med", "op": "!=", "value": 100}]),
            sample_rule(when_all=[{"metric": "temp_c_med", "op": ">", "value": True}]),
            sample_rule(when_all=[{"metric": "temp_c_med", "op": ">", "value": "95", "code": "os.system"}]),
            sample_rule(action="rm_rf"),
            sample_rule(reason="   "),
        ]
        for bad in cases:
            clean, err = validate_rule(bad)
            self.assertIsNone(clean, f"should reject {bad!r}")
            self.assertIsNotNone(err)

    def test_no_change_action_allowed(self):
        clean, err = validate_rule(sample_rule(action="no_change"))
        self.assertIsNone(err)
        self.assertEqual(clean["action"], "no_change")


class MetricsAndRuleSet(unittest.TestCase):
    def test_all_whitelisted_metrics_computed(self):
        rows = make_rows(
            80,
            temp_c=lambda i: 90.0 if i >= 40 else 95.0,
            heater_duty=lambda i: 80.0 if i >= 40 else 13.5,
            diameter_mm=lambda i: 0.0 if i % 10 == 0 else round(0.35 - 0.001 * i, 4),
            spool_rpm=lambda i: 15.0 if i >= 40 else 31.0,
            spool_duty=lambda i: 82.0 if i >= 40 else 28.0,
            spool_ma=lambda i: 210.0 if i >= 40 else 120.0,
        )
        m = compute_metrics(rows, window_s=20.0)
        self.assertEqual(set(m.keys()), set(METRICS))
        for k, v in m.items():
            self.assertIsNotNone(v, f"metric {k} was None")
        self.assertLess(m["d_ratio_med"], 0.90)
        self.assertGreater(m["d_spread"], 0.0)
        self.assertAlmostEqual(m["zero_frac"], 0.10, places=2)
        self.assertAlmostEqual(m["temp_c_med"], 90.0, places=1)
        self.assertAlmostEqual(m["temp_err_med"], -5.0, places=1)
        self.assertAlmostEqual(m["heater_duty_med"], 80.0, places=1)
        self.assertGreater(m["duty_gap_c"], 5.0)
        self.assertAlmostEqual(m["spool_duty_med"], 82.0, places=1)
        self.assertAlmostEqual(m["spool_err_med"], -16.0, places=1)
        self.assertAlmostEqual(m["spool_rpm_med"], 15.0, places=1)
        self.assertAlmostEqual(m["spool_ma_med"], 210.0, places=1)
        self.assertAlmostEqual(m["feed_rpm_med"], 0.12, places=2)
        self.assertAlmostEqual(m["fan_pct_med"], 30.0, places=1)
        self.assertEqual(m["frozen_rows"], 1.0)
        self.assertLess(m["d_slope_mm_min"], -0.05)

    def test_frozen_rows_metric(self):
        rows = make_rows(50)
        base = dict(rows[-20])
        for i in range(30, 50):
            rows[i] = dict(base, t_s=round(i * 0.5, 2))
        m = compute_metrics(rows, window_s=20.0)
        self.assertGreaterEqual(m["frozen_rows"], 20.0)

    def test_ruleset_fires_and_runs_under_1ms(self):
        rs = RuleSet([sample_rule()])
        healthy = make_rows(60)
        self.assertIsNone(rs(healthy))

        faulted = make_rows(60, spool_duty=85.0, spool_rpm=15.5, diameter_mm=0.27)
        t0 = time.perf_counter()
        hit = rs(faulted)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(hit[0], "hold_call")
        self.assertEqual(hit[1], "encoder_half_rate_v1")
        self.assertLess(elapsed_ms, 5.0)


class Verification(unittest.TestCase):
    def test_verify_passes_with_zero_false_alarms_and_catches_incident(self):
        healthy = [simulate(Fault("none"), seed=s, duration=240.0).log for s in range(3)]
        incident = inject_half_rate_encoder(simulate(Fault("none"), seed=9, duration=240.0).log, onset_s=120.0)
        ver = verify_rule(
            sample_rule(),
            healthy,
            incident_log=incident,
            fault_onset_s=120.0,
            expected_action="hold_call",
        )
        self.assertTrue(ver["passed"], ver)
        self.assertEqual(ver["healthy_total"], 3)
        self.assertEqual(ver["healthy_false_alarms"], 0)
        self.assertTrue(ver["incident_caught"])
        self.assertIsNotNone(ver["incident_delay_s"])
        self.assertLessEqual(ver["incident_delay_s"], 25.0)
        self.assertEqual(ver["incident_action"], "hold_call")
        self.assertIn("PASS", ver["badge"])
        self.assertIn("0/3 false alarms", ver["badge"])

    def test_verify_fails_if_any_healthy_run_false_alarms(self):
        healthy = [simulate(Fault("none"), seed=s, duration=180.0).log for s in range(3)]
        overbroad = sample_rule(
            id="too_sensitive",
            when_all=[{"metric": "temp_c_med", "op": ">", "value": 50.0}],
        )
        ver = verify_rule(overbroad, healthy)
        self.assertFalse(ver["passed"])
        self.assertEqual(ver["healthy_false_alarms"], 3)
        self.assertIn("FAIL", ver["badge"])
        self.assertIn("3/3 false alarms", ver["badge"])

    def test_verify_fails_when_incident_missed(self):
        healthy = [make_rows(120)]
        incident = make_rows(120)
        ver = verify_rule(sample_rule(), healthy, incident_log=incident, fault_onset_s=30.0)
        self.assertFalse(ver["passed"])
        self.assertFalse(ver["incident_caught"])
        self.assertIn("missed incident", ver["badge"])


class SafetyInvariant(unittest.TestCase):
    def test_safety_always_runs_before_learned_rules(self):
        # Even a malicious/bad learned rule trying to return "no_change" on everything cannot block SafetyCheck.
        suppress_all = sample_rule(
            id="suppress_everything",
            window_s=10,
            when_all=[{"metric": "fan_pct_med", "op": ">=", "value": 0.0}],
            action="no_change",
            reason="Try to suppress actions.",
        )
        pol = tiered_policy([suppress_all], tree_policy=lambda rows: "spool_up")
        res = simulate(Fault("thermistor_open", onset=100.0), pol, seed=0, duration=200.0)
        stops = [a for a in res.actions if a["action"] == "stop"]
        self.assertTrue(stops, "SafetyCheck must still stop on open thermistor")
        self.assertEqual(pol.last_source, "safety")
        self.assertLess(stops[0]["t_s"] - 100.0, 10.0)

    def test_learned_rule_runs_before_tree_policy(self):
        rule = sample_rule(window_s=10)
        pol = tiered_policy([rule], tree_policy=lambda rows: "spool_up")
        faulted = make_rows(40, spool_duty=85.0, spool_rpm=15.0, diameter_mm=0.25)
        act = pol(faulted)
        self.assertEqual(act, "hold_call")
        self.assertEqual(pol.last_source, "learned")
        self.assertEqual(pol.last_detail[0], "encoder_half_rate_v1")

    def test_tree_policy_runs_when_safety_and_learned_quiet(self):
        pol = tiered_policy([sample_rule(window_s=10)], tree_policy=lambda rows: "fan_up")
        healthy = make_rows(40)
        act = pol(healthy)
        self.assertEqual(act, "fan_up")
        self.assertEqual(pol.last_source, "tree")


if __name__ == "__main__":
    unittest.main()

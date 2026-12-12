"""The short form of the fleet data the 27B reads (fleet/hub/fleet_brief.py)."""
import copy
import json
import unittest

from fleet.hub import fleet_brief as FB

FRED = {"role": "FrED machine", "status": "online", "seconds_since_report": 1.2, "app_running": False,
        "extruder_temp_c": 24.0, "cpu_temp_c": 65.2, "load1": 1.5, "mem_used_pct": 94.0,
        "power_flags": ["capped_since_boot", "throttled_since_boot"], "camera": True,
        "last_stop": {"ts": 1796753367.7, "user": "host-pi screen", "ok": True, "killed": []},
        "last_60_min": {"samples": 332, "extruder_temp_c": {"min": 23.1, "max": 82.9, "mean": 49.8},
                        "app_running_share": 0.0},
        "core": {"state": "idle", "mode": "normal", "temp_c": 23.7, "heater_pct": 0.0, "fan_pct": 0.0,
                 "spool_pct": 0.0, "spool_rpm": 0.0, "extruder_rpm": 0.0, "diameter_mm": None, "tier2_enabled": False,
                 "desired": {"temp_c": 85.0, "fan_pct": 30.0, "spool_pct": 30.0, "extruder_rpm": 0.5,
                             "target_diam_mm": 0.37, "kp": 1.0, "ki": 0.001, "kd": 0.05, "mode": "normal"}}}


def fred(**changes):
    m = copy.deepcopy(FRED)
    for key, value in changes.items():
        (m["core"] if key in m["core"] else m)[key] = value
    return m


class MachineLines(unittest.TestCase):
    def test_a_healthy_idle_fred_is_one_short_line(self):
        line = FB.machine_line(fred())
        self.assertTrue(line.startswith("healthy; idle; extruder 23.7 C (last hour 23.1 to 82.9)"), line)
        self.assertIn("set 85 C, fan 30%", line)
        self.assertNotIn("heater_pct", line)       # nothing is on
        self.assertNotIn("throttled", line)        # heat history is normal on these Pis
        self.assertLess(len(line), len(json.dumps(FRED)) / 3)

    def test_what_is_wrong_is_said_first(self):
        line = FB.machine_line(fred(status="offline", seconds_since_report=90, power_flags=["undervolt_since_boot"],
                                    camera=False, cpu_temp_c=83.0, state="tripped"))
        for word in ("PROBLEM: offline, last report 90 s ago", "undervolt_since_boot", "Pi at 83 C",
                     "camera missing", "safety trip"):
            self.assertIn(word, line)

    def test_anything_switched_on_shows_its_readings(self):
        line = FB.machine_line(fred(state="running", heater_pct=40.0, spool_pct=25.0))
        self.assertIn("heater_pct 40", line)
        self.assertIn("spool_pct 25", line)
        self.assertIn("spool_rpm 0", line)

    def test_a_fred_without_core_data_and_the_hub(self):
        m = fred()
        del m["core"]
        self.assertIn("no fred-core data", FB.machine_line(m))
        self.assertEqual(FB.machine_line({"role": "hub", "status": "online"}), "healthy (hub)")


class RunsAndEvents(unittest.TestCase):
    def test_a_run_keeps_the_warning_and_drops_the_button_presses(self):
        line = FB.run_line({
            "run_id": "hung-pi_20261208_180617_001", "pi": "hung-pi", "duration_s": 140.5, "total_mm": 0.0,
            "steady": {"temp_c": 83.9, "spool_rpm": 0.0, "spool_duty": 0.0, "diameter_mm": None},
            "tail": {"temp_c": 119.2, "spool_rpm": 0.0, "spool_duty": 25.0, "diameter_mm": None},
            "events": ["8s:switched:Extruder on by host-pi screen.", "128s:spool_warning:encoder reads 0 rpm"],
            "actions": ["130s:slow_spool(tier2)"], "data_origin": "simulated"})
        self.assertIn("run_id hung-pi_20261208_180617_001,", line)     # a rule quotes it back
        self.assertIn("temp_c 83.9->119.2", line)
        self.assertIn("spool_rpm 0;", line)
        self.assertIn("spool_duty 0->25", line)
        self.assertIn("no diameter reading", line)
        self.assertIn("spool_warning", line)
        self.assertIn("slow_spool", line)
        self.assertIn("data_origin: simulated", line)
        self.assertNotIn("switched", line)

    def test_events_group_by_pi_and_never_lose_a_failure(self):
        def ev(ago, pi, action, ok, detail=""):
            return {"minutes_ago": ago, "pi": pi, "action": action, "by": "screen", "ok": ok, "detail": detail}
        events = [ev(0, "host-pi", "tier3_run", None, "started")]
        for pi in ("hung-pi", "isaac-pi"):
            events += [ev(15.3, pi, "stop", 1), ev(15.3, pi, "stop", None, "sent")]
        events += [ev(20 + i, "hung-pi", f"act{i}", 1) for i in range(8)] + [ev(40, "yoon-pi", "start", 0, "no reply")]
        lines = FB.event_lines(events)
        self.assertEqual(lines[0], "15 min ago: stop on hung-pi, isaac-pi by screen, ok")
        self.assertEqual(len(lines), FB.MAX_EVENTS + 1)
        self.assertIn("start on yoon-pi by screen, FAILED (no reply)", lines[-1])
        self.assertFalse(any("tier3_run" in x or "(sent)" in x for x in lines))

    def test_the_keys_the_instructions_name_stay(self):
        out = FB.brief({"machines": {"hung-pi": fred()}, "recent_runs": [], "recent_events": [],
                        "operator_note": "why?", "active_learned_rules": [{"id": "r1"}]})
        self.assertEqual(sorted(out), ["active_learned_rules", "machines", "operator_note", "recent_events",
                                       "recent_runs"])
        self.assertEqual(out["operator_note"], "why?")


if __name__ == "__main__":
    unittest.main()

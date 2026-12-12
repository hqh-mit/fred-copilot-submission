"""Tests for fleet.core.status_leds and kiosk core control."""
from __future__ import annotations

import unittest

from fleet.core import fred_core, status_leds
from fleet.core.hardware import FakeHardware


class StatusLedLogicTests(unittest.TestCase):
    def test_fault_overrides_party_and_running(self):
        self.assertEqual(
            status_leds.choose_led_mode("idle", trip="Over temperature", party=True, hint="party"),
            "fault_red_flash",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", spool_warning=True, temp_c=95, setpoint_c=95),
            "fault_red_flash",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", link_lost=True, temp_c=95, setpoint_c=95),
            "fault_red_flash",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", hint="diagnosed", temp_c=95, setpoint_c=95),
            "fault_red_flash",
        )

    def test_production_priority_order(self):
        self.assertEqual(status_leds.choose_led_mode("idle"), "idle_ready")
        self.assertEqual(status_leds.choose_led_mode("idle", party=True), "party")
        self.assertEqual(status_leds.choose_led_mode("armed", party=True), "armed_wait_button")
        self.assertEqual(
            status_leds.choose_led_mode("running", temp_c=60.0, setpoint_c=95.0),
            "heating",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", temp_c=95.0, setpoint_c=95.0, diam_mm=0.41, target_diam_mm=0.35),
            "running_drift",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", temp_c=95.0, setpoint_c=95.0, diam_mm=0.352, target_diam_mm=0.35),
            "running_in_spec",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", temp_c=95.0, setpoint_c=95.0, hint="tier3_thinking"),
            "tier3_thinking",
        )
        self.assertEqual(
            status_leds.choose_led_mode("running", temp_c=95.0, setpoint_c=95.0, hint="tier2_action"),
            "tier2_intervened",
        )

    def test_fmea_e6_idle_never_all_off(self):
        for t in (0.0, 0.5, 1.0, 1.5, 2.0):
            frame = status_leds.render_frame("idle_ready", t)
            self.assertEqual(len(frame), 8)
            self.assertGreater(sum(sum(px) for px in frame), 0)

    def test_all_modes_render_valid_rgb(self):
        for mode in status_leds.LED_MODES:
            for t in (0.0, 0.17, 0.45, 0.9, 1.6):
                frame = status_leds.render_frame(mode, t, progress=0.6)
                self.assertEqual(len(frame), 8)
                for r, g, b in frame:
                    self.assertTrue(0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255)

    def test_fault_frame_is_bright_red(self):
        frame = status_leds.render_frame("fault_red_flash", 0.0)
        self.assertTrue(all(r >= 240 and g < 40 and b < 40 for r, g, b in frame))

    def test_controller_isolates_backend_errors(self):
        class BrokenBackend:
            def show(self, pixels):
                raise RuntimeError("SPI/PWM busy")
            def off(self):
                pass
            def close(self):
                raise RuntimeError("close fail")

        ctl = status_leds.StatusLedController(BrokenBackend())
        ctl.update("fault_red_flash")
        frame = ctl.step()  # must not raise
        self.assertEqual(len(frame), 8)
        ctl.stop()  # must not raise

    def test_core_accepts_kiosk_requests_and_updates_leds(self):
        t = [1000.0]
        hw = FakeHardware()
        be = status_leds.NullLedBackend()
        ctl = status_leds.StatusLedController(be, clock=lambda: t[0])
        sent = []
        core = fred_core.Core("hung-pi", hw, lambda k, p: sent.append((k, p)), clock=lambda: t[0], leds=ctl)
        core.on_setpoints({"seq": 1, "ts": t[0], "user": "host-pi screen", "mode": "normal", "led_hint": "tier3_thinking"})
        core.tick()
        self.assertEqual(core.led_mode, "tier3_thinking")
        self.assertEqual(core.telemetry()["led_mode"], "tier3_thinking")
        # Kiosk role may take the first Start press (the second one starts)
        core.on_request({"id": "k1", "ts": t[0], "user": "host-pi screen", "role": "kiosk", "action": "start"})
        replies = [p for k, p in sent if k == "reply"]
        self.assertTrue(replies and replies[-1]["ok"])
        self.assertEqual(core.state, "armed")
        # Viewer role is still strictly refused
        core.on_request({"id": "v1", "ts": t[0], "user": "guest", "role": "viewer", "action": "cancel"})
        replies = [p for k, p in sent if k == "reply"]
        self.assertFalse(replies[-1]["ok"])


if __name__ == "__main__":
    unittest.main()


class KioskCoreBridgeAndLedHintTests(unittest.TestCase):
    def test_kiosk_can_control_fred_and_bridge_emits_led_modes(self):
        import tempfile
        from pathlib import Path
        from fleet.hub import core_bridge, hub as hub_mod

        KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}
        VIEWER = {"user": "guest", "login": None, "role": "viewer"}
        now = [1000.0]
        sent = []
        with tempfile.TemporaryDirectory() as td:
            h = hub_mod.Hub(Path(td) / "hub.db", lambda topic, payload: sent.append((topic, payload)), clock=lambda: now[0])
            cb = core_bridge.CoreBridge(h)
            # Bring hung-pi into contact with fred-core telemetry
            import json
            cb.on_mqtt("hung-pi", "telemetry", json.dumps({
                "ts": now[0], "pi": "hung-pi", "state": "idle", "mode": "normal", "seq": 0,
                "temp_c": 24.0, "temp_filtered_c": 24.0, "heater_pct": 0.0, "fan_pct": 0.0,
                "spool_pct": 0.0, "spool_rpm": 0.0, "extruder_rpm": 0.0,
                "setpoints": {"temp_c": 95.0, "target_diam_mm": 0.35, "spool_pct": 30.0, "extruder_rpm": 0.12, "fan_pct": 30.0, "kp": 1.0, "ki": 0.1, "kd": 0.0},
                "trip": None, "link_age_s": 0.2, "loop_period_s": 0.2, "diameter_mm": None,
                "diameter_src": None, "arm_remaining_s": None, "spool_warning": False,
            }))
            # Kiosk can change setpoints & toggle Tier 2
            res_sp = cb.set_setpoints(KIOSK, "hung-pi", {"temp_c": 100.0})
            self.assertTrue(res_sp["ok"])
            self.assertEqual(res_sp["desired"]["temp_c"], 100.0)
            res_t2 = cb.set_tier2_enabled(KIOSK, "hung-pi", True)
            self.assertTrue(res_t2["ok"])
            # Viewer is still strictly refused
            self.assertFalse(cb.set_setpoints(VIEWER, "hung-pi", {"temp_c": 90.0})["ok"])
            self.assertFalse(cb.set_tier2_enabled(VIEWER, "hung-pi", False)["ok"])
            # Kiosk still cannot remove learned rules
            self.assertFalse(cb.remove_learned_rule(KIOSK, "r1")["ok"])
            # LED mode in view(): idle -> party; a running model question leaves the strips alone -> fault -> cleared
            self.assertEqual(cb.view()["pis"]["hung-pi"]["led_mode"], "idle_ready")
            h.set_party(True)
            self.assertEqual(cb.view()["pis"]["hung-pi"]["led_mode"], "party")
            from types import SimpleNamespace
            h.tier3 = SimpleNamespace(runs=[{"status": "running", "started": now[0] - 2.0}])
            self.assertEqual(cb.view()["pis"]["hung-pi"]["led_mode"], "party")
            h.tier3 = SimpleNamespace(runs=[{
                "status": "done", "finished": now[0] - 5.0,
                "summary": {"scope": "one"}, "items": [{"pi": "hung-pi", "kind": "setting"}],
            }])
            self.assertEqual(cb.view()["pis"]["hung-pi"]["led_mode"], "fault_red_flash")
            self.assertEqual(cb.view()["pis"]["isaac-pi"]["led_mode"], "party")
            cb.beat()
            sp_msgs = [json.loads(p) for k, p in sent if k.endswith("/core/setpoints")]
            self.assertTrue(sp_msgs and sp_msgs[-1].get("led_hint") == "diagnosed")
            # Clearing party + aging out Tier 3 diagnosis clears led_hint on next heartbeat
            h.set_party(False)
            h.tier3 = SimpleNamespace(runs=[])
            sent.clear()
            cb.beat()
            sp_msgs2 = [json.loads(p) for k, p in sent if k.endswith("/core/setpoints")]
            self.assertTrue(sp_msgs2 and "led_hint" not in sp_msgs2[-1])
            # Core clears led_hint when heartbeat omits it
            from fleet.core.fred_core import Core
            from fleet.core.hardware import FakeHardware
            core = Core("hung-pi", FakeHardware(), lambda t, p: None, clock=lambda: now[0], wall=lambda: now[0])
            core.on_setpoints(sp_msgs[-1])
            self.assertEqual(core.led_hint, "diagnosed")
            core.on_setpoints(sp_msgs2[-1])
            self.assertIsNone(core.led_hint)
            h.db.close()

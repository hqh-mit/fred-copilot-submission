"""Lead's joining test: the real Core, guard and control code driving FakeHardware (no stubs).
Checks the safety paths end to end: button-confirmed start, heating, over-temperature trip, thermistor fault,
no-rise trip (loose thermistor), lost hub link in shared mode, mode change refused while running, spool encoder
warning, and Stop through the fleet agent's command topic."""
import unittest

from fleet import common as C
from fleet.core import api
from fleet.core.fred_core import Core
from fleet.core.guard import NO_RISE_TRIP
from fleet.core.hardware import FakeHardware


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class ReversedEncoderHardware(FakeHardware):
    """The spool motor wired the other way round: the encoder counts down while the spool is driven."""

    def read_encoder(self) -> int:
        return (-super().read_encoder()) & 0xFFFFFFFF


def rig(mode="normal", speedup=50.0, hw_class=FakeHardware):
    clock = Clock()
    hw = hw_class(ambient_c=22.0, speedup=speedup)
    sent = []
    core = Core("isaac-pi", hw, lambda kind, payload, **kw: sent.append((kind, payload)), clock=clock)
    core.on_setpoints({"seq": 1, "ts": clock.t, "user": "hung", "mode": mode, "temp_c": 100.0})
    return clock, hw, core, sent


def run(clock, hw, core, seconds, heartbeat=True, seq=[2]):
    steps = int(seconds / api.CONTROL_PERIOD_S)
    for i in range(steps):
        clock.t += api.CONTROL_PERIOD_S
        hw.advance(api.CONTROL_PERIOD_S)
        if heartbeat and i % 5 == 0:
            seq[0] += 1
            core.on_setpoints({"seq": seq[0], "ts": clock.t, "user": "hung"})
        core.tick(clock.t)


def press(clock, core, action):
    """One press of Start on the host-pi touchscreen."""
    core.on_request({"id": f"{action}{clock.t}", "ts": clock.t, "user": "host-pi screen", "role": api.START_ROLE,
                     "action": action})


def start(clock, hw, core, *parts):
    """Two presses of Start (the heater only), then each named part's On."""
    run(clock, hw, core, 0.3)                     # the core refuses a start before its first guard reading
    press(clock, core, "start")
    run(clock, hw, core, api.CONFIRM_MIN_S + 0.2)
    assert core.state == "armed", core.state
    press(clock, core, "confirm")
    for part in parts:
        press(clock, core, f"{part}_on")
    run(clock, hw, core, 0.3)


def events(sent):
    return [p.get("kind") for k, p in sent if k == "event" and isinstance(p, dict)]


class Integration(unittest.TestCase):
    def test_nothing_heats_without_the_second_press(self):
        clock, hw, core, sent = rig()
        run(clock, hw, core, 5)
        self.assertEqual(core.state, "idle")
        self.assertEqual(hw.heater, 0)
        press(clock, core, "start")
        run(clock, hw, core, api.CONFIRM_WINDOW_S + 1)
        self.assertEqual(core.state, "idle")          # arm window expired, never pressed
        self.assertEqual(hw.heater, 0)

    def test_heats_towards_setpoint_after_press(self):
        clock, hw, core, sent = rig()
        start(clock, hw, core)
        self.assertEqual(core.state, "running")
        run(clock, hw, core, 120)
        t = core.telemetry()
        self.assertGreater(t["temp_c"], 80)
        self.assertLess(t["temp_c"], api.CUTOFF_C)
        self.assertEqual(set(t), set(api.TELEMETRY_FIELDS))

    def test_stuck_heater_trips_and_latches(self):
        clock, hw, core, sent = rig()
        start(clock, hw, core)
        hw.inject("stuck_heater")
        run(clock, hw, core, 600)
        self.assertEqual(core.state, "tripped")
        self.assertIn("trip", events(sent))
        self.assertEqual(hw.heater, 0)                # commanded off (the fake heater stays stuck on purpose)
        req = {"id": "c1", "ts": clock.t, "user": "hung", "role": "admin", "action": "clear_trip"}
        core.on_request(req)
        self.assertEqual(core.state, "tripped")       # still hot: clear refused

    def test_open_thermistor_trips(self):
        clock, hw, core, sent = rig()
        start(clock, hw, core)
        hw.inject("open")
        run(clock, hw, core, 1)
        self.assertEqual(core.state, "tripped")
        self.assertEqual((hw.heater, hw.fan, hw.spool, hw.extruder), (0, 0, 0, 0))

    def test_shared_mode_link_loss_stops_and_needs_new_press(self):
        clock, hw, core, sent = rig(mode="shared")
        start(clock, hw, core)
        self.assertEqual(core.state, "running")
        run(clock, hw, core, api.LINK_TIMEOUT_S + 1, heartbeat=False)
        self.assertEqual(core.state, "idle")
        self.assertEqual(hw.heater, 0)
        run(clock, hw, core, 2)                       # link back: still idle until a new start + press
        self.assertEqual(core.state, "idle")

    def test_normal_mode_holds_without_link(self):
        clock, hw, core, sent = rig(mode="normal")
        start(clock, hw, core)
        run(clock, hw, core, 10, heartbeat=False)
        self.assertEqual(core.state, "running")

    def test_stop_from_agent_command_topic(self):
        clock, hw, core, sent = rig()
        start(clock, hw, core)
        run(clock, hw, core, 5)
        core.on_agent_cmd({"id": "x1", "ts": clock.t - 999, "user": "kiosk", "role": "kiosk", "action": "stop"})
        run(clock, hw, core, 0.2)
        self.assertEqual(core.state, "idle")
        self.assertEqual((hw.heater, hw.fan, hw.spool, hw.extruder), (0, 0, 0, 0))

    def test_spi_failure_never_leaves_heater_on(self):
        clock, hw, core, sent = rig()
        start(clock, hw, core)
        run(clock, hw, core, 5)
        hw.inject("spi")
        run(clock, hw, core, 1)
        self.assertEqual(hw.heater, 0)
        self.assertNotEqual(core.state, "running")


    def test_loose_thermistor_trips_no_rise(self):
        clock, hw, core, sent = rig(speedup=1.0)
        start(clock, hw, core)
        hw.force_temp(22.0)                           # the thermistor fell off: reads room temperature
        run(clock, hw, core, api.NO_RISE_WINDOW_S - 5)
        self.assertEqual(core.state, "running")
        self.assertGreaterEqual(hw.heater, api.NO_RISE_DUTY_PCT)
        run(clock, hw, core, 10)
        self.assertEqual(core.state, "tripped")
        self.assertEqual(core.guard.trip, NO_RISE_TRIP)
        self.assertEqual((hw.heater, hw.fan, hw.spool, hw.extruder), (0, 0, 0, 0))
        self.assertEqual(core.telemetry()["trip"], NO_RISE_TRIP)

    def test_normal_warm_up_never_trips_no_rise(self):
        # Real-time heater (no speedup): the slowest warm-up the fake model gives, from 22 °C to 100 °C.
        clock, hw, core, sent = rig(speedup=1.0)
        start(clock, hw, core)
        run(clock, hw, core, 600)
        self.assertEqual(core.state, "running")
        self.assertNotIn("trip", events(sent))
        self.assertGreater(core.telemetry()["temp_c"], 90)

    def test_mode_change_refused_while_running(self):
        clock, hw, core, sent = rig(mode="normal")
        start(clock, hw, core)
        core.on_setpoints({"seq": 50, "ts": clock.t, "user": "hung", "mode": "shared"})
        self.assertEqual(core.mode, "normal")
        self.assertIn("rejected", events(sent))
        run(clock, hw, core, 5, heartbeat=False)
        self.assertEqual(core.state, "running")       # normal mode: nothing times out

    def test_hub_insisting_on_new_mode_in_shared_fails_safe(self):
        clock, hw, core, sent = rig(mode="shared")
        start(clock, hw, core)
        self.assertEqual(core.state, "running")
        for i in range(int((api.LINK_TIMEOUT_S + 1) / api.CONTROL_PERIOD_S)):
            clock.t += api.CONTROL_PERIOD_S
            hw.advance(api.CONTROL_PERIOD_S)
            if i % 5 == 0:                            # every message asks for normal: each is rejected, no heartbeat
                core.on_setpoints({"seq": 100 + i, "ts": clock.t, "user": "hung", "mode": "normal"})
            core.tick(clock.t)
        self.assertEqual(core.state, "idle")          # link watchdog: outputs off
        self.assertEqual(hw.heater, 0)
        core.on_setpoints({"seq": 999, "ts": clock.t, "user": "hung", "mode": "normal"})
        self.assertEqual(core.mode, "normal")         # idle now, so the change is taken

    def test_reversed_spool_encoder_warns_but_keeps_running(self):
        clock, hw, core, sent = rig(hw_class=ReversedEncoderHardware)
        core.on_setpoints({"seq": 2, "ts": clock.t, "user": "hung", "spool_pct": 50.0})
        start(clock, hw, core, "spool")
        run(clock, hw, core, api.SPOOL_WARN_AFTER_S + 1)
        self.assertEqual(events(sent).count("spool_warning"), 1)
        self.assertTrue(core.telemetry()["spool_warning"])
        self.assertEqual(core.state, "running")

    def test_working_spool_encoder_never_warns(self):
        clock, hw, core, sent = rig()
        core.on_setpoints({"seq": 2, "ts": clock.t, "user": "hung", "spool_pct": 50.0})
        start(clock, hw, core, "spool")
        run(clock, hw, core, 20)
        self.assertNotIn("spool_warning", events(sent))
        self.assertGreater(core.telemetry()["spool_rpm"], 0)


if __name__ == "__main__":
    unittest.main()

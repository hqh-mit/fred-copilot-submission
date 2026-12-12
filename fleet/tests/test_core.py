"""Tests for fred-core's state machine (fleet/core/fred_core.py). No hardware, no broker, no numpy or OpenCV.

The control, guard and vision parts are small stubs defined here, so these tests check Core's own decisions
(states, Stop, trips, link loss, fail-closed) independently of the other fleet/core modules.
"""
import logging
import math
import os
import tempfile
import unittest
from types import SimpleNamespace

from fleet import common as C
from fleet.core import api
from fleet.core.fred_core import Core, check_request


def setUpModule():
    logging.disable(logging.CRITICAL)     # the fail-closed tests log tracebacks on purpose


def tearDownModule():
    logging.disable(logging.NOTSET)


# ---------------------------------------------------------------- stubs
def volts_for(temp_c):
    """Inverse of fleet.common.thermistor_c."""
    r = C.R_REF_OHM * math.exp(C.BETA_K * (1 / (temp_c + 273.15) - 1 / C.T_REF_K))
    return C.V_SUPPLY * C.R_FIXED_OHM / (r + C.R_FIXED_OHM)


class StubHW:
    """A heater with a first-order thermal model, a button and an encoder."""

    def __init__(self, temp=25.0):
        self.temp = temp
        self.heater = self.fan = self.spool = self.extruder = 0.0
        self.button = False
        self.count = 0
        self.offs = 0
        self.volts_error = None

    def advance(self, dt):
        self.temp += dt * (0.5 * self.heater - 0.02 * (self.temp - 25.0))
        self.count += int(self.spool * 10 * dt)

    def read_volts(self):
        if self.volts_error:
            raise self.volts_error
        return volts_for(self.temp)

    def read_encoder(self): return self.count
    def button_pressed(self): return self.button
    def set_heater(self, d): self.heater = d
    def set_fan(self, d): self.fan = d
    def set_spool(self, d): self.spool = d
    def set_extruder(self, r): self.extruder = r
    def set_extruder_flipped(self, f): self.flipped = f

    def all_off(self):
        self.offs += 1
        self.heater = self.fan = self.spool = self.extruder = 0.0

    def close(self): pass

    def outputs(self): return (self.heater, self.fan, self.spool, self.extruder)


class StubLoop:
    def __init__(self): self.filtered, self.resets = None, 0
    def reset(self): self.filtered, self.resets = None, self.resets + 1

    def step(self, now, temp, sp, kp, ki, kd):
        self.filtered = temp
        return max(0.0, min(100.0, 20.0 * (sp - temp)))


class StubSpool:
    def __init__(self): self.last = None

    def update(self, now, count):
        prev, self.last = self.last, (now, count)
        return None if prev is None else (count - prev[1]) / 4704 * 60 / max(now - prev[0], 1e-9)


class StubTimer:
    def __init__(self): self.ticks = []
    def tick(self, now): self.ticks.append(now)

    def mean_period(self, window_s=60):
        t = self.ticks
        return (t[-1] - t[0]) / (len(t) - 1) if len(t) > 1 else None


class StubGuard:
    """Same rules as the contract: cutoff latch, thermistor-fault latch, link watchdog in linked modes."""

    def __init__(self): self.trip, self.bad, self.prev = None, 0, None

    def check(self, now, temp, mode, last_rx, heater_pct=0.0, filtered_c=None, setpoint_c=None, spool_pct=0.0,
              current=None):
        self.last_kw = (heater_pct, filtered_c, setpoint_c)
        newly = False
        if temp is None:
            self.bad += 1
            if self.bad >= api.THERMISTOR_FAULT_READS and not self.trip:
                self.trip, newly = "No temperature reading", True
        else:
            self.bad = 0
            if temp >= api.CUTOFF_C and not self.trip:
                self.trip, newly = f"Over temperature: {temp:.1f} °C", True
        age = None if last_rx is None else now - last_rx
        link_ok = mode not in api.LINKED_MODES or (age is not None and age <= api.LINK_TIMEOUT_S)
        changed = self.prev is not None and link_ok != self.prev
        self.prev = link_ok
        return SimpleNamespace(outputs_allowed=self.trip is None and link_ok, trip=self.trip, link_ok=link_ok,
                               link_age_s=age, newly_tripped=newly, link_changed=changed)

    def clear(self, temp):
        if self.trip and (temp is None or temp >= api.CLEAR_BELOW_C):
            return "Can't clear: too hot or no reading"
        self.trip, self.bad = None, 0
        return None


def stub_validate(msg, current):
    if not isinstance(msg, dict):
        return None, "not an object"
    new = dict(current)
    for k, (lo, hi) in api.LIMITS.items():
        if k in msg:
            if not isinstance(msg[k], (int, float)) or not lo <= msg[k] <= hi:
                return None, f"{k} out of range"
            new[k] = float(msg[k])
    if "mode" in msg:
        if msg["mode"] not in api.MODES:
            return None, "bad mode"
        new["mode"] = msg["mode"]
    return new, None


class StubCamera:
    def __init__(self): self.frames = ["frame"]
    def grab(self): return self.frames[0]


STUB_VISION = SimpleNamespace(
    VisionSettings=lambda: "settings",
    measure_diameter=lambda frame, s: SimpleNamespace(mm=0.42),
    encode_jpeg=lambda frame: b"\xff\xd8jpeg")


def stub_deps():
    return SimpleNamespace(TemperatureLoop=StubLoop, SpoolRate=StubSpool, LoopTimer=StubTimer, Guard=StubGuard,
                           validate_setpoints=stub_validate, vision=STUB_VISION)


class Clock:
    def __init__(self, t=1_000_000.0): self.t = t
    def __call__(self): return self.t


# ---------------------------------------------------------------- helpers
class CoreTest(unittest.TestCase):
    PI = "baran-pi"

    def setUp(self):
        self.clock = Clock()
        self.hw = StubHW()
        self.sent = []
        self.camera = None
        self.core = self.make()

    def make(self, camera=None):
        core = Core(self.PI, self.hw, lambda kind, p: self.sent.append((kind, p)), clock=self.clock,
                    camera=camera, deps=stub_deps())
        # The hub's first heartbeat names the mode; Start is refused until one has arrived.
        core.on_setpoints({"seq": 0, "ts": self.clock.t, "user": "hub", "mode": "normal"})
        return core

    def run_for(self, seconds, setpoints_every=None):
        """Advance the fake clock tick by tick. setpoints_every: also send the heartbeat at that period."""
        for i in range(int(round(seconds / api.CONTROL_PERIOD_S))):
            self.clock.t += api.CONTROL_PERIOD_S
            self.hw.advance(api.CONTROL_PERIOD_S)
            if setpoints_every and i % int(round(setpoints_every / api.CONTROL_PERIOD_S)) == 0:
                self.core.on_setpoints({"seq": i, "ts": self.clock.t, "user": "hub"})
            self.core.tick(self.clock.t)

    def request(self, action, role=None, ts=None, rid=None):
        role = role or (api.START_ROLE if action in api.START_ACTIONS else "operator")
        self._n = getattr(self, "_n", 0) + 1
        self.core.on_request({"id": rid or f"r{self._n}", "ts": self.clock.t if ts is None else ts,
                              "user": "Isaac", "role": role, "action": action})
        return self.replies()[-1]

    def replies(self): return [p for k, p in self.sent if k == "reply"]
    def events(self): return [p["kind"] for k, p in self.sent if k == "event"]

    def confirm(self):
        """The second press on the touchscreen, a moment after the first."""
        self.run_for(api.CONFIRM_MIN_S + 0.2)
        return self.request("confirm")

    def switch(self, *actions, role=api.START_ROLE):
        """Press parts' On or Off, e.g. switch("fan_on", "spool_on"). Start itself switches on only the heater."""
        for action in actions:
            reply = self.request(action, role=role)
            self.assertTrue(reply["ok"], (action, reply))

    def start(self, *parts):
        self.run_for(0.2)
        self.assertTrue(self.request("start")["ok"])
        self.assertEqual(self.core.state, "armed")
        self.assertTrue(self.confirm()["ok"])
        self.assertEqual(self.core.state, "running")
        self.switch(*(f"{p}_on" for p in parts))


# ---------------------------------------------------------------- tests
class Start(CoreTest):
    def test_start_needs_two_presses(self):
        self.run_for(0.5)
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))
        self.request("start")
        self.run_for(2.0)
        self.assertEqual((self.core.state, self.hw.outputs()), ("armed", (0, 0, 0, 0)))
        self.assertTrue(self.request("confirm")["ok"])
        self.run_for(1.0)
        self.assertGreater(self.hw.heater, 0)
        self.assertEqual((self.hw.fan, self.hw.spool, self.hw.extruder), (0, 0, 0))   # Start heats and nothing else
        self.assertIn("armed", self.events())
        self.assertIn("started", self.events())

    def test_second_press_without_a_first_does_nothing(self):
        self.run_for(0.2)
        self.assertFalse(self.request("confirm")["ok"])
        self.run_for(1.0)
        self.assertEqual((self.core.state, self.hw.outputs()), ("idle", (0, 0, 0, 0)))

    def test_double_tap_is_one_press(self):
        self.run_for(0.2)
        self.request("start")
        self.run_for(0.2)
        r = self.request("confirm")
        self.assertFalse(r["ok"])
        self.assertIn("Too fast", r["error"])
        self.assertEqual((self.core.state, self.hw.outputs()), ("armed", (0, 0, 0, 0)))
        self.assertTrue(self.confirm()["ok"])

    def test_only_the_touchscreen_may_press(self):
        self.run_for(0.2)
        for role in ("admin", "operator", "viewer"):
            self.assertFalse(self.request("start", role=role)["ok"], role)
        self.request("start")
        self.run_for(1.0)
        for role in ("admin", "operator"):
            self.assertFalse(self.request("confirm", role=role)["ok"], role)
        self.assertEqual((self.core.state, self.hw.outputs()), ("armed", (0, 0, 0, 0)))

    def test_stop_between_the_presses(self):
        self.run_for(0.2)
        self.request("start")
        self.request("stop", role="viewer")
        self.assertFalse(self.confirm()["ok"])
        self.assertEqual((self.core.state, self.hw.outputs()), ("idle", (0, 0, 0, 0)))

    def test_arm_expires(self):
        self.run_for(0.2)
        self.request("start")
        self.run_for(api.CONFIRM_WINDOW_S + 1)
        self.assertEqual(self.core.state, "idle")
        self.assertIn("arm_expired", self.events())
        self.assertFalse(self.request("confirm")["ok"])
        self.assertEqual(self.core.state, "idle")

    def test_start_before_first_tick_refused(self):
        self.assertFalse(self.request("start")["ok"])     # no guard result yet: fail closed

    def test_viewer_may_not_start(self):
        r = self.request("start", role="viewer")
        self.assertFalse(r["ok"])
        self.assertEqual(self.core.state, "idle")

    def test_stale_start_refused_but_stop_works(self):
        self.run_for(0.2)
        r = self.request("start", ts=self.clock.t - 120)
        self.assertFalse(r["ok"])
        self.assertIn("too old", r["error"])
        self.assertEqual(self.core.state, "idle")
        self.start()
        self.run_for(0.5)
        r = self.request("stop", role="viewer", ts=self.clock.t - 3600)
        self.assertTrue(r["ok"])
        self.assertEqual(self.core.state, "idle")
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))

    def test_replayed_start_refused(self):
        self.run_for(0.2)
        self.assertTrue(self.request("start", rid="same")["ok"])
        self.request("cancel")
        r = self.request("start", rid="same")
        self.assertFalse(r["ok"])
        self.assertEqual(self.core.state, "idle")

    def test_check_request(self):
        now = 100.0
        ok = {"id": "a", "ts": now, "user": "u", "role": "admin", "action": "clear_trip"}
        self.assertIsNone(check_request(ok, now, set()))
        self.assertIsNotNone(check_request({**ok, "action": "reboot"}, now, set()))
        self.assertIsNotNone(check_request({**ok, "user": ""}, now, set()))
        self.assertIsNotNone(check_request(ok, now, {"a"}))
        self.assertIsNone(check_request({"action": "stop"}, now, set()))
        self.assertIsNotNone(check_request("stop", now, set()))


class Stop(CoreTest):
    def check_stopped(self, state="idle"):
        self.assertEqual(self.core.state, state)
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))
        self.run_for(1.0)
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))

    def test_stop_from_idle(self):
        self.run_for(0.2)
        self.assertTrue(self.request("stop")["ok"])
        self.check_stopped()

    def test_stop_from_armed(self):
        self.run_for(0.2)
        self.request("start")
        self.assertEqual(self.core.state, "armed")
        self.request("stop")
        self.check_stopped()
        self.assertFalse(self.confirm()["ok"])      # the old first press is gone
        self.assertEqual(self.core.state, "idle")

    def test_stop_from_running(self):
        self.start()
        self.run_for(0.5)
        self.assertGreater(self.hw.heater, 0)
        self.request("stop")
        self.check_stopped()
        self.assertIn("stopped", self.events())

    def test_stop_from_tripped_keeps_the_latch(self):
        self.start()
        self.hw.temp = api.CUTOFF_C + 10
        self.run_for(0.2)
        self.assertEqual(self.core.state, "tripped")
        self.request("stop")
        self.check_stopped("tripped")

    def test_stop_on_agent_cmd_topic(self):
        self.start()
        self.run_for(0.5)
        self.core.on_agent_cmd({"id": "c1", "ts": self.clock.t, "user": "Hung", "role": "kiosk",
                                "action": "stop"})
        self.check_stopped()

    def test_agent_cmd_other_actions_ignored(self):
        self.start()
        self.core.on_agent_cmd({"id": "c2", "ts": self.clock.t, "user": "Hung", "role": "admin",
                                "action": "reboot"})
        self.core.on_agent_cmd({"id": "c3", "ts": self.clock.t, "user": "Hung", "role": "nobody",
                                "action": "stop"})       # fails check_command
        self.assertEqual(self.core.state, "running")


class Trip(CoreTest):
    def test_over_temperature_trips_latches_and_clears_only_when_cool(self):
        self.start()
        self.hw.temp = api.CUTOFF_C + 5
        self.run_for(0.2)
        self.assertEqual(self.core.state, "tripped")
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))
        self.assertIn("trip", self.events())
        self.hw.temp = api.CLEAR_BELOW_C + 5     # cooler than the cutoff but not cool enough
        self.run_for(0.5)
        self.assertEqual(self.core.state, "tripped")
        self.assertEqual(self.hw.heater, 0)
        r = self.request("clear_trip")
        self.assertFalse(r["ok"])
        self.assertFalse(self.request("start")["ok"])
        self.hw.temp = api.CLEAR_BELOW_C - 30
        self.run_for(0.2)
        self.assertTrue(self.request("clear_trip")["ok"])
        self.assertEqual(self.core.state, "idle")
        self.assertIn("trip_cleared", self.events())
        self.run_for(0.5)
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))   # clearing never restarts anything

    def test_volts_exception_never_leaves_heater_on(self):
        self.start()
        self.run_for(0.5)
        self.assertGreater(self.hw.heater, 0)
        self.hw.volts_error = OSError("SPI gone")
        self.run_for(0.1)
        self.assertEqual(self.hw.heater, 0)           # at once, before the guard latches
        self.run_for(0.5)
        self.assertEqual(self.core.state, "tripped")
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))

    def test_exception_in_tick_turns_everything_off(self):
        self.start()
        self.run_for(0.5)

        def boom(d): raise RuntimeError("fan driver died")
        self.hw.set_fan = boom
        self.assertFalse(self.core.tick(self.clock.t + 0.1))   # must not raise; reports the failure
        self.assertEqual(self.hw.heater, 0)
        self.assertEqual(self.core.state, "idle")
        self.assertIn("error", self.events())


class Switches(CoreTest):
    LEVELS = {"temp_c": 95, "fan_pct": 40, "spool_pct": 30, "extruder_rpm": 4}

    def setUp(self):
        super().setUp()
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", **self.LEVELS})

    def outputs(self):
        self.run_for(1.0)
        return self.hw.fan, self.hw.spool, self.hw.extruder

    def parts_on(self):
        return [p for p, on in self.core.telemetry()["parts"].items() if on]

    def test_start_switches_on_the_heater_only(self):
        self.start()
        self.assertEqual(self.outputs(), (0, 0, 0))
        self.assertGreater(self.hw.heater, 0)
        self.assertEqual(self.parts_on(), ["heater"])

    def test_on_and_off_move_one_part_and_keep_its_level(self):
        self.start()
        self.switch("fan_on")
        self.assertEqual(self.outputs(), (40, 0, 0))
        self.switch("spool_on", "extruder_on")
        self.assertEqual(self.outputs(), (40, 30, 4))
        self.switch("spool_off", role="operator")             # Off is not tied to the touchscreen
        self.assertEqual(self.outputs(), (40, 0, 4))
        self.assertEqual(self.core.setpoints["spool_pct"], 30)
        self.switch("spool_on")
        self.assertEqual(self.outputs(), (40, 30, 4))
        self.assertIn("switched", self.events())

    def test_heater_off_means_no_heat(self):
        self.start()
        self.run_for(1.0)
        self.assertGreater(self.hw.heater, 0)
        self.switch("heater_off", role="operator")
        self.run_for(2.0)
        self.assertEqual((self.core.state, self.hw.heater), ("running", 0))
        self.switch("heater_on")
        self.run_for(1.0)
        self.assertGreater(self.hw.heater, 0)

    def test_on_needs_start_first(self):
        self.run_for(0.2)
        for action in api.ON_ACTIONS:
            reply = self.request(action, role=api.START_ROLE)
            self.assertFalse(reply["ok"], action)
            self.assertIn("Start", reply["error"])
        self.request("start")                                 # armed is not started
        self.assertFalse(self.request("fan_on", role=api.START_ROLE)["ok"])
        self.run_for(1.0)
        self.assertEqual((self.hw.outputs(), self.parts_on()), ((0, 0, 0, 0), []))

    def test_off_while_idle_is_harmless(self):
        self.run_for(0.2)
        for action in api.OFF_ACTIONS:
            self.assertTrue(self.request(action, role="operator")["ok"], action)
        self.assertEqual((self.core.state, self.hw.outputs()), ("idle", (0, 0, 0, 0)))

    def test_only_the_touchscreen_may_switch_on(self):
        self.start()
        for role in ("admin", "operator", "viewer"):
            for action in api.ON_ACTIONS:
                self.assertFalse(self.request(action, role=role)["ok"], (role, action))
        self.assertFalse(self.request("fan_off", role="viewer")["ok"])
        self.assertEqual(self.outputs(), (0, 0, 0))
        self.assertEqual(self.parts_on(), ["heater"])

    def test_stop_switches_every_part_off_and_start_begins_again(self):
        self.start("fan", "spool", "extruder")
        self.run_for(1.0)
        self.request("stop", role="viewer")
        self.run_for(1.0)
        self.assertEqual((self.hw.outputs(), self.parts_on()), ((0, 0, 0, 0), []))
        self.start()
        self.assertEqual(self.outputs(), (0, 0, 0))
        self.assertEqual(self.parts_on(), ["heater"])


class Direction(CoreTest):
    def test_flip_and_back_from_any_operator_while_idle(self):
        self.assertFalse(self.core.telemetry()["extruder_flipped"])
        self.assertTrue(self.request("extruder_dir_flipped")["ok"])
        self.assertTrue(self.hw.flipped)
        self.assertTrue(self.core.telemetry()["extruder_flipped"])
        self.assertTrue(self.request("extruder_dir_normal", role=api.START_ROLE)["ok"])
        self.assertFalse(self.hw.flipped)
        self.assertEqual(self.hw.outputs(), (0.0, 0.0, 0.0, 0.0))        # changing it powers nothing

    def test_viewer_may_not(self):
        self.assertFalse(self.request("extruder_dir_flipped", role="viewer")["ok"])
        self.assertFalse(self.core.extruder_flipped)

    def test_refused_while_the_extruder_is_on(self):
        self.start("extruder")
        reply = self.request("extruder_dir_flipped")
        self.assertEqual((reply["ok"], reply["error"]), (False, "Switch the extruder off first."))
        self.assertFalse(self.hw.flipped)
        self.switch("extruder_off")
        self.run_for(0.2)
        self.assertTrue(self.request("extruder_dir_flipped")["ok"])

    def test_kept_across_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            def make():
                return Core(self.PI, self.hw, lambda *a: self.sent.append(a), clock=self.clock,
                            deps=stub_deps(), trip_file=os.path.join(d, "trip.json"))
            self.core = make()
            self.assertTrue(self.request("extruder_dir_flipped")["ok"])
            self.hw.flipped = None
            self.assertTrue(make().extruder_flipped)
            self.assertTrue(self.hw.flipped)
            with open(os.path.join(d, "extruder.json"), "w") as f:
                f.write("half a fi")
            self.assertFalse(make().extruder_flipped)        # damaged file: normal, and the core still starts


class Link(CoreTest):
    def test_shared_mode_link_loss_stops_and_needs_rearm(self):
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "mode": "shared"})
        self.assertIn("mode", self.events())
        self.run_for(0.2, setpoints_every=0.5)
        self.request("start")
        self.confirm()
        self.run_for(1.0, setpoints_every=0.5)
        self.assertEqual(self.core.state, "running")
        self.run_for(api.LINK_TIMEOUT_S + 0.5)        # the hub goes quiet
        self.assertEqual(self.core.state, "idle")
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))
        self.assertFalse(any(self.core.telemetry()["parts"].values()))
        self.assertIn("link_lost", self.events())
        self.run_for(1.0, setpoints_every=0.5)        # the hub comes back
        self.assertIn("link_back", self.events())
        self.assertEqual(self.core.state, "idle")     # never restarts by itself
        self.assertEqual(self.hw.outputs(), (0, 0, 0, 0))

    def test_shared_mode_start_refused_without_link(self):
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "mode": "shared"})
        self.run_for(api.LINK_TIMEOUT_S + 1)
        self.assertFalse(self.request("start")["ok"])

    def test_normal_mode_holds_without_link(self):
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "fan_pct": 55})
        self.start("fan")
        self.run_for(10.0)
        self.assertEqual(self.core.state, "running")
        self.assertEqual(self.hw.fan, 55)


class Setpoints(CoreTest):
    def test_rejected_setpoints_keep_old_values(self):
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "temp_c": 120, "fan_pct": 40})
        self.core.on_setpoints({"seq": 2, "ts": self.clock.t, "user": "hub", "temp_c": 400, "fan_pct": 10})
        self.assertEqual(self.core.setpoints["temp_c"], 120)
        self.assertEqual(self.core.setpoints["fan_pct"], 40)
        self.assertEqual(self.core.seq, 1)
        self.assertIn("rejected", self.events())
        self.core.on_setpoints({"seq": 3, "ts": self.clock.t, "user": "hub", "mode": "turbo"})
        self.assertEqual(self.core.mode, "normal")

    def test_setpoints_follow_while_running(self):
        self.start("spool", "extruder")
        self.core.on_setpoints({"seq": 5, "ts": self.clock.t, "user": "hub", "spool_pct": 30,
                                "extruder_rpm": 4})
        self.run_for(1.0)
        self.assertEqual((self.hw.spool, self.hw.extruder), (30, 4))
        self.assertGreater(self.core.telemetry()["spool_rpm"], 0)


class ModeChange(CoreTest):
    def test_mode_change_rejected_while_running(self):
        self.start()
        self.run_for(0.5)
        rx, seq = self.core.last_rx, self.core.seq
        self.clock.t += 0.3
        self.core.on_setpoints({"seq": 9, "ts": self.clock.t, "user": "hub", "mode": "shared", "fan_pct": 70})
        self.assertEqual(self.core.mode, "normal")
        self.assertEqual(self.core.setpoints["fan_pct"], api.DEFAULTS["fan_pct"])   # the whole message is refused
        self.assertEqual((self.core.last_rx, self.core.seq), (rx, seq))              # and it is no heartbeat
        rejected = [p["detail"] for k, p in self.sent if k == "event" and p["kind"] == "rejected"]
        self.assertTrue(rejected and "Stop first" in rejected[-1], rejected)
        self.run_for(0.5)
        self.assertEqual(self.core.state, "running")

    def test_repeated_mode_change_events_are_rate_limited(self):
        self.start()
        for i in range(10):            # the hub re-sends every 0.5 s
            self.core.on_setpoints({"seq": i, "ts": self.clock.t, "user": "hub", "mode": "own"})
            self.run_for(0.5)
        self.assertEqual(self.events().count("rejected"), 1)

    def test_mode_change_rejected_while_armed(self):
        self.run_for(0.2)
        self.request("start")
        self.core.on_setpoints({"seq": 2, "ts": self.clock.t, "user": "hub", "mode": "own"})
        self.assertEqual(self.core.mode, "normal")
        self.assertIn("rejected", self.events())

    def test_mode_change_allowed_when_idle_or_tripped(self):
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "mode": "shared"})
        self.assertEqual(self.core.mode, "shared")
        self.core.state = "tripped"
        self.core.on_setpoints({"seq": 2, "ts": self.clock.t, "user": "hub", "mode": "normal"})
        self.assertEqual(self.core.mode, "normal")

    def test_same_mode_while_running_is_fine(self):
        self.start()
        self.core.on_setpoints({"seq": 3, "ts": self.clock.t, "user": "hub", "mode": "normal", "fan_pct": 60})
        self.assertEqual(self.core.setpoints["fan_pct"], 60)
        self.assertEqual(self.core.seq, 3)


class SpoolWarning(CoreTest):
    def stall(self):
        self.hw.read_encoder = lambda: 1234          # encoder unplugged: the count never moves

    def warnings(self):
        return [p["detail"] for k, p in self.sent if k == "event" and p["kind"] == "spool_warning"]

    def test_driven_spool_at_zero_rpm_warns_once(self):
        self.stall()
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "spool_pct": 40})
        self.start("spool")
        self.run_for(api.SPOOL_WARN_AFTER_S - 1)
        self.assertEqual(self.warnings(), [])
        self.assertFalse(self.core.telemetry()["spool_warning"])
        self.run_for(2.0)
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn("encoder reads 0 rpm", self.warnings()[0])
        self.assertTrue(self.core.telemetry()["spool_warning"])
        self.run_for(10.0)
        self.assertEqual(len(self.warnings()), 1)                # one event, not one per tick
        self.assertEqual(self.core.state, "running")             # a warning, never a trip
        self.assertGreater(self.hw.heater, 0)

    def test_warning_clears_when_spool_turns_or_stops(self):
        self.stall()
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "spool_pct": 40})
        self.start("spool")
        self.run_for(api.SPOOL_WARN_AFTER_S + 1)
        self.assertTrue(self.core.spool_warning)
        del self.hw.read_encoder                                 # encoder plugged back in
        self.run_for(0.5)
        self.assertFalse(self.core.spool_warning)
        self.stall()
        self.run_for(api.SPOOL_WARN_AFTER_S + 1)
        self.assertEqual(len(self.warnings()), 2)                # a new episode warns again
        self.core.on_setpoints({"seq": 2, "ts": self.clock.t, "user": "hub", "spool_pct": 0})
        self.run_for(0.3)
        self.assertFalse(self.core.spool_warning)

    def test_turning_spool_or_low_duty_never_warns(self):
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "spool_pct": 40})
        self.start("spool")
        self.run_for(10.0)
        self.stall()
        self.core.on_setpoints({"seq": 2, "ts": self.clock.t, "user": "hub", "spool_pct": api.SPOOL_WARN_MIN_PCT - 1})
        self.run_for(10.0)
        self.assertEqual(self.warnings(), [])

    def test_guard_gets_heater_and_filtered_temperature(self):
        self.start()
        self.run_for(0.5)
        heater, filtered, sp = self.core.guard.last_kw
        self.assertGreater(heater, 0)
        self.assertIsNotNone(filtered)
        self.assertEqual(sp, self.core.setpoints["temp_c"])


class Telemetry(CoreTest):
    def test_exact_fields(self):
        self.run_for(0.5)
        t = self.core.telemetry()
        self.assertEqual(set(t), set(api.TELEMETRY_FIELDS))
        self.assertEqual(t["state"], "idle")
        self.assertAlmostEqual(t["temp_c"], 25.0, places=1)
        self.assertAlmostEqual(t["loop_period_s"], api.CONTROL_PERIOD_S, places=3)
        self.assertEqual(set(t["setpoints"]), set(api.LIMITS))
        self.assertAlmostEqual(t["link_age_s"], 0.5, places=3)    # since the heartbeat sent in make()

    def test_arm_remaining(self):
        self.run_for(0.2)
        self.request("start")
        self.run_for(4.0)
        self.assertAlmostEqual(self.core.telemetry()["arm_remaining_s"], api.CONFIRM_WINDOW_S - 4, delta=0.2)


class Vision(CoreTest):
    def test_normal_mode_measures_locally(self):
        self.core = self.make(camera=StubCamera())
        self.core.vision_step(self.clock.t)
        t = self.core.telemetry()
        self.assertEqual((t["diameter_mm"], t["diameter_src"]), (0.42, "local"))
        self.assertFalse([k for k, _ in self.sent if k == "frame"])

    def test_shared_mode_sends_frames_and_uses_host_diameter(self):
        cam = StubCamera()
        self.core = self.make(camera=cam)
        self.core.on_setpoints({"seq": 1, "ts": self.clock.t, "user": "hub", "mode": "shared"})
        self.core.vision_step(self.clock.t)
        self.assertEqual([p for k, p in self.sent if k == "frame"], [b"\xff\xd8jpeg"])
        self.core.on_diameter({"ts": self.clock.t, "mm": 0.38})
        self.assertEqual(self.core.telemetry()["diameter_src"], "host")
        self.clock.t += 6.0
        self.assertIsNone(self.core.telemetry()["diameter_mm"])   # stale after 5 s

    def test_camera_loss_never_touches_temperature_control(self):
        cam = StubCamera()
        self.core = self.make(camera=cam)
        self.start()
        cam.frames = [None]
        self.clock.t += 1
        self.core.vision_step(self.clock.t)
        self.assertIn("camera_lost", self.events())
        self.run_for(0.5)
        self.assertEqual(self.core.state, "running")
        self.assertGreater(self.hw.heater, 0)
        cam.frames = ["frame"]
        self.clock.t += 1
        self.core.vision_step(self.clock.t)
        self.assertIn("camera_back", self.events())


if __name__ == "__main__":
    unittest.main()

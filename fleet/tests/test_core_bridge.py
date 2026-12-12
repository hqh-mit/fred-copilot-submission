"""Tests for the hub's fred-core bridge (fleet/hub/core_bridge.py). A real Hub and a real Core on FakeHardware,
wired in memory as the broker would wire them. No network, no hardware, no sleeping."""
import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

from fleet import common as C
from fleet.core import api
from fleet.core.fred_core import Core
from fleet.core.hardware import FakeHardware
from fleet.hub import core_bridge
from fleet.hub.hub import Hub

ADMIN = {"user": "Hung", "login": "h@x", "role": "admin"}
OP = {"user": "Isaac", "login": "i@x", "role": "operator"}
VIEWER = {"user": "guest", "login": None, "role": "viewer"}
KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}
PI = "isaac-pi"


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Rig:
    """A hub and one real Core on FakeHardware. Every hub publish is recorded; core topics reach the core at once,
    unless `deaf` is set (a core that never answers). A fake fleet agent answers Stop unless `agent_deaf` is set."""

    def __init__(self, db=":memory:", pi=PI, mode="normal"):
        self.clock = Clock()
        self.pi = pi
        self.sent = []          # (topic, dict) from the hub
        self.deaf = False
        self.agent_deaf = False
        self.hw = FakeHardware(ambient_c=22.0, clock=self.clock, speedup=30.0)
        self.hub = Hub(db, publish=self.hub_publish, clock=self.clock)
        self.core = Core(pi, self.hw, self.core_publish, clock=self.clock)
        self.core.mode = mode

    def hub_publish(self, topic, payload):
        msg = json.loads(payload)
        self.sent.append((topic, msg))
        if topic == C.topic(self.pi, "cmd"):
            if not self.agent_deaf:
                self.core.on_agent_cmd(msg)      # fred-core obeys a Stop sent to the agent
                self.hub.on_mqtt(C.topic(self.pi, "reply"), json.dumps({"id": msg["id"], "ok": True}).encode())
            return
        if self.deaf:
            return
        if topic == api.core_topic(self.pi, "setpoints"):
            self.core.on_setpoints(msg)
        elif topic == api.core_topic(self.pi, "request"):
            self.core.on_request(msg)

    def core_publish(self, kind, payload):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.hub.on_mqtt(api.core_topic(self.pi, kind), data)

    def run(self, seconds, beat=True):
        """Advance time: tick the core at 10 Hz, telemetry at 2 Hz, hub heartbeat at 2 Hz."""
        for i in range(int(round(seconds / api.CONTROL_PERIOD_S))):
            self.clock.t += api.CONTROL_PERIOD_S
            self.hw.advance(api.CONTROL_PERIOD_S)
            self.core.tick()
            if i % 5 == 4:
                self.core_publish("telemetry", self.core.telemetry())
                if beat:
                    self.hub.core.beat()

    def setpoints_sent(self, pi=None):
        return [m for t, m in self.sent if t == api.core_topic(pi or self.pi, "setpoints")]

    def pi_view(self):
        return self.hub.view(OP)["core"]["pis"][self.pi]


class Routing(unittest.TestCase):
    def test_telemetry_events_and_frames_reach_the_view(self):
        r = Rig()
        r.run(1)
        r.core.event("camera_lost", "No frame from the camera.")
        r.hub.on_mqtt(api.core_topic(PI, "frame"), b"\xff\xd8jpeg")
        v = r.hub.view(OP)["core"]
        self.assertEqual(set(v["pis"]), set(C.FRED_MACHINES))
        p = v["pis"][PI]
        self.assertEqual(p["telemetry"]["state"], "idle")
        self.assertEqual(set(p["telemetry"]), set(api.TELEMETRY_FIELDS))
        self.assertEqual(p["events"][0]["kind"], "camera_lost")
        self.assertEqual(p["events"][0]["ts"], r.clock.t)
        self.assertEqual(p["frame_ts"], r.clock.t)
        self.assertEqual(r.hub.core.frame(PI), b"\xff\xd8jpeg")
        self.assertIsNone(p["pending"])
        self.assertIsNone(r.hub.core.frame("baran-pi"))
        # The agent's own topics still work next to the core ones.
        r.hub.on_mqtt(C.topic(PI, "online"), b'{"online": true}')
        self.assertEqual(r.hub.view(OP)["pis"][PI]["status"], "online")

    def test_events_newest_first_capped_and_will_without_ts(self):
        r = Rig()
        for i in range(30):
            r.core.event("error", f"e{i}")
        will = b'{"ts": null, "kind": "error", "detail": "fred-core went offline."}'   # the broker's last will
        r.hub.on_mqtt(api.core_topic(PI, "event"), will)
        ev = r.pi_view()["events"]
        self.assertEqual(len(ev), core_bridge.EVENTS_KEEP)
        self.assertEqual(ev[0]["detail"], "fred-core went offline.")
        self.assertEqual(ev[1]["detail"], "e29")

    def test_own_messages_and_junk_are_ignored(self):
        r = Rig()
        r.hub.on_mqtt(api.core_topic(PI, "setpoints"), b'{"seq": 1, "temp_c": 100}')
        r.hub.on_mqtt(api.core_topic(PI, "telemetry"), b"not json")
        r.hub.on_mqtt("fred/client-pi/core/telemetry", b'{"state": "idle"}')   # the hub has no machine
        p = r.pi_view()
        self.assertIsNone(p["telemetry"])
        self.assertIsNone(p["desired"])
        self.assertNotIn("client-pi", r.hub.view(OP)["core"]["pis"])

    def test_staleness(self):
        r = Rig()
        self.assertTrue(r.pi_view()["stale"])
        self.assertIsNone(r.pi_view()["age_s"])
        r.run(0.5)
        self.assertFalse(r.pi_view()["stale"])
        r.clock.t += core_bridge.STALE_S + 0.5
        p = r.pi_view()
        self.assertTrue(p["stale"])
        self.assertGreater(p["age_s"], core_bridge.STALE_S)


class FirstContactAndHeartbeat(unittest.TestCase):
    def test_no_heartbeat_before_first_contact(self):
        r = Rig()
        r.hub.core.beat()
        self.assertEqual(r.sent, [])

    def test_adopts_the_cores_values_and_mode(self):
        r = Rig(mode="shared")
        r.core.setpoints["temp_c"] = 120.0       # a core already running on its own values
        r.core_publish("telemetry", r.core.telemetry())
        d = r.pi_view()["desired"]
        self.assertEqual(d["temp_c"], 120.0)
        self.assertEqual(d["mode"], "shared")
        self.assertEqual(set(d), set(api.LIMITS) | {"mode"})
        self.assertEqual(r.hub.view(OP)["core"]["mode"], "shared")
        self.assertIn("core_adopt", [a["action"] for a in r.hub.audit()])
        # Later telemetry never overwrites what the hub wants.
        r.core.setpoints["temp_c"] = 70.0
        r.core_publish("telemetry", r.core.telemetry())
        self.assertEqual(r.pi_view()["desired"]["temp_c"], 120.0)

    def test_heartbeat_sends_full_values_with_rising_seq(self):
        r = Rig()
        r.run(3)
        sent = r.setpoints_sent()
        self.assertGreaterEqual(len(sent), 5)
        seqs = [m["seq"] for m in sent]
        self.assertEqual(seqs, sorted(set(seqs)))
        for m in sent:
            self.assertEqual(m["user"], "hub")
            self.assertEqual(set(m), set(api.LIMITS) | {"mode", "seq", "ts", "user"})
        self.assertEqual(r.core.seq, seqs[-1])           # the core applied them
        self.assertEqual(r.setpoints_sent("baran-pi"), [])   # never heard from: nothing sent

    def test_heartbeat_keeps_a_shared_core_linked(self):
        r = Rig(mode="shared")
        r.core.last_rx = r.clock.t                       # as if the old hub had just sent setpoints
        r.run(5)
        self.assertLess(r.core.telemetry()["link_age_s"], api.LINK_TIMEOUT_S)
        self.assertTrue(r.core.g.link_ok)


    def test_heartbeat_stops_when_telemetry_stops(self):
        # A core whose telemetry has stopped gets no heartbeat after HEARTBEAT_STOP_S, so in shared/own its 2 s
        # link cutoff turns the outputs off instead of it running unseen until CONTACT_LOST_S.
        r = Rig(mode="shared")
        r.run(2)
        r.clock.t += core_bridge.HEARTBEAT_STOP_S - 1
        r.sent.clear()
        r.hub.core.beat()
        self.assertEqual(len(r.setpoints_sent()), 1)     # a few dropped telemetry messages are fine
        r.clock.t += 2
        r.sent.clear()
        r.hub.core.beat()
        self.assertEqual(r.setpoints_sent(), [])
        self.assertLess(core_bridge.HEARTBEAT_STOP_S, core_bridge.CONTACT_LOST_S)


class Setpoints(unittest.TestCase):
    def setUp(self):
        self.r = Rig()
        self.r.run(1)
        self.r.sent.clear()

    def test_viewer_refused(self):
        out = self.r.hub.core.set_setpoints(VIEWER, PI, {"temp_c": 110})
        self.assertFalse(out["ok"])
        self.assertIn("viewer", out["error"])
        self.assertEqual(self.r.sent, [])
        self.assertEqual(self.r.hub.audit(1)[0]["ok"], 0)

    def test_out_of_range_refused(self):
        out = self.r.hub.core.set_setpoints(OP, PI, {"temp_c": 200})
        self.assertFalse(out["ok"])
        self.assertIn("outside", out["error"])
        self.assertEqual(self.r.pi_view()["desired"]["temp_c"], api.DEFAULTS["temp_c"])
        self.assertEqual(self.r.sent, [])
        self.assertFalse(self.r.hub.core.set_setpoints(OP, PI, {"mode": "own"})["ok"])   # mode has its own door
        self.assertFalse(self.r.hub.core.set_setpoints(OP, "client-pi", {"temp_c": 100})["ok"])

    def test_unknown_machine_values_refused(self):
        out = self.r.hub.core.set_setpoints(OP, "baran-pi", {"temp_c": 100})
        self.assertFalse(out["ok"])
        self.assertIn("No contact", out["error"])

    def test_success_publishes_and_audits(self):
        out = self.r.hub.core.set_setpoints(OP, PI, {"temp_c": 110, "fan_pct": 50})
        self.assertTrue(out["ok"])
        self.assertEqual(out["desired"]["temp_c"], 110.0)
        self.assertEqual(out["desired"]["kp"], api.DEFAULTS["kp"])
        sent = self.r.setpoints_sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["temp_c"], 110.0)
        self.assertEqual(sent[0]["user"], "Isaac")
        self.assertEqual(self.r.core.setpoints["temp_c"], 110.0)
        a = self.r.hub.audit(1)[0]
        self.assertEqual((a["action"], a["ok"], a["user"]), ("core_setpoints", 1, "Isaac"))
        self.assertIn("temp_c 95 -> 110", a["detail"])

    def test_mode_sets_all_four(self):
        r = Rig()
        for pi in C.FRED_MACHINES:     # first contact from every FrED
            r.hub.on_mqtt(api.core_topic(pi, "telemetry"),
                          json.dumps({"state": "idle", "mode": "normal", "setpoints": api.DEFAULTS}).encode())
        r.sent.clear()
        self.assertFalse(r.hub.core.set_mode(VIEWER, "shared")["ok"])
        self.assertFalse(r.hub.core.set_mode(OP, "turbo")["ok"])
        out = r.hub.core.set_mode(OP, "shared")
        self.assertTrue(out["ok"])
        self.assertEqual(out["skipped"], [])
        v = r.hub.view(OP)["core"]
        self.assertEqual(v["mode"], "shared")
        for pi in C.FRED_MACHINES:
            self.assertEqual(v["pis"][pi]["desired"]["mode"], "shared")
            self.assertEqual(r.setpoints_sent(pi)[-1]["mode"], "shared")
        self.assertEqual(r.core.mode, "shared")
        self.assertEqual(r.hub.audit(1)[0]["action"], "core_mode")


class SetpointsModeRace(unittest.TestCase):
    def test_mode_change_during_a_setpoints_change_is_not_undone(self):
        # Review of PR #8: set_mode running between set_setpoints' check and its write-back restored the old mode.
        import threading
        r = Rig()
        r.run(2)
        orig = core_bridge.validate_setpoints
        results = {}
        th = []

        def racy(changes, cur):
            core_bridge.validate_setpoints = orig
            t = threading.Thread(target=lambda: results.update(mode=r.hub.core.set_mode(ADMIN, "shared")))
            t.start()
            t.join(0.2)              # set_mode must wait for set_setpoints to finish, not slip in between
            th.append(t)
            return orig(changes, cur)

        core_bridge.validate_setpoints = racy
        try:
            res = r.hub.core.set_setpoints(OP, PI, {"temp_c": 100})
        finally:
            core_bridge.validate_setpoints = orig
        th[0].join(5)
        self.assertTrue(res["ok"])
        self.assertTrue(results["mode"]["ok"])
        d = r.hub.core.desired[PI]
        self.assertEqual((d["temp_c"], d["mode"]), (100.0, "shared"))


class Requests(unittest.TestCase):
    def setUp(self):
        self.r = Rig()
        self.r.run(1)

    def test_start_takes_two_presses_on_the_screen(self):
        out = self.r.hub.core.request(KIOSK, PI, "start")
        self.assertEqual(out, {"ok": True, "state": "armed"})
        self.assertIsNone(self.r.pi_view()["pending"])
        self.r.run(0.5)
        self.assertEqual(self.r.pi_view()["telemetry"]["state"], "armed")
        self.r.run(0.5)
        self.assertEqual(self.r.hub.core.request(KIOSK, PI, "confirm"), {"ok": True, "state": "running"})
        self.assertEqual(self.r.core.state, "running")
        a = self.r.hub.audit(5)
        self.assertIn(("core_start", 1), [(x["action"], x["ok"]) for x in a])

    def test_nobody_but_the_screen_can_start(self):
        for me in (OP, VIEWER):
            self.assertFalse(self.r.hub.core.request(me, PI, "start")["ok"])
        self.assertNotIn(api.core_topic(PI, "request"), [t for t, m in self.r.sent])
        self.assertTrue(self.r.hub.core.request(KIOSK, PI, "start")["ok"])
        self.r.run(1)
        out = self.r.hub.core.request(OP, PI, "confirm")
        self.assertEqual(out, {"ok": False, "error": "Start is on the host-pi touchscreen."})
        self.assertEqual(self.r.core.state, "armed")

    def test_parts_switch_on_from_the_screen_and_off_from_anywhere(self):
        core = self.r.hub.core
        core.request(KIOSK, PI, "start")
        self.r.run(1)
        self.assertTrue(core.request(KIOSK, PI, "confirm")["ok"])
        sent = len(self.r.sent)
        for me in (OP, VIEWER):
            self.assertFalse(core.request(me, PI, "fan_on")["ok"])
        self.assertEqual(len(self.r.sent), sent)                # refused at the hub: nothing reaches the FrED
        self.assertEqual(core.request(KIOSK, PI, "fan_on"), {"ok": True, "state": "running"})
        self.assertTrue(self.r.core.parts["fan"])
        self.assertFalse(core.request(VIEWER, PI, "fan_off")["ok"])
        self.assertEqual(core.request(OP, PI, "fan_off"), {"ok": True, "state": "running"})
        self.assertFalse(self.r.core.parts["fan"])
        self.assertEqual(self.r.hub.audit(1)[0]["action"], "core_fan_off")

    def test_safety_limits_only_from_the_screen(self):
        core = self.r.hub.core
        for me in (ADMIN, OP, VIEWER):
            self.assertFalse(core.request(me, PI, "set_limits", {"cutoff_c": 150})["ok"])
        self.assertFalse(core.request(KIOSK, PI, "set_limits")["ok"])
        self.assertNotIn(api.core_topic(PI, "request"), [t for t, m in self.r.sent])
        self.assertTrue(core.request(KIOSK, PI, "set_limits", {"cutoff_c": 180})["ok"])
        self.assertEqual(self.r.core.safety["cutoff_c"], 180.0)
        self.assertIn("cutoff_c", str(self.r.hub.audit(1)[0]))
        out = core.request(KIOSK, PI, "set_limits", {"cutoff_c": 500})
        self.assertFalse(out["ok"])
        self.assertEqual(self.r.core.safety["cutoff_c"], 180.0)

    def test_machine_reading_follows_fred_core_not_the_agents_old_value(self):
        self.r.run(1)
        old = {"adc": {"temp_c": 20.8, "volts": 1.49, "ts": 0},
               "adc_note": "fred-core is running: temperature is in its telemetry"}
        self.r.hub.on_mqtt(C.topic(PI, "telemetry"), json.dumps(old).encode())
        got = self.r.hub.pis[PI]["telemetry"]["adc"]
        self.assertTrue(got["core"])
        self.assertEqual(got["temp_c"], self.r.hub.core.pis[PI]["telemetry"]["temp_c"])
        self.r.hub.core.pis[PI]["rx"] -= 60          # fred-core went quiet: show nothing, never the old number
        self.r.hub.on_mqtt(C.topic(PI, "telemetry"), json.dumps(old).encode())
        self.assertIsNone(self.r.hub.pis[PI]["telemetry"]["adc"])

    def test_viewer_may_stop_but_not_start(self):
        out = self.r.hub.core.request(VIEWER, PI, "start")
        self.assertFalse(out["ok"])
        self.assertIn("viewer", out["error"])
        self.assertNotIn(api.core_topic(PI, "request"), [t for t, m in self.r.sent])
        self.r.hub.core.request(KIOSK, PI, "start")
        out = self.r.hub.core.request(VIEWER, PI, "stop")
        self.assertEqual(out, {"ok": True, "state": "idle"})
        stop = [m for t, m in self.r.sent if t == api.core_topic(PI, "request")][-1]
        self.assertEqual((stop["action"], stop["role"], stop["user"]), ("stop", "viewer", "guest"))
        self.assertEqual(self.r.hub.audit(1)[0]["action"], "core_stop")

    def test_core_refusal_is_passed_on(self):
        out = self.r.hub.core.request(OP, PI, "clear_trip")
        self.assertEqual(out, {"ok": False, "state": "idle", "error": "Not tripped."})

    def test_timeout_gives_plain_error(self):
        self.r.deaf = True
        self.r.hub.core.request_timeout_s = 0.05
        out = self.r.hub.core.request(OP, PI, "cancel")
        self.assertEqual(out, {"ok": False, "error": f"No reply from fred-core on {PI}."})
        self.assertIsNone(self.r.pi_view()["pending"])
        self.assertEqual(self.r.hub.audit(1)[0]["detail"], "no reply")

    def test_stop_reaches_the_agent_when_fred_core_is_not_there(self):
        self.r.deaf = True                       # no fred-core on this Pi: only the agent can stop the stock app
        out = self.r.hub.core.request(VIEWER, PI, "stop")
        self.assertEqual(out, {"ok": True, "state": None})
        cmd = [m for t, m in self.r.sent if t == C.topic(PI, "cmd")][-1]
        self.assertEqual((cmd["action"], cmd["user"]), ("stop", "guest"))
        self.assertIsNone(self.r.pi_view()["pending"])

    def test_stop_is_not_confirmed_by_fred_core_alone(self):
        self.r.agent_deaf = True
        with mock.patch.dict(C.ACTIONS, {"stop": replace(C.ACTIONS["stop"], timeout_s=0.05)}):
            out = self.r.hub.core.request(OP, PI, "stop")
        self.assertFalse(out["ok"])
        self.assertIn("12 V switch", out["error"])

    def test_pending_shows_while_waiting(self):
        seen = []
        orig = self.r.hub_publish

        def spy(topic, payload):
            seen.append(self.r.pi_view()["pending"])
            orig(topic, payload)
        self.r.hub.publish = spy
        self.r.hub.core.request(OP, PI, "cancel")
        self.assertEqual(seen[0]["action"], "cancel")
        self.assertEqual(seen[0]["since"], self.r.clock.t)

    def test_unknown_action_refused(self):
        self.assertFalse(self.r.hub.core.request(OP, PI, "reboot")["ok"])
        self.assertFalse(self.r.hub.core.request(OP, "client-pi", "stop")["ok"])


class History(unittest.TestCase):
    def test_equal_lengths_window_and_cap(self):
        r = Rig()
        r.run(30)
        h = r.hub.core.history(PI, 10)
        self.assertEqual(set(h), set(core_bridge.HISTORY_FIELDS))
        lens = {len(v) for v in h.values()}
        self.assertEqual(len(lens), 1)
        self.assertEqual(lens.pop(), 60)                  # 30 s at 2 Hz
        self.assertEqual(h["ts"], sorted(h["ts"]))
        self.assertEqual(h["setpoint_c"][-1], api.DEFAULTS["temp_c"])
        self.assertIn(len(r.hub.core.history(PI, 0.25)["ts"]), (30, 31))   # last 15 s, both ends included
        self.assertEqual(r.hub.core.history("client-pi", 10)["ts"], [])

    def test_capped_to_600_points_and_60_minutes(self):
        r = Rig()
        t = {"mode": "normal", "setpoints": api.DEFAULTS, "temp_c": 30.0}
        for _ in range(int(70 * 60 * 2)):                # 70 minutes of telemetry at 2 Hz
            r.clock.t += 0.5
            r.hub.on_mqtt(api.core_topic(PI, "telemetry"), json.dumps(t).encode())
        ring = r.hub.core.pis[PI]["history"]
        self.assertLessEqual(r.clock.t - ring[0][0], core_bridge.HISTORY_KEEP_S)
        h = r.hub.core.history(PI, 999)                  # asks for more than 60 min: gets 60
        self.assertLessEqual(len(h["ts"]), core_bridge.HISTORY_MAX_POINTS)
        self.assertGreater(len(h["ts"]), 400)
        self.assertGreaterEqual(h["ts"][0], r.clock.t - 3600)
        self.assertEqual(len({len(v) for v in h.values()}), 1)


def tele(state, mode="normal", **sp):
    """A minimal core telemetry message."""
    return json.dumps({"state": state, "mode": mode, "setpoints": {**api.DEFAULTS, **sp}}).encode()


def start_running(r):
    """Start the rig's core through the hub: two presses on the host-pi screen."""
    assert r.hub.core.request(KIOSK, r.pi, "start")["ok"]
    r.run(1.0)
    assert r.hub.core.request(KIOSK, r.pi, "confirm")["ok"]
    r.run(0.5)
    assert r.core.state == "running", r.core.state


class ModeChange(unittest.TestCase):
    """The mode changes only while every FrED in contact is idle or tripped."""

    def all_in_contact(self, r, state="idle"):
        for pi in C.FRED_MACHINES:
            if pi != r.pi:
                r.hub.on_mqtt(api.core_topic(pi, "telemetry"), tele(state))

    def test_running_machine_refuses_and_nothing_changes(self):
        r = Rig()
        r.run(1)
        self.all_in_contact(r)
        start_running(r)
        r.sent.clear()
        out = r.hub.core.set_mode(OP, "shared")
        self.assertFalse(out["ok"])
        self.assertIn(f"{PI} is running", out["error"])
        self.assertEqual(r.setpoints_sent(), [])
        for pi in C.FRED_MACHINES:
            self.assertEqual(r.hub.view(OP)["core"]["pis"][pi]["desired"]["mode"], "normal")
        self.assertEqual(r.hub.view(OP)["core"]["mode"], "normal")
        a = r.hub.audit(1)[0]
        self.assertEqual((a["action"], a["ok"]), ("core_mode", 0))
        self.assertIn(PI, a["detail"])
        r.run(2)                                         # the heartbeat keeps the old mode; the core keeps running
        self.assertTrue(all(m["mode"] == "normal" for m in r.setpoints_sent()))
        self.assertEqual((r.core.state, r.core.mode), ("running", "normal"))

    def test_armed_machine_refuses(self):
        r = Rig()
        r.run(1)
        self.assertTrue(r.hub.core.request(KIOSK, PI, "start")["ok"])
        r.run(0.5)
        out = r.hub.core.set_mode(OP, "own")
        self.assertFalse(out["ok"])
        self.assertIn(f"{PI} is armed", out["error"])

    def test_all_idle_or_tripped_allows(self):
        r = Rig()
        r.run(1)
        r.hub.on_mqtt(api.core_topic("baran-pi", "telemetry"), tele("tripped"))
        r.sent.clear()
        out = r.hub.core.set_mode(OP, "own")
        self.assertTrue(out["ok"])
        self.assertEqual(sorted(out["skipped"]), sorted(set(C.FRED_MACHINES) - {PI, "baran-pi"}))
        self.assertEqual(r.setpoints_sent()[-1]["mode"], "own")
        self.assertEqual(r.core.mode, "own")

    def test_stale_telemetry_refused_as_unknown(self):
        r = Rig()
        r.run(1)
        r.clock.t += core_bridge.STALE_S + 1             # no telemetry since
        out = r.hub.core.set_mode(OP, "shared")
        self.assertFalse(out["ok"])
        self.assertIn(f"{PI} state unknown", out["error"])
        self.assertEqual(r.pi_view()["desired"]["mode"], "normal")
        # Silent past CONTACT_LOST_S: out of contact, so skipped, and nothing is sent to it.
        r.clock.t += core_bridge.CONTACT_LOST_S
        r.sent.clear()
        out = r.hub.core.set_mode(OP, "shared")
        self.assertTrue(out["ok"])
        self.assertIn(PI, out["skipped"])
        self.assertEqual(r.setpoints_sent(), [])
        r.hub.core.beat()
        self.assertEqual(r.setpoints_sent(), [])

    def test_lost_mode_change_then_started_keeps_the_cores_mode(self):
        r = Rig()
        r.hub.on_mqtt(api.core_topic(PI, "telemetry"), tele("idle"))
        r.deaf = True                                    # the mode message never reaches the core
        self.assertTrue(r.hub.core.set_mode(OP, "shared")["ok"])
        r.hub.on_mqtt(api.core_topic(PI, "telemetry"), tele("running", "normal"))
        self.assertEqual(r.pi_view()["desired"]["mode"], "normal")
        self.assertEqual(r.hub.audit(1)[0]["action"], "core_mode_kept")
        r.sent.clear()
        r.hub.core.beat()
        self.assertEqual(r.setpoints_sent()[0]["mode"], "normal")


class Persistence(unittest.TestCase):
    """After a hub restart the saved values go out only after the machine's own telemetry, and never onto a running
    or armed machine."""

    def first_hub(self):
        fd, db = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        self.addCleanup(os.unlink, db)
        r = Rig(db=db)
        r.run(1)
        self.assertTrue(r.hub.core.set_setpoints(ADMIN, PI, {"temp_c": 130})["ok"])
        self.assertTrue(r.hub.core.set_mode(ADMIN, "own")["ok"])
        return r, db

    def restart_hub(self, r, db):
        r.hub.db.close()
        r.hub = Hub(db, publish=r.hub_publish, clock=r.clock)
        self.addCleanup(r.hub.db.close)
        r.sent.clear()

    def test_saved_values_load_but_nothing_goes_out_before_telemetry(self):
        r, db = self.first_hub()
        self.restart_hub(r, db)
        d = r.pi_view()["desired"]
        self.assertEqual((d["temp_c"], d["mode"]), (130.0, "own"))
        self.assertEqual(r.hub.view(OP)["core"]["mode"], "own")
        r.hub.core.beat()
        self.assertEqual(r.sent, [])
        out = r.hub.core.set_setpoints(OP, PI, {"temp_c": 100})
        self.assertFalse(out["ok"])
        self.assertIn("No contact", out["error"])

    def test_running_core_keeps_its_own_values(self):
        r, db = self.first_hub()
        start_running(r)                                 # running in own mode at 130 °C
        r.core.setpoints["temp_c"] = 120.0              # changed on the machine while the hub was down
        r.core.mode = "shared"
        old_seq = r.setpoints_sent()[-1]["seq"]
        self.restart_hub(r, db)
        r.run(0.5, beat=False)                           # first telemetry: the hub answers at once, without a beat
        sent = r.setpoints_sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]["temp_c"], sent[0]["mode"]), (120.0, "shared"))
        self.assertGreater(sent[0]["seq"], old_seq)
        r.run(3)
        self.assertTrue(all((m["temp_c"], m["mode"]) == (120.0, "shared") for m in r.setpoints_sent()))
        self.assertEqual(r.core.state, "running")
        self.assertTrue(r.core.g.link_ok)
        d = r.pi_view()["desired"]
        self.assertEqual((d["temp_c"], d["mode"]), (120.0, "shared"))
        a = [x for x in r.hub.audit(20) if x["action"] == "core_adopt"][0]
        self.assertIn("replaced by the machine's own", a["detail"])
        self.assertIn("130", a["detail"])
        with r.hub.db_lock:                              # the replacement is saved too
            row = r.hub.db.execute("SELECT data FROM core_desired WHERE pi = ?", (PI,)).fetchone()
        self.assertEqual(json.loads(row[0])["temp_c"], 120.0)

    def test_idle_core_gets_the_saved_values(self):
        r, db = self.first_hub()
        r.core.setpoints = dict(api.DEFAULTS)            # e.g. fred-core restarted with defaults
        r.core.mode = "normal"
        self.restart_hub(r, db)
        r.run(0.5, beat=False)
        sent = r.setpoints_sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]["temp_c"], sent[0]["mode"]), (130.0, "own"))
        self.assertEqual((r.core.setpoints["temp_c"], r.core.mode), (130.0, "own"))
        self.assertFalse([a for a in r.hub.audit(20) if "replaced" in (a["detail"] or "")])

    def test_running_core_with_unreadable_values_gets_nothing(self):
        r, db = self.first_hub()
        self.restart_hub(r, db)
        r.deaf = True
        r.hub.on_mqtt(api.core_topic(PI, "telemetry"), json.dumps({"state": "running", "mode": "own"}).encode())
        r.hub.core.beat()
        self.assertEqual(r.setpoints_sent(), [])
        self.assertEqual(r.pi_view()["desired"]["temp_c"], 130.0)

    def test_back_after_contact_lost_is_first_contact_again(self):
        r = Rig()
        r.run(1)
        start_running(r)
        r.clock.t += core_bridge.CONTACT_LOST_S + 1      # silent: no heartbeat to it any more
        r.sent.clear()
        r.hub.core.beat()
        self.assertEqual(r.setpoints_sent(), [])
        r.deaf = True
        r.hub.on_mqtt(api.core_topic(PI, "telemetry"), tele("running", "shared", temp_c=110))
        d = r.pi_view()["desired"]
        self.assertEqual((d["temp_c"], d["mode"]), (110.0, "shared"))
        self.assertEqual(r.setpoints_sent()[-1]["temp_c"], 110.0)


class Http(unittest.TestCase):
    """The routes in make_handler, through a real server on a spare port."""

    def test_routes(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from pathlib import Path

        from fleet.hub.hub import make_handler
        r = Rig()
        r.run(1)
        r.hub.on_mqtt(api.core_topic(PI, "frame"), b"\xff\xd8jpeg")
        tmp = Path(tempfile.mkdtemp())
        (tmp / "roles.toml").write_text('default_role = "operator"\n')
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(r.hub, str(tmp / "roles.toml"), tmp, kiosk=False))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def get(path):
            with urllib.request.urlopen(base + path) as resp:
                return resp.headers.get("Content-Type"), resp.read()

        def post(path, body):
            req = urllib.request.Request(base + path, json.dumps(body).encode(),
                                         {"X-Fred": "1", "Content-Type": "application/json"})
            with urllib.request.urlopen(req) as resp:
                return json.loads(resp.read())

        ctype, body = get("/api/state")
        self.assertIn(PI, json.loads(body)["core"]["pis"])
        ctype, body = get(f"/api/core/history?pi={PI}&minutes=10")
        self.assertEqual(len(json.loads(body)["ts"]), 2)
        self.assertEqual(get(f"/api/core/frame?pi={PI}"), ("image/jpeg", b"\xff\xd8jpeg"))
        with self.assertRaises(urllib.error.HTTPError) as e:
            get("/api/core/frame?pi=baran-pi")
        self.assertEqual(e.exception.code, 404)
        self.assertTrue(post("/api/core/setpoints", {"pi": PI, "changes": {"fan_pct": 40}})["ok"])
        self.assertEqual(post("/api/core/request", {"pi": PI, "action": "stop"})["state"], "idle")
        self.assertTrue(post("/api/core/mode", {"mode": "normal"})["ok"])


if __name__ == "__main__":
    unittest.main()

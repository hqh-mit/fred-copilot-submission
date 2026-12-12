"""Tests for the fleet agent, hub and shared rules. No hardware and no MQTT broker needed:
a fake Pi is wired straight to the hub in memory."""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fleet import common as C
from fleet.agent.fred_agent import Agent, Hardware, core_state_running, decode_throttled, parse_pinctrl
from fleet.hub.hub import (
    TODO_OWNERS,
    TODO_STATUSES,
    TODO_TRACKS,
    Hub,
    identify,
    load_roles,
    make_handler,
    render_markdown,
)


class FakeHW:
    def __init__(self, volts=1.62, camera=True, presence=None):
        self.pids = []
        self.pins = {p: {"mode": "ip", "level": "hi"} for p in C.STOP_PINS}
        self.volts = volts
        self.camera = camera
        self.presence = list(presence or [1])   # levels returned in order; last one repeats
        self.started = 0
        self.rebooted = False
        self.adc_reads = 0
        self.root = Path(tempfile.mkdtemp())

    def app_pids(self): return list(self.pids)
    def kill_app(self, grace_s=3.0):
        k, self.pids = self.pids, []
        return k
    def start_app(self):
        self.started += 1
        self.pids = [4242]
        return "fred-app"
    def pins_low(self, pins):
        for p in pins:
            self.pins[p] = {"mode": "op", "level": "lo"}
    def pin_states(self, pins): return {p: self.pins[p] for p in pins}
    def presence_level(self):
        return self.presence.pop(0) if len(self.presence) > 1 else self.presence[0]
    def read_ch0_volts(self):
        self.adc_reads += 1
        return self.volts
    def camera_present(self): return self.camera
    def snapshot_jpeg(self): return b"\xff\xd8jpeg"
    def cpu_c(self): return 51.0
    def throttled(self): return decode_throttled("throttled=0x0")
    def system(self): return {"load1": 0.1, "mem_used_pct": 20.0, "disk_used_pct": 30.0, "uptime_s": 100}
    def network(self): return {"eth0": "10.0.0.3", "eth0_up": True, "wifi": "eduroam", "tailscale": "100.1.2.3"}
    def i2c_scan(self): return ["18", "40"]
    def log_roots(self): return {"srv": self.root, "app": self.root / "app"}
    def reboot(self): self.rebooted = True


def wire(pi="baran-pi", **hw_kwargs):
    """A hub and one fake agent connected in memory, as the broker would connect them."""
    hub_box = {}
    hw = FakeHW(**hw_kwargs)

    def agent_publish(kind, payload, retain=False):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        hub_box["hub"].on_mqtt(C.topic(pi, kind), data)

    agent = Agent(pi, hw, agent_publish, is_machine=(pi != C.HUB))

    def hub_publish(topic, payload):
        if topic == C.topic(pi, "cmd"):
            threading.Thread(target=agent.handle, args=(json.loads(payload),), daemon=True).start()

    hub = Hub(":memory:", publish=hub_publish)
    hub_box["hub"] = hub
    return hub, agent, hw


OP = {"user": "Isaac", "login": "i@x", "role": "operator"}
VIEWER = {"user": "guest", "login": None, "role": "viewer"}
KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}


class Thermistor(unittest.TestCase):
    def test_matches_stock_formula(self):
        # 1.65 V is the midpoint of the 100k/100k divider: R = 100k, so exactly 25 C.
        self.assertAlmostEqual(C.thermistor_c(1.65), 25.0, places=6)

    def test_known_readings(self):
        # CH0 volts read on 2026-12-01..03. The stock formula puts hung/isaac/yoon at room
        # temperature; baran-pi's 1.13 V comes out at about 11 C, so its wiring is suspect.
        self.assertAlmostEqual(C.thermistor_c(1.62), 24.2, delta=0.5)
        self.assertAlmostEqual(C.thermistor_c(1.452), 19.9, delta=0.5)
        self.assertAlmostEqual(C.thermistor_c(1.13), 11.1, delta=0.5)

    def test_open_or_shorted_is_none(self):
        for v in (0.0, 3.3, 3.5, None):
            self.assertIsNone(C.thermistor_c(v))


class CommandChecks(unittest.TestCase):
    def cmd(self, **kw):
        base = {"id": "a1", "action": "stop", "user": "Isaac", "role": "operator", "ts": 1000.0}
        base.update(kw)
        return base

    def test_ok(self):
        self.assertIsNone(C.check_command(self.cmd(), 1000.0, set()))

    def test_refusals(self):
        self.assertIn("Unknown", C.check_command(self.cmd(action="rm_rf"), 1000.0, set()))
        self.assertIn("may not", C.check_command(self.cmd(action="start_app", role="viewer"), 1000.0, set()))
        self.assertIn("may not", C.check_command(self.cmd(action="start_app", role="kiosk"), 1000.0, set()))
        self.assertIn("too old", C.check_command(self.cmd(action="checks", ts=900.0), 1000.0, set()))
        self.assertIn("already", C.check_command(self.cmd(), 1000.0, {"a1"}))
        self.assertIn("FrED machine", C.check_command(self.cmd(), 1000.0, set(), is_machine=False))

    def test_stop_works_with_a_wrong_clock(self):
        # Review finding (PR #2): a Pi with a drifted clock must still stop. Replays are still refused.
        self.assertIsNone(C.check_command(self.cmd(ts=0.0), 1000.0, set()))
        self.assertIn("already", C.check_command(self.cmd(ts=0.0), 1000.0, {"a1"}))

    def test_everyone_may_stop(self):
        for role in C.ROLES:
            self.assertTrue(C.allowed(role, "stop"), role)
            self.assertEqual(C.allowed(role, "start_app"), role in ("admin", "operator"), role)


class ArmingStates(unittest.TestCase):
    def test_press_inside_window(self):
        a = C.Arming()
        self.assertIsNone(a.arm("Isaac", "c1", 0))
        self.assertTrue(a.press(10))

    def test_press_after_window_or_idle_does_nothing(self):
        a = C.Arming()
        self.assertFalse(a.press(1))
        a.arm("Isaac", "c1", 0)
        self.assertTrue(a.tick(C.ARM_WINDOW_S + 1))
        self.assertFalse(a.press(C.ARM_WINDOW_S + 2))

    def test_one_arming_at_a_time(self):
        a = C.Arming()
        a.arm("Isaac", "c1", 0)
        self.assertIn("Isaac", a.arm("Baran", "c2", 1))


class AgentTelemetry(unittest.TestCase):
    def test_reads_adc_when_app_stopped(self):
        _, agent, hw = wire()
        t = agent.telemetry()
        self.assertFalse(t["app_running"])
        self.assertAlmostEqual(t["adc"]["temp_c"], C.thermistor_c(1.62), places=1)

    def test_never_touches_adc_while_app_runs(self):
        _, agent, hw = wire()
        hw.pids = [99]
        t = agent.telemetry()
        self.assertTrue(t["app_running"])
        self.assertIsNone(t["adc"])
        self.assertEqual(hw.adc_reads, 0)
        self.assertIn("VNC", t["adc_note"])

    def test_hub_pi_has_no_hardware_reads(self):
        _, agent, hw = wire(pi="host-pi")
        t = agent.telemetry()
        self.assertEqual(hw.adc_reads, 0)
        self.assertFalse(t["machine"])


class EndToEnd(unittest.TestCase):
    def test_viewer_cannot_start_and_it_is_audited(self):
        hub, _, hw = wire()
        r = hub.act(VIEWER, "baran-pi", "start_app")
        self.assertFalse(r["ok"])
        self.assertEqual(hw.started, 0)
        self.assertEqual(hub.audit(1)[0]["action"], "start_app")

    def test_stop_kills_app_and_holds_pins_low(self):
        hub, _, hw = wire()
        hw.pids = [99]
        r = hub.act(KIOSK, "baran-pi", "stop")
        self.assertTrue(r["ok"], r)
        self.assertEqual(hw.pids, [])
        self.assertTrue(all(s["level"] == "lo" and s["mode"] == "op" for s in hw.pins.values()))

    def test_stop_on_hub_pi_is_refused(self):
        hub, _, _ = wire(pi="host-pi")
        self.assertFalse(hub.act(OP, "host-pi", "stop")["ok"])

    def test_start_needs_a_fresh_press(self):
        hub, _, hw = wire(presence=[1, 1, 0, 0])  # released, then pressed
        r = hub.act(OP, "baran-pi", "start_app")
        self.assertTrue(r["ok"], r)
        self.assertEqual(hw.started, 1)

    def test_held_button_never_starts(self):
        hub, agent, hw = wire(presence=[0])  # shorted or held the whole time
        agent.clock = FastClock()
        r = hub.act(OP, "baran-pi", "start_app")
        self.assertFalse(r["ok"])
        self.assertIn("No button press", r["error"])
        self.assertEqual(hw.started, 0)

    def test_stop_cancels_a_waiting_start(self):
        hub, agent, hw = wire(presence=[1])
        box = {}
        th = threading.Thread(target=lambda: box.update(r=hub.act(OP, "baran-pi", "start_app")))
        th.start()
        time.sleep(0.3)
        self.assertEqual(agent.arming.state, "armed")
        self.assertTrue(hub.act(KIOSK, "baran-pi", "stop")["ok"])
        th.join(5)
        self.assertFalse(box["r"]["ok"])
        self.assertEqual(hw.started, 0)

    def test_refused_while_app_runs(self):
        hub, _, hw = wire()
        hw.pids = [99]
        for action in ("reboot", "snapshot", "start_app"):
            self.assertIn("refused", hub.act(OP, "baran-pi", action)["error"], action)
        self.assertFalse(hw.rebooted)

    def test_log_download_stays_inside_roots(self):
        hub, _, hw = wire()
        (hw.root / "run1.csv").write_text("t,temp\n0,25\n")
        r = hub.act(OP, "baran-pi", "get_log", {"name": "srv/run1.csv"}, want_file=True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["data"], b"t,temp\n0,25\n")
        for bad in ("srv/../../etc/passwd", "srv/../x.csv", "etc/passwd", "srv/run1.txt"):
            self.assertFalse(hub.act(OP, "baran-pi", "get_log", {"name": bad})["ok"], bad)

    def test_state_view_marks_stale_and_offline(self):
        hub, agent, _ = wire()
        hub.on_mqtt(C.topic("baran-pi", "telemetry"), json.dumps(agent.telemetry()).encode())
        self.assertEqual(hub.view(OP)["pis"]["baran-pi"]["status"], "online")
        hub.clock = lambda: time.time() + 60
        self.assertEqual(hub.view(OP)["pis"]["baran-pi"]["status"], "stale")
        hub.on_mqtt(C.topic("baran-pi", "online"), b'{"online": false}')
        self.assertEqual(hub.view(OP)["pis"]["baran-pi"]["status"], "offline")


class ReviewFixes(unittest.TestCase):
    def test_pinctrl_input_and_output_lines(self):
        out = " 5: ip    pn | lo // GPIO5 = input\n 6: op dl pn | lo // GPIO6 = output\n13: op dh pd | hi // GPIO13 = output\n"
        st = parse_pinctrl(out)
        self.assertEqual(st[5], {"mode": "ip", "level": "lo"})
        self.assertEqual(st[6], {"mode": "op", "level": "lo"})
        self.assertEqual(st[13], {"mode": "op", "level": "hi"})

    def test_one_glitch_does_not_start(self):
        hub, agent, hw = wire(presence=[1, 0, 1, 1, 0, 1, 1])   # two single-sample glitches, then idle
        agent.clock = FastClock()
        r = hub.act(OP, "baran-pi", "start_app")
        self.assertFalse(r["ok"])
        self.assertEqual(hw.started, 0)

    def test_held_press_starts(self):
        hub, _, hw = wire(presence=[1, 0, 0, 0])
        self.assertTrue(hub.act(OP, "baran-pi", "start_app")["ok"])
        self.assertEqual(hw.started, 1)

    def test_failing_pin_does_not_abort_stop(self):
        hub, _, hw = wire()
        hw.pids = [99]
        calls = []

        def pins_low(pins):
            calls.append(list(pins))
            for p in pins:
                if p != C.PIN_FAN:
                    hw.pins[p] = {"mode": "op", "level": "lo"}
            return [C.PIN_FAN]
        hw.pins_low = pins_low
        r = hub.act(KIOSK, "baran-pi", "stop")
        self.assertFalse(r["ok"])                       # can't confirm the fan pin
        self.assertIn("12 V", r["error"])
        self.assertEqual(hw.pids, [])                   # the app was still closed
        self.assertEqual(len(calls), 2)                 # pins LOW before and after closing the app
        self.assertEqual(hw.pins[C.PIN_HEATER]["level"], "lo")


class StopStartRace(unittest.TestCase):
    """Review finding 2 (PR #2): a Stop that lands while start_app() is running must win."""
    def test_stop_reply_is_true_when_sent(self):
        # The stop that lands mid-launch must not answer until the start has undone itself.
        hub, agent, hw = wire(presence=[1, 0, 0, 0])
        seen_at_reply = {}
        real_start = hw.start_app

        def slow_start():
            th = threading.Thread(target=lambda: seen_at_reply.update(r=hub.act(KIOSK, "baran-pi", "stop")))
            th.start()
            time.sleep(0.3)            # stop runs now; this start still holds the lock
            out = real_start()
            self._th = th
            return out
        hw.start_app = slow_start
        r = hub.act(OP, "baran-pi", "start_app")
        self._th.join(10)
        self.assertFalse(r["ok"])
        self.assertIn("Stop was pressed", r["error"])
        self.assertEqual(hw.pins[C.PIN_HEATER], {"mode": "op", "level": "lo"})
        self.assertTrue(seen_at_reply["r"]["ok"], seen_at_reply)
        self.assertEqual(seen_at_reply["r"]["still_running"], [])
        self.assertEqual(hw.pids, [])

    def test_failing_cleanup_says_use_12v(self):
        hub, agent, hw = wire(presence=[1, 0, 0, 0])
        real_start = hw.start_app

        def start_then_stop():
            agent.stop_epoch += 1          # a stop landed during launch
            return real_start()

        def broken_kill(grace_s=3.0):
            raise OSError("no such process table")
        hw.start_app = start_then_stop
        hw.kill_app = broken_kill
        r = hub.act(OP, "baran-pi", "start_app")
        self.assertFalse(r["ok"])
        self.assertIn("12 V", r["error"])
        self.assertEqual(hw.pins[C.PIN_HEATER], {"mode": "op", "level": "lo"})   # pins still went LOW

    def test_seen_ids_forget_oldest_first(self):
        _, agent, _ = wire()
        for i in range(5003):
            agent.handle({"id": f"c{i}", "action": "list_logs", "user": "x", "role": "operator", "ts": time.time()})
        self.assertNotIn("c0", agent.seen)
        self.assertIn("c5002", agent.seen)
        self.assertEqual(len(agent.seen), 5000)


class FastClock:
    """Time that runs 100x faster, so the 30 s arming window passes in about 0.3 s."""
    def __init__(self):
        self.t0 = time.time()

    def __call__(self):
        return self.t0 + (time.time() - self.t0) * 100


class Identity(unittest.TestCase):
    def test_roles(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write('default_role = "viewer"\n[people."hung@example.com"]\nname = "Hung"\nrole = "admin"\n')
        roles = load_roles(f.name)
        self.assertEqual(identify({"Tailscale-User-Login": "Hung@example.com"}, roles, False)["role"], "admin")
        self.assertEqual(identify({"Tailscale-User-Login": "x@y.z"}, roles, False)["role"], "viewer")
        self.assertEqual(identify({}, roles, False)["role"], "viewer")
        self.assertEqual(identify({"Tailscale-User-Login": "hung@example.com"}, roles, True)["role"], "kiosk")

    def test_missing_roles_file_means_viewer(self):
        self.assertEqual(load_roles("/nonexistent.toml")["default_role"], "viewer")

    def test_markdown_checklist(self):
        out = render_markdown("- [ ] buy cable\n- [x] flash card\n")
        self.assertIn('class="todo"', out)
        self.assertIn('class="done"', out)


class CoreServiceState(unittest.TestCase):
    """The agent must treat fred-core as holding the hardware unless systemd says it has surely stopped."""

    def test_states(self):
        for state in ("active", "activating", "deactivating", "reloading", "refreshing", "", "something new\n"):
            self.assertTrue(core_state_running(state), state)
        for state in ("inactive", "failed", "unknown", "inactive\n"):
            self.assertFalse(core_state_running(state), state)

    def test_hardware_core_running_uses_systemctl(self):
        hw = Hardware("hung", "/nonexistent")
        for out, want in (("activating\n", True), ("deactivating", True), ("active", True), ("inactive", False),
                          ("failed", False)):
            with mock.patch("fleet.agent.fred_agent._run", return_value=out) as run:
                self.assertEqual(hw.core_running(), want, out)
            self.assertEqual(run.call_args[0][0], ["systemctl", "is-active", "fred-core"])


class TeamTodoManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "hub.sqlite")
        self.hub = Hub(self.db_path)

    def tearDown(self):
        self.hub.db.close()
        self.tmp.cleanup()

    def test_seed_once_even_after_deleting_all(self):
        items = self.hub.todos()
        self.assertGreaterEqual(len(items), 8)
        tracks = {t["track"] for t in items}
        for tr in TODO_TRACKS:
            self.assertIn(tr, tracks)
        statuses = {t["status"] for t in items}
        for st in TODO_STATUSES:
            self.assertIn(st, statuses)
        rule_keys = {t["rule_key"] for t in items if t["rule_key"]}
        self.assertEqual(
            rule_keys,
            {"operators_seen", "gpio23_start_ok", "baran_therm_and_cams", "fleet_online", "fred_run_logged"},
        )

        # Delete every item, close DB, reopen Hub on same sqlite file: must NOT re-seed.
        for t in items:
            self.assertTrue(self.hub.todo_delete(OP, {"id": t["id"]})["ok"])
        self.assertEqual(self.hub.todos(), [])
        self.hub.db.close()
        self.hub = Hub(self.db_path)
        self.assertEqual(self.hub.todos(), [])

    def test_crud_validation_and_role_gating(self):
        for role_user in (VIEWER, KIOSK):
            r = self.hub.todo_add(role_user, {"title": "Nope", "track": TODO_TRACKS[0], "owner": "Hung"})
            self.assertFalse(r["ok"])
            self.assertIn("may not", r["error"])
            self.assertEqual(self.hub.audit(1)[0]["action"], "todo_add")
            self.assertEqual(self.hub.audit(1)[0]["ok"], 0)

        # Validation errors
        self.assertFalse(self.hub.todo_add(OP, {"title": "   ", "track": TODO_TRACKS[0]})["ok"])
        self.assertFalse(self.hub.todo_add(OP, {"title": "x" * 241, "track": TODO_TRACKS[0]})["ok"])
        self.assertFalse(self.hub.todo_add(OP, {"title": "Bad track", "track": "Nope"})["ok"])
        self.assertFalse(self.hub.todo_add(OP, {"title": "Bad owner", "track": TODO_TRACKS[0], "owner": "Nobody"})["ok"])
        self.assertFalse(self.hub.todo_add(OP, {"title": "Bad status", "track": TODO_TRACKS[0], "status": "nope"})["ok"])
        self.assertFalse(self.hub.todo_add(OP, {"title": "Bad proof", "track": TODO_TRACKS[0], "proof": "p" * 301})["ok"])

        # Add, update, delete as operator
        added = self.hub.todo_add(OP, {
            "title": "Calibrate spool speed",
            "track": "Safety & Sim",
            "owner": "Isaac",
            "at_pi": True,
            "proof": "Initial note",
        })
        self.assertTrue(added["ok"], added)
        tid = added["id"]
        self.assertEqual(added["todo"]["status"], "open")
        self.assertTrue(added["todo"]["at_pi"])
        self.assertEqual(self.hub.audit(1)[0]["action"], "todo_add")
        self.assertEqual(self.hub.audit(1)[0]["ok"], 1)

        # Viewer/kiosk cannot update or delete
        self.assertFalse(self.hub.todo_update(VIEWER, {"id": tid, "status": "done"})["ok"])
        self.assertEqual(self.hub.audit(1)[0]["action"], "todo_update")
        self.assertFalse(self.hub.todo_delete(KIOSK, {"id": tid})["ok"])
        self.assertEqual(self.hub.audit(1)[0]["action"], "todo_delete")

        upd = self.hub.todo_update(OP, {"id": tid, "status": "doing", "owner": "Baran", "proof": "In progress at Pi"})
        self.assertTrue(upd["ok"], upd)
        self.assertEqual(upd["todo"]["status"], "doing")
        self.assertEqual(upd["todo"]["owner"], "Baran")
        self.assertEqual(upd["todo"]["proof"], "In progress at Pi")

        deleted = self.hub.todo_delete(OP, {"id": tid})
        self.assertTrue(deleted["ok"])
        self.assertFalse(self.hub.todo_delete(OP, {"id": tid})["ok"])

    def test_signal_operators_seen(self):
        roles = {
            "default_role": "viewer",
            "people": {
                "hung@x": {"name": "Hung", "role": "admin"},
                "isaac@x": {"name": "Isaac", "role": "operator"},
                "baran@x": {"name": "Baran", "role": "operator"},
            },
        }
        # Viewer and kiosk are ignored
        self.hub.view(VIEWER)
        self.hub.view(KIOSK)
        item = next(t for t in self.hub.todos(roles) if t["rule_key"] == "operators_seen")
        self.assertIn("0 of 3 operators", item["signal_note"])
        self.assertNotIn("suggestion", item)

        # One operator seen via view()
        self.hub.view({"user": "Hung", "login": "hung@x", "role": "admin"})
        item = next(t for t in self.hub.todos(roles) if t["rule_key"] == "operators_seen")
        self.assertIn("1 of 3 operators", item["signal_note"])
        self.assertNotIn("suggestion", item)

        # Second operator seen via audit (no double count if same person also in seen_logins)
        self.hub._audit({"user": "Isaac", "role": "operator"}, "baran-pi", "checks", True, "ok")
        item = next(t for t in self.hub.todos(roles) if t["rule_key"] == "operators_seen")
        self.assertIn("2 of 3 operators", item["signal_note"])
        self.assertEqual(item["suggestion"]["to"], "done")

    def test_signal_gpio23_and_fred_run_logged(self):
        items0 = {t["rule_key"]: t for t in self.hub.todos() if t["rule_key"]}
        self.assertNotIn("suggestion", items0["gpio23_start_ok"])
        self.assertNotIn("suggestion", items0["fred_run_logged"])

        # Successful start_app in audit triggers both gpio23_start_ok (-> done, never auto-completed)
        # and fred_run_logged (blocked -> doing)
        self.hub._audit(OP, "hung-pi", "start_app", True, "started")
        items1 = {t["rule_key"]: t for t in self.hub.todos() if t["rule_key"]}
        g = items1["gpio23_start_ok"]
        self.assertEqual(g["status"], "open")  # never auto-completed because at_pi=1
        self.assertEqual(g["suggestion"]["to"], "done")
        self.assertIn("hung-pi", g["suggestion"]["why"])

        f = items1["fred_run_logged"]
        self.assertEqual(f["status"], "blocked")
        self.assertEqual(f["suggestion"]["to"], "doing")

        # get_log updates signal_note
        self.hub._audit(OP, "hung-pi", "get_log", True, "run1.csv")
        f2 = next(t for t in self.hub.todos() if t["rule_key"] == "fred_run_logged")
        self.assertIn("get_log", f2["signal_note"])

    def test_signal_baran_therm_and_cams_and_fleet_online(self):
        # 1) Out of range baran-pi temp -> live signal_note, no suggestion
        self.hub.on_mqtt("fred/baran-pi/telemetry", json.dumps({"adc": {"temp_c": 11.1}, "camera": False}).encode())
        self.hub.on_mqtt("fred/isaac-pi/telemetry", json.dumps({"adc": {"temp_c": 22.0}, "camera": False}).encode())
        items = {t["rule_key"]: t for t in self.hub.todos() if t["rule_key"]}
        self.assertIn("11.1", items["baran_therm_and_cams"]["signal_note"])
        self.assertNotIn("suggestion", items["baran_therm_and_cams"])
        self.assertEqual(items["fleet_online"]["signal_note"], "2 of 5 Pis reporting telemetry")

        # 2) baran-pi in 15..35 while blocked & isaac-pi camera False -> suggest doing
        self.hub.on_mqtt("fred/baran-pi/telemetry", json.dumps({"adc": {"temp_c": 21.5}, "camera": False}).encode())
        b = next(t for t in self.hub.todos() if t["rule_key"] == "baran_therm_and_cams")
        self.assertEqual(b["suggestion"]["to"], "doing")

        # 3) baran-pi in 15..35 AND isaac-pi camera True -> suggest done
        self.hub.on_mqtt("fred/isaac-pi/telemetry", json.dumps({"adc": {"temp_c": 22.0}, "camera": True}).encode())
        b = next(t for t in self.hub.todos() if t["rule_key"] == "baran_therm_and_cams")
        self.assertEqual(b["suggestion"]["to"], "done")

    def test_accept_and_dismiss_persistence_and_clear(self):
        self.hub._audit(OP, "baran-pi", "start_app", True, "started")
        g = next(t for t in self.hub.todos() if t["rule_key"] == "gpio23_start_ok")
        self.assertEqual(g["suggestion"]["to"], "done")

        # Dismiss persists across queries
        d = self.hub.todo_update(OP, {"id": g["id"], "dismiss_suggestion": True})
        self.assertTrue(d["ok"])
        self.assertEqual(d["todo"]["dismissed_to"], "done")
        self.assertNotIn("suggestion", d["todo"])
        self.assertEqual(self.hub.audit(1)[0]["action"], "todo_dismiss")

        # Explicit status change clears dismissed_to -> suggestion reappears if status != suggested
        u = self.hub.todo_update(OP, {"id": g["id"], "status": "doing"})
        self.assertTrue(u["ok"])
        self.assertEqual(u["todo"]["dismissed_to"], "")
        self.assertEqual(u["todo"]["suggestion"]["to"], "done")

        # Accept applies suggestion, sets default dated proof when empty, audits todo_accept
        a = self.hub.todo_update(OP, {"id": g["id"], "accept_suggestion": True})
        self.assertTrue(a["ok"])
        self.assertEqual(a["todo"]["status"], "done")
        self.assertTrue(a["todo"]["proof"].startswith("Confirmed ("))
        self.assertNotIn("suggestion", a["todo"])
        self.assertEqual(self.hub.audit(1)[0]["action"], "todo_accept")


class TodoHTTPAndStatic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.roles_path = d / "roles.toml"
        self.roles_path.write_text(
            'default_role = "viewer"\n'
            '[people."hung@x"]\nname = "Hung"\nrole = "admin"\n'
            '[people."isaac@x"]\nname = "Isaac"\nrole = "operator"\n'
        )
        self.docs_dir = d / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / "TEAM.md").write_text("# Team\n| Person | Owns |\n|---|---|\n| Hung | Hub |\n")
        self.hub = Hub(str(d / "hub.sqlite"))
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.hub, str(self.roles_path), self.docs_dir, kiosk=False))
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.hub.db.close()
        self.tmp.cleanup()

    def req(self, path, method="GET", body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        hdrs = dict(headers or {})
        if body is not None:
            hdrs.setdefault("Content-Type", "application/json")
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read().decode())

    def test_http_endpoints_and_security(self):
        # /api/state stays backward-compatible
        code, st = self.req("/api/state", headers={"Tailscale-User-Login": "hung@x"})
        self.assertEqual(code, 200)
        self.assertIn("pis", st)
        self.assertIn("actions", st)

        # GET /api/todos as viewer -> can_edit False
        code, td_view = self.req("/api/todos")
        self.assertEqual(code, 200)
        self.assertFalse(td_view["can_edit"])
        self.assertEqual(td_view["tracks"], list(TODO_TRACKS))
        self.assertEqual(td_view["owners"], list(TODO_OWNERS))
        self.assertEqual(td_view["statuses"], list(TODO_STATUSES))

        # Missing X-Fred: 1 header -> 403
        code, err = self.req("/api/todos/add", method="POST",
                             body={"title": "Test", "track": "Hub UI"},
                             headers={"Tailscale-User-Login": "isaac@x"})
        self.assertEqual(code, 403)
        self.assertIn("X-Fred", err["error"])

        # Viewer POST -> 403 + audited
        code, err = self.req("/api/todos/add", method="POST",
                             body={"title": "Test", "track": "Hub UI"},
                             headers={"X-Fred": "1"})
        self.assertEqual(code, 403)
        self.assertEqual(self.hub.audit(1)[0]["action"], "todo_add")

        # Operator POST add / update / delete -> 200, and operators_seen now sees both Hung & Isaac!
        op_h = {"X-Fred": "1", "Tailscale-User-Login": "isaac@x"}
        code, add_r = self.req("/api/todos/add", method="POST",
                               body={"title": "HTTP todo", "track": "Hub UI", "owner": "Isaac", "at_pi": False},
                               headers=op_h)
        self.assertEqual(code, 200, add_r)
        tid = add_r["id"]

        code, td_op = self.req("/api/todos", headers={"Tailscale-User-Login": "isaac@x"})
        self.assertEqual(code, 200)
        self.assertTrue(td_op["can_edit"])
        op_item = next(t for t in td_op["todos"] if t["rule_key"] == "operators_seen")
        self.assertEqual(op_item["suggestion"]["to"], "done")

        code, upd_r = self.req("/api/todos/update", method="POST",
                               body={"id": tid, "status": "done", "proof": "Tested via HTTP"},
                               headers=op_h)
        self.assertEqual(code, 200, upd_r)
        self.assertEqual(upd_r["todo"]["status"], "done")

        code, del_r = self.req("/api/todos/delete", method="POST", body={"id": tid}, headers=op_h)
        self.assertEqual(code, 200, del_r)

        # Kiosk HTTP server is strictly read-only on /api/todos/*
        kiosk_srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(self.hub, str(self.roles_path), self.docs_dir, kiosk=True),
        )
        kport = kiosk_srv.server_address[1]
        threading.Thread(target=kiosk_srv.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{kport}/api/todos", timeout=5) as resp:
                ktd = json.loads(resp.read().decode())
                self.assertEqual(resp.status, 200)
                self.assertFalse(ktd["can_edit"])
            for ep, payload in (
                ("/api/todos/add", {"title": "Kiosk", "track": "Hub UI"}),
                ("/api/todos/update", {"id": 1, "status": "done"}),
                ("/api/todos/delete", {"id": 1}),
            ):
                kr = urllib.request.Request(
                    f"http://127.0.0.1:{kport}{ep}",
                    data=json.dumps(payload).encode(),
                    method="POST",
                    headers={"Content-Type": "application/json", "X-Fred": "1", "Tailscale-User-Login": "hung@x"},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(kr, timeout=5)
                with ctx.exception:
                    self.assertEqual(ctx.exception.code, 403)
        finally:
            kiosk_srv.shutdown()
            kiosk_srv.server_close()

        # Hub.todos handles None or partial roles dicts safely
        self.assertGreater(len(self.hub.todos(None)), 0)
        self.assertGreater(len(self.hub.todos({"people": None})), 0)

    def test_csp_and_dom_safety_of_team_tab(self):
        js = (Path(__file__).resolve().parents[1] / "hub/static/team-tab.js").read_text(encoding="utf-8")
        # Only the single existing TEAM.md markdown line may assign innerHTML
        self.assertEqual(js.count("innerHTML"), 1)
        self.assertIn("doc.innerHTML = sec.html", js)
        self.assertIn('s.file === "TEAM.md"', js)
        self.assertNotIn("TODO.md", js)
        self.assertIn('id: "new-title"', js)
        self.assertIn('["mine", "Mine"]', js)
        self.assertNotIn("window.confirm", js)
        self.assertNotIn("confirm(", js)
        self.assertNotIn("alert(", js)
        self.assertNotIn("prompt(", js)
        self.assertNotIn(".style.", js)
        self.assertNotIn('style="', js)


class ScreenView(unittest.TestCase):
    """A laptop can show the touchscreen's layout (/screen frames /kiosk) and gains no right to start by doing so."""

    def test_screen_view_on_the_website(self):
        with tempfile.TemporaryDirectory() as d:
            hub = Hub(str(Path(d) / "hub.sqlite"))
            roles = Path(d) / "roles.toml"
            roles.write_text('default_role = "admin"\n')
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(hub, str(roles), Path(d), kiosk=False))
            threading.Thread(target=srv.serve_forever, daemon=True).start()

            def get(path):
                with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}{path}", timeout=5) as r:
                    return r.headers["Content-Security-Policy"], r.read().decode()

            try:
                csp, page = get("/screen")
                self.assertIn('src="/kiosk"', page)
                self.assertIn("microphone 'none'", page)
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertIn("frame-ancestors 'self'", get("/kiosk")[0])     # only the hub's own pages frame it
                csp, page = get("/")
                self.assertIn('href="/screen"', page)
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertEqual(get("/api/state")[0], csp)
                r = hub.core.request(identify({}, load_roles(str(roles)), False), "hung-pi", "start")
                self.assertEqual(r["error"], "Start is on the host-pi touchscreen.")
            finally:
                srv.shutdown()
                srv.server_close()
                hub.db.close()


if __name__ == "__main__":
    unittest.main()

"""Model switching: the agent's steps on a fake Pi, and the hub's order, refusals and undo on five fake Pis."""
import dataclasses
import json
import threading
import time
import unittest
from unittest import mock

from fleet import common as C
from fleet import llm_modes as M
from fleet.agent import model_unit
from fleet.agent.fred_agent import Agent
from fleet.hub import advisor_routes
from fleet.hub.hub import Hub
from fleet.hub.model_switch import ModelSwitch
from fleet.hub.tier3 import DEFAULT_URL, Tier3
from fleet.tests.test_fleet import FakeHW

ME = {"user": "hung", "role": "admin"}
FILE = "/home/hung-user/fred-llm-9b/qwen35_9b.node0.dls"


class FakeHost:
    """The three things model_unit does on a Pi, in memory. Units: name -> text of the unit file."""

    def __init__(self, pi, log, modes=tuple(M.MODES)):
        self.pi, self.log = pi, log
        self.units = {M.unit(m): "[Service]\nExecStart=x\n" for m in modes}
        self.units.update({u: "[Service]\n" for u in M.OLD_UNITS})
        self.on = {"fred-llm-api.service"}
        self.missing: set[str] = set()
        self.broken: set[str] = set()          # units whose start fails

    def systemctl(self, *args, timeout=100.0):
        verb, unit = args[0], args[-1]
        if unit not in self.units:
            return 1, "No files found."
        if verb == "cat":
            return 0, self.units[unit]
        if verb == "is-active":
            return (0, "active") if unit in self.on else (3, "inactive")
        self.log.append((self.pi, verb, unit))
        if verb == "disable":
            self.on.discard(unit)
        if verb == "restart":
            if unit in self.broken:
                return 1, "Job failed."
            self.on.add(unit)
        return 0, ""

    def exists(self, path):
        return path not in self.missing


class Names(unittest.TestCase):
    def test_server_names_say_which_mode(self):
        for name, mode in (("swift27b.node0.dls", "27b"), ("qwen35_9b.node0.dls", "9b"),
                           ("dllama_model_qwen35_4b_q3k35_mtp.m", "4b"), ("qwen35_4b.node0.dls", "4b1"), ("qwen35.m", None), (None, None),
                           ("model_19b.m", None)):
            self.assertEqual(M.mode_of(name), mode, name)


class OneAddress(unittest.TestCase):
    def test_every_mode_answers_where_the_hub_and_the_coding_agent_already_ask(self):
        for m in M.MODES.values():
            self.assertEqual(M.api_url(m.roots[0]), DEFAULT_URL.rstrip("/"), m.id)


class AgentSteps(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.host = FakeHost("isaac-pi", self.log)

    def step(self, step, mode="9b", pi="isaac-pi"):
        return model_unit.step(pi, {"step": step, "mode": mode}, self.host)

    def test_check_needs_the_unit_and_every_file_and_changes_nothing(self):
        self.host.units["fred-model-9b.service"] = f"[Unit]\nAssertPathExists={FILE}\n"
        self.assertTrue(self.step("check")[0])
        self.host.missing.add(FILE)
        self.assertEqual(self.step("check"), (False, "Missing file qwen35_9b.node0.dls."))
        del self.host.units["fred-model-9b.service"]
        self.assertEqual(self.step("check"), (False, "9B is not set up here."))
        self.assertEqual(self.log, [])

    def test_stop_turns_off_old_and_new_units_then_start_turns_on_one(self):
        self.assertTrue(self.step("stop")[0])
        self.assertEqual(self.host.on, set())
        self.assertTrue(self.step("start")[0])
        self.assertEqual(self.host.on, {"fred-model-9b.service"})
        self.assertIn(("isaac-pi", "enable", "fred-model-9b.service"), self.log)

    def test_unknown_words_never_reach_systemctl(self):
        self.assertFalse(self.step("start", mode="; reboot")[0])
        self.assertFalse(self.step("reboot")[0])
        self.assertEqual(self.log, [])

    def test_host_pi_runs_no_model(self):
        self.assertFalse(self.step("start", pi=C.HUB)[0])
        self.assertEqual(self.log, [])


class Model:
    def health(self):
        return True


class Switching(unittest.TestCase):
    def setUp(self):
        # 9B is off the page for now; the switching itself is still tested with it
        on = mock.patch.dict(M.MODES, {"9b": dataclasses.replace(M.MODES["9b"], offered=True)})
        on.start()
        self.addCleanup(on.stop)
        self.ahead = 0.0          # the hub's clock is real time (agents refuse old commands) plus what we skip
        self.log: list = []
        self.hub = Hub(":memory:", clock=self.clock)
        self.hub.tier3 = Tier3(self.hub, Model(), clock=self.clock)
        self.hosts = {pi: FakeHost(pi, self.log) for pi in C.FLEET}
        self.agents = {}
        for pi in C.FLEET:
            def pub(kind, payload, retain=False, pi=pi):
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.hub.on_mqtt(C.topic(pi, kind), data)
            ag = Agent(pi, FakeHW(), pub, is_machine=pi != C.HUB)
            ag.model_host = self.hosts[pi]
            self.agents[pi] = ag
            self.report(pi)
        self.hub.publish = lambda topic, payload: threading.Thread(
            target=self.agents[topic.split("/")[1]].handle, args=(json.loads(payload),), daemon=True).start()
        self.loads = set(M.MODES)           # modes whose server comes up
        self.switch = ModelSwitch(self.hub, probe=self.probe, clock=self.clock, sleep=self.sleep,
                                  load_timeout_s=30)
        self.hub.models = self.switch

    def report(self, pi, **extra):
        tel = {**self.agents[pi].telemetry(), **extra}
        self.hub.on_mqtt(C.topic(pi, "telemetry"), json.dumps(tel).encode())

    def probe(self, pi):
        for m in self.loads:
            if M.unit(m) in self.hosts[pi].on and pi in M.MODES[m].roots:
                return m
        return "27b" if "fred-llm-api.service" in self.hosts[pi].on and "27b" in self.loads else None

    def clock(self):
        return time.time() + self.ahead

    def sleep(self, s):
        self.ahead += s

    def go(self, mode, me=ME):
        return self.switch.start(me, mode, wait=True)

    def on(self):
        return {pi: sorted(self.hosts[pi].on) for pi in M.LLM_PIS}

    def test_27b_to_9b_checks_stops_everything_starts_helpers_before_root_then_points_host_pi(self):
        self.assertEqual(self.go("9b"), {"ok": True, "mode": "9b"})
        self.assertIsNone(self.switch.error)
        self.assertEqual(self.on(), {pi: ["fred-model-9b.service"] for pi in M.LLM_PIS})
        verbs = [(pi, v) for pi, v, u in self.log if v == "restart"]
        self.assertEqual(verbs[-1], ("isaac-pi", "restart"))
        last_off = max(i for i, x in enumerate(self.log) if x[1] == "disable")
        first_on = min(i for i, x in enumerate(self.log) if x[1] == "restart")
        self.assertLess(last_off, first_on)
        v = self.switch.view(ME)
        self.assertEqual((v["answering"], v["chosen"], v["job"], v["error"]), ("9b", "9b", None, None))
        self.assertEqual(self.switch.name(), "9B")

    def test_every_model_can_be_switched_to_from_every_other(self):
        for a in M.MODES:
            for b in (m for m in M.MODES if m != a):
                if self.switch.answering() != a:
                    self.go(a)
                self.assertEqual(self.go(b), {"ok": True, "mode": b}, (a, b))
                self.assertIsNone(self.switch.error, (a, b))
                self.assertEqual(self.switch.answering(), b, (a, b))
                self.assertEqual(self.on(), {pi: [M.unit(b)] for pi in M.LLM_PIS}, (a, b))

    def test_4b_counts_the_copies_that_answer(self):
        self.go("4b")
        v = self.switch.view(ME)
        self.assertEqual((v["answering"], v["copies"]), ("4b", 4))

    def test_one_pi_not_ready_means_nothing_changes(self):
        del self.hosts["baran-pi"].units["fred-model-9b.service"]
        self.go("9b")
        self.assertEqual(self.switch.error, "Nothing was changed. baran-pi: 9B is not set up here.")
        self.assertEqual(self.log, [])
        self.assertEqual(self.switch.answering(), "27b")

    def test_a_model_that_never_answers_puts_the_old_one_back(self):
        self.go("9b")
        self.loads.discard("4b")
        self.go("4b")
        self.assertIn("4B ×4 did not start.", self.switch.error)
        self.assertIn("Back on 9B.", self.switch.error)
        self.assertEqual(self.on(), {pi: ["fred-model-9b.service"] for pi in M.LLM_PIS})
        self.assertEqual(self.switch.chosen, "9b")

    def test_a_unit_that_fails_to_start_puts_the_old_one_back(self):
        self.go("9b")
        self.hosts["hung-pi"].broken.add("fred-model-4b.service")
        self.go("4b")
        self.assertIn("hung-pi: Could not start", self.switch.error)
        self.assertEqual(self.switch.answering(), "9b")

    def test_refusals(self):
        viewer = {"user": "x", "role": "viewer"}
        self.assertIn("may not change", self.go("9b", viewer)["error"])
        self.assertEqual(self.go("13b")["error"], "Unknown model.")
        self.assertEqual(self.go("27b")["error"], "27B is already running.")
        self.ahead += 60
        self.assertIn("offline", self.go("9b")["error"])
        self.assertEqual(self.log, [])

    def test_a_switch_is_allowed_while_the_fred_app_runs(self):
        """Hung, 9 Dec 2026: a switch only stops and starts model services; it touches no pins, camera or outputs."""
        self.report("yoon-pi", app_running=True)
        self.assertEqual(self.go("9b"), {"ok": True, "mode": "9b"})

    def test_the_page_gets_how_long_a_switch_usually_takes_and_how_many_pis_answer(self):
        self.switch.job = {"mode": "27b", "step": "Loading", "by": "hung", "started": self.clock()}
        self.assertEqual(self.switch.view(ME)["job"]["usual_s"], 85.0)       # measured: docs/learnings/L-347.md
        self.switch.job["mode"] = "4b"
        self.assertIsNone(self.switch.view(ME)["job"]["usual_s"])            # never measured: the bar just sweeps
        self.switch.job = None
        self.switch._remember("4b", 42.0)
        self.switch.job = {"mode": "4b", "step": "Loading", "by": "hung", "started": self.clock()}
        self.assertEqual(self.switch.view(ME)["job"]["usual_s"], 42.0)
        self.switch.job = None
        self.assertEqual(self.go("9b"), {"ok": True, "mode": "9b"})
        self.assertIn("9b", self.switch.took)                                 # a finished switch is remembered
        again = ModelSwitch(self.hub, probe=self.probe, clock=self.clock, sleep=self.sleep)
        self.assertEqual(again.took["4b"], 42.0)                              # and survives a hub restart

    def test_a_switch_goes_through_while_the_fred_app_and_fred_core_run(self):
        for pi in M.LLM_PIS:
            self.agents[pi].hw.pids = [4242]                  # the stock app is running on every Pi
            self.agents[pi].hw.core_running = lambda: True    # and so is fred-core
            self.report(pi, app_running=True)
        self.assertEqual(self.go("4b"), {"ok": True, "mode": "4b"})
        self.assertIsNone(self.switch.error)
        self.assertEqual(self.on(), {pi: ["fred-model-4b.service"] for pi in M.LLM_PIS})

    def test_no_switch_while_a_test_holds_the_pis_or_the_advisor_is_answering(self):
        self.hub.queue.view = lambda me: {"running": [{"name": "speed test", "pis": ["hung-pi"]}], "waiting": []}
        self.assertEqual(self.go("9b")["error"], "A test is using the Pis: speed test.")
        self.hub.queue.view = lambda me: {"running": [], "waiting": []}
        self.hub.tier3.busy = lambda: True
        self.assertIn("answering a question", self.go("9b")["error"])

    def test_the_advisor_waits_while_a_switch_runs(self):
        self.switch.job = {"mode": "9b", "step": "Loading", "by": "hung", "started": self.clock()}
        self.assertEqual(self.hub.tier3.start(ME, "why?")["error"], "The model is being switched. Wait for it.")
        self.assertEqual(self.go("4b")["error"], "A switch is already under way.")

    def test_the_choice_survives_a_hub_restart(self):
        self.go("4b")
        again = ModelSwitch(self.hub, probe=self.probe, clock=self.clock)
        self.assertEqual(again.chosen, "4b")

    def test_the_ordinary_action_button_route_cannot_send_it(self):
        self.assertEqual(C.public_action("llm_model"), "")
        self.assertEqual(C.public_action("stop"), "stop")

    def test_9b_is_off_the_choices_and_refused(self):
        mock.patch.stopall()
        self.assertEqual([m["id"] for m in self.switch.view(ME)["modes"]], ["27b", "4b1", "4b"])
        self.assertEqual(self.go("9b"), {"ok": False, "error": "9B is turned off for now."})
        self.assertEqual(self.log, [])

    def test_route(self):
        class H:
            def json(self, obj, code=200):
                return obj, code

        class U:
            path = "/api/model/switch"
        self.assertEqual(advisor_routes.post(H(), self.hub, ME, U(), {"mode": "13b"})[0]["error"], "Unknown model.")


if __name__ == "__main__":
    unittest.main()

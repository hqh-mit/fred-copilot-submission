"""Tests for the tier 3 harness. A fake model stands in for dllama-api; a fake Pi is wired to the hub
in memory (same helper as test_fleet.py). No network, broker or hardware."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fleet import common as C
from fleet.hub import lookup as L
from fleet.hub import tier3 as T
from fleet.hub.hub import make_handler
from fleet.tests.test_fleet import KIOSK, OP, VIEWER, FastClock, wire


class FakeModel:
    def __init__(self, answer="", fail=None):
        self.answer, self.fail, self.calls = answer, fail, []

    def __call__(self, messages, think=False):
        self.calls.append(messages)
        if self.fail:
            raise self.fail
        return self.answer

    def health(self):
        return self.fail is None


def answer(**kw):
    base = {"diagnosis": "Heater on baran-pi runs cold.", "scope": "one", "actions": [], "settings": []}
    base.update(kw)
    return "<think>\nlet me look\n</think>\n```json\n" + json.dumps(base) + "\n```"


def setup(model_answer="", fail=None):
    hub, agent, hw = wire()
    hub._test_agent = agent
    hub.on_mqtt(C.topic("baran-pi", "telemetry"), json.dumps(agent.telemetry()).encode())
    model = FakeModel(model_answer, fail)
    t3 = T.Tier3(hub, model)
    hub.tier3 = t3
    return hub, t3, model, hw


class Parsing(unittest.TestCase):
    def test_strip_thinking(self):
        self.assertEqual(T.strip_thinking("<think>a</think>{}"), "{}")
        self.assertEqual(T.strip_thinking("<think>never closed"), "")
        self.assertEqual(T.strip_thinking("{\"a\": 1}"), "{\"a\": 1}")

    def test_extract_json_skips_chatter_and_fences(self):
        self.assertEqual(T.extract_json('Sure {bad} here:\n```json\n{"a": {"b": 2}}\n```'), {"a": {"b": 2}})
        self.assertIsNone(T.extract_json("no json at all"))

    def test_checks_every_proposal(self):
        summary, items, rejected = T.check_answer({
            "diagnosis": "x", "scope": "weird",
            "actions": [{"pi": "baran-pi", "action": "stop"},
                        {"pi": "baran-pi", "action": "rm -rf"},          # not on the list
                        {"pi": "host-pi", "action": "stop"},             # hub is not a machine
                        {"pi": "nobody-pi", "action": "checks"},         # unknown machine
                        {"pi": "baran-pi", "action": "get_log"}],        # on agent list, not proposable
            "settings": [{"pi": "baran-pi", "name": "temperature_setpoint_c", "value": 100},
                         {"pi": "baran-pi", "name": "temperature_setpoint_c", "value": 400},  # out of range
                         {"pi": "baran-pi", "name": "fan_duty_pct", "value": "lots"},         # not a number
                         {"pi": "baran-pi", "name": "fan_duty_pct", "value": True},           # bool is not a number
                         {"pi": "baran-pi", "name": "heater_open_loop_pwm", "value": 50}]})   # not on the list
        self.assertEqual(summary["scope"], "unclear")
        self.assertEqual([(i["kind"], i.get("action") or i.get("name")) for i in items],
                         [("action", "stop"), ("setting", "temperature_setpoint_c")])
        self.assertEqual(len(rejected), 8)
        self.assertTrue(all(i["status"] == "pending" for i in items))

    def test_all_expands_to_the_four_machines(self):
        _, items, _ = T.check_answer({"settings": [{"pi": "all", "name": "fan_duty_pct", "value": 40}]})
        self.assertEqual(sorted(i["pi"] for i in items), sorted(C.FRED_MACHINES))

    def test_prompt_lists_only_allowed_things(self):
        p = T.system_prompt()
        for n in T.PROPOSABLE:
            self.assertIn(n, p)
        self.assertNotIn("get_log", p)
        self.assertIn("65–150", p)


class TwoStageInstructions(unittest.TestCase):
    def test_the_instructions_are_two_system_messages_with_the_same_words(self):
        parts = T.system_messages()
        self.assertEqual([m["role"] for m in parts], ["system", "system"])
        self.assertEqual(" ".join(w for m in parts for w in m["content"].split()), " ".join(T.system_prompt().split()))
        self.assertIn("Rules:", parts[0]["content"])
        self.assertTrue(parts[1]["content"].startswith(T.SPLIT_AT))
        self.assertIn("spool_ma_med", parts[1]["content"])      # a new measure only changes the second one
        self.assertNotIn("spool_ma_med", parts[0]["content"])

    def test_every_system_message_is_a_stage_the_model_keeps(self):
        user = {"role": "user", "content": "x"}
        self.assertEqual(T._stages([*T.system_messages(), user]), [1, 2])
        self.assertEqual(T._stages([{"role": "system", "content": "s"}, user]), 1)
        self.assertEqual(T._stages([user]), 1)
        body = json.loads(T.ChatModel("http://x/v1")._request([*T.system_messages(), user], False, False).data)
        self.assertEqual(body["fred_prefix_messages"], [1, 2])

    def test_the_question_reaches_the_model_after_both_system_messages(self):
        hub, t3, model, _ = setup(answer())
        self.assertTrue(t3.start(OP, "Fiber thin on baran", wait=True)["ok"])
        roles = [m["role"] for m in model.calls[0]]
        self.assertEqual(roles, ["system", "system", "user"])


class Runs(unittest.TestCase):
    def test_run_stores_proposals_and_prompt_has_fleet_data(self):
        hub, t3, model, _ = setup(answer(settings=[{"pi": "baran-pi", "name": "temperature_setpoint_c",
                                                    "value": 100, "why": "cold"}]))
        r = t3.start(OP, "Fiber thin on baran", wait=True)
        self.assertTrue(r["ok"], r)
        v = hub.view(OP)["tier3"]
        self.assertEqual(v["latest"]["status"], "done", v["latest"])
        self.assertEqual(v["latest"]["summary"]["scope"], "one")
        self.assertEqual(len(v["latest"]["items"]), 1)
        self.assertIsNotNone(v["latest"]["model_start"])
        self.assertGreaterEqual(v["latest"]["model_end"], v["latest"]["model_start"])
        user_msg = model.calls[0][-1]["content"]
        self.assertIn("baran-pi", user_msg)
        self.assertIn("Fiber thin on baran", user_msg)
        self.assertNotIn("prompt", v["latest"])       # the page doesn't get the full prompt

    def test_viewer_and_kiosk_cannot_run_or_approve(self):
        hub, t3, model, _ = setup(answer(actions=[{"pi": "baran-pi", "action": "checks"}]))
        for who in (VIEWER, KIOSK):
            self.assertFalse(t3.start(who)["ok"])
        self.assertEqual(model.calls, [])
        t3.start(OP, wait=True)
        run = t3.runs[-1]
        self.assertFalse(t3.decide(VIEWER, run["id"], run["items"][0]["id"], True)["ok"])
        self.assertEqual(run["items"][0]["status"], "pending")

    def test_one_run_at_a_time(self):
        hub, t3, _, _ = setup()
        gate = threading.Event()
        t3.model = lambda m, think=False: (gate.wait(5), answer())[1]
        self.assertTrue(t3.start(OP)["ok"])
        self.assertFalse(t3.start(OP)["ok"])
        gate.set()

    def test_model_offline_is_an_error_not_a_crash(self):
        hub, t3, _, _ = setup(fail=OSError("connection refused"))
        t3.start(OP, wait=True)
        latest = hub.view(OP)["tier3"]["latest"]
        self.assertEqual(latest["status"], "error")
        self.assertIn("connection refused", latest["error"])

    def test_unreadable_answer_is_an_error(self):
        hub, t3, _, _ = setup("<think>ran out of tokens")
        t3.start(OP, wait=True)
        self.assertIn("no readable JSON", hub.view(OP)["tier3"]["latest"]["error"])

    def test_runs_survive_a_hub_restart(self):
        hub, t3, _, _ = setup(answer())
        t3.start(OP, wait=True)
        again = T.Tier3(hub, FakeModel())
        self.assertEqual(again.runs[-1]["id"], t3.runs[-1]["id"])


class Approval(unittest.TestCase):
    def test_nothing_happens_without_approval(self):
        hub, t3, _, hw = setup(answer(actions=[{"pi": "baran-pi", "action": "stop"}]))
        hw.pids = [99]
        t3.start(OP, wait=True)
        self.assertEqual(hw.pids, [99])               # the model's stop was only proposed

    def test_approved_action_goes_through_the_normal_path(self):
        hub, t3, _, hw = setup(answer(actions=[{"pi": "baran-pi", "action": "stop"}]))
        hw.pids = [99]
        t3.start(OP, wait=True)
        run = t3.runs[-1]
        r = t3.decide(OP, run["id"], run["items"][0]["id"], True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(hw.pids, [])
        self.assertEqual(run["items"][0]["status"], "done")
        self.assertIn("99", run["items"][0]["reply"])     # the killed app pid is kept for the page
        actions = [a["action"] for a in hub.audit(10)]
        self.assertIn("tier3_approve", actions)
        self.assertIn("stop", actions)
        self.assertFalse(t3.decide(OP, run["id"], run["items"][0]["id"], True)["ok"])   # only once

    def test_approved_start_still_needs_the_button(self):
        hub, t3, _, hw = setup(answer(actions=[{"pi": "baran-pi", "action": "start_app"}]))
        agent = hub._test_agent
        agent.clock = FastClock()      # the 30 s window passes in about 0.3 s; nobody presses
        t3.start(OP, wait=True)
        run = t3.runs[-1]
        r = t3.decide(OP, run["id"], run["items"][0]["id"], True)
        self.assertFalse(r["ok"])
        self.assertIn("No button press", r["error"])
        self.assertEqual(hw.started, 0)
        self.assertEqual(run["items"][0]["status"], "failed")

    def test_approved_setting_is_a_note_and_sends_nothing(self):
        hub, t3, _, _ = setup(answer(settings=[{"pi": "baran-pi", "name": "fan_duty_pct", "value": 40}]))
        sent = []
        hub.publish = lambda t, p: sent.append(t)
        t3.start(OP, wait=True)
        run = t3.runs[-1]
        r = t3.decide(OP, run["id"], run["items"][0]["id"], True)
        self.assertTrue(r["ok"])
        self.assertIn("Type into the FrED app", r["note"])
        self.assertEqual(sent, [])

    def test_dismiss(self):
        hub, t3, _, hw = setup(answer(actions=[{"pi": "baran-pi", "action": "reboot"}]))
        t3.start(OP, wait=True)
        run = t3.runs[-1]
        self.assertTrue(t3.decide(OP, run["id"], run["items"][0]["id"], False)["ok"])
        self.assertEqual(run["items"][0]["status"], "dismissed")
        self.assertFalse(hw.rebooted)


class Models:
    """Stands in for ModelSwitch: which model answers."""
    job = None

    def __init__(self, mode):
        self.mode = mode

    def refresh(self):
        pass

    def answering(self):
        return self.mode

    def view(self, me):
        return None


PROPOSES = answer(actions=[{"pi": "baran-pi", "action": "start_app"}],
                  settings=[{"pi": "baran-pi", "name": "fan_duty_pct", "value": 40}])


class AnyModel(unittest.TestCase):
    """Hung, 9 Dec: the 4B does everything the 27B does (lookup.LOOKUP_ONLY is off)."""

    def test_every_model_diagnoses_proposes_and_takes_tasks(self):
        for mode, label in (("27b", "27B"), ("4b1", "4B ×1"), ("4b", "4B ×4")):
            hub, t3, model, _ = setup(PROPOSES)
            hub.models = Models(mode)
            self.assertTrue(t3.start(OP, "Why is baran-pi cold?", wait=True)["ok"], mode)
            run = t3.runs[-1]
            self.assertEqual((run["model"], run["lookup"], len(run["items"])), (label, False, 2), run["error"])
            self.assertEqual(t3.view(OP)["lookup_only"], False)
            self.assertTrue(t3.start(OP, "x", wait=True, talk=["a record"])["ok"], mode)

    def test_an_unknown_model_is_still_not_trusted(self):
        hub, t3, model, _ = setup(PROPOSES)
        hub.models = Models(None)
        self.assertIn("which model", t3.start(OP, "why", wait=True)["error"])

    def test_a_4b_proposal_can_be_approved_by_an_operator_only(self):
        hub, t3, _, _ = setup(PROPOSES)
        hub.models = Models("4b1")
        t3.start(OP, "Why is it cold?", wait=True)
        run = t3.runs[-1]
        self.assertIn("may not approve", t3.decide(VIEWER, run["id"], run["items"][0]["id"], True)["error"])
        self.assertNotIn("Only the 27B", str(t3.decide(OP, run["id"], run["items"][0]["id"], True)))


@mock.patch.object(L, "LOOKUP_ONLY", True)
class SmallModels(unittest.TestCase):
    """Hung, 7 Dec: the 4B only looks things up (so would a 9B loaded by hand); unknown things go to the 27B.
    Off since 9 Dec; these tests hold the rule for when lookup.LOOKUP_ONLY is turned back on."""

    def test_a_small_model_can_never_propose_even_if_it_tries(self):
        for mode in ("9b", "4b1", "4b"):
            hub, t3, model, _ = setup(PROPOSES)
            hub.models = Models(mode)
            self.assertTrue(t3.start(OP, "What is baran-pi's temperature?", wait=True)["ok"])
            run = t3.runs[-1]
            self.assertEqual((run["status"], run["lookup"], run["items"]), ("done", True, []), run["error"])
            self.assertNotIn("diagnosis", run["summary"])
            self.assertEqual(len(run["rejected"]), 2)
            self.assertNotIn("start_app", model.calls[0][0]["content"])
            self.assertIn("Question: What is baran-pi", model.calls[0][1]["content"])
            page = t3.view(OP)                       # its own words are stored but never sent to the page
            self.assertEqual((page["latest_raw"], page["latest"]["stream_output"]), (None, ""))
            self.assertNotIn("runs cold", json.dumps(page))

    def test_plain_answer_and_needs_27b(self):
        hub, t3, model, _ = setup("It reads 21 C.")
        hub.models = Models("9b")
        t3.start(OP, "baran-pi temperature", wait=True)
        self.assertEqual(t3.runs[-1]["summary"], {"answer": "It reads 21 C.", "needs_27b": False})
        model.answer = '{"answer": "maybe the fan", "needs_27b": true}'
        t3.start(OP, "baran-pi fiber", wait=True)
        self.assertEqual(t3.runs[-1]["summary"], {"answer": "", "needs_27b": True})

    def test_judgement_questions_never_reach_a_small_model(self):
        hub, t3, model, _ = setup(PROPOSES)
        hub.models = Models("4b1")
        for note in ("", "Why is the fiber thin?", "Diagnose the latest run and propose a rule", "What should we do?"):
            r = t3.start(OP, note, wait=True)
            self.assertEqual((r["ok"], r["needs_27b"]), (False, True), note)
            self.assertIn("Needs 27B", r["error"])
        self.assertEqual((model.calls, t3.runs), ([], []))

    def test_unknown_model_is_not_trusted(self):
        hub, t3, model, _ = setup(PROPOSES)
        hub.models = Models(None)
        self.assertIn("which model", t3.start(OP, "temperatures", wait=True)["error"])
        self.assertEqual(model.calls, [])

    def test_the_27b_still_diagnoses_and_proposes(self):
        hub, t3, _, _ = setup(PROPOSES)
        hub.models = Models("27b")
        t3.start(OP, "Why is it cold?", wait=True)
        self.assertEqual((t3.runs[-1]["model"], t3.runs[-1]["lookup"], len(t3.runs[-1]["items"])), ("27B", False, 2))

    def test_old_small_model_proposals_are_withdrawn_and_cannot_be_approved(self):
        hub, t3, _, hw = setup(PROPOSES)
        t3.start(OP, wait=True)
        run = t3.runs[-1]
        run["model"] = "4B ×4"                       # as the hub stored them before the rule
        del run["lookup"]
        self.assertIn("Only the 27B", t3.decide(OP, run["id"], run["items"][0]["id"], True)["error"])
        t3._save(run)
        again = T.Tier3(hub, FakeModel()).runs[-1]
        self.assertTrue(again["withdrawn"])
        self.assertEqual({i["status"] for i in again["items"]}, {"rejected"})
        hub.tier3 = T.Tier3(hub, FakeModel())
        self.assertNotIn("runs cold", json.dumps(hub.tier3.view(OP)))


class RealClient(unittest.TestCase):
    """ChatModel against a tiny local server that answers like dllama-api."""

    def test_chat_and_health(self):
        seen = {}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                self.send_response(200 if self.path == "/v1/models" else 404)
                self.end_headers()
                self.wfile.write(b'{"data": []}')

            def do_POST(self):
                seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = json.dumps({"choices": [{"message": {"role": "assistant", "content": "hi"}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            m = T.ChatModel(f"http://127.0.0.1:{srv.server_address[1]}/v1", timeout_s=5)
            self.assertTrue(m.health())
            self.assertEqual(m([{"role": "user", "content": "x"}]), "hi")
            self.assertFalse(seen["body"]["stream"])
            # thinking is off unless asked for, the reply limit grows with it, and the system prompt is kept
            keys = ("fred_think", "max_tokens", "fred_prefix_messages")
            self.assertEqual([seen["body"][k] for k in keys], [False, 800, 1])
            m([{"role": "user", "content": "x"}], think=True)
            self.assertEqual([seen["body"][k] for k in keys], [True, 2048, 1])
            m.stream([{"role": "user", "content": "x"}], think=True)    # this server answers with plain JSON
            self.assertEqual([seen["body"][k] for k in keys + ("stream",)], [True, 2048, 1, True])
            self.assertFalse(T.ChatModel("http://127.0.0.1:1/v1").health())
        finally:
            srv.shutdown()


class Thinking(unittest.TestCase):
    def test_stream_as_dllama_sends_it_and_speed_leaves_out_prompt_reading(self):
        hub, t3, _, _ = setup()
        now, seen = [1000.0], []
        t3.clock = lambda: now[0]
        reply = answer().split("```json\n")[1].split("\n```")[0]

        class Streams:
            def stream(self, messages, on_token=None, think=False):
                on_token("<think>\n")                       # sent before the prompt is read
                seen.append(dict(t3.runs[-1]))
                now[0] += 900                               # reading the prompt
                for piece in ("The", " fan", " is", " low", ".", "\n</think>\n\n", reply):
                    on_token(piece)
                    seen.append(dict(t3.runs[-1]))
                    now[0] += 0.5
                return "<think>\nThe fan is low.\n</think>\n\n" + reply

        t3.model = Streams()
        t3.start(OP, wait=True, think=True)
        self.assertEqual((seen[0]["stream_thought"], seen[0]["stream_output"], seen[0]["tok_per_s"]), ("", "", None))
        self.assertEqual((seen[3]["stream_thought"], seen[3]["stream_output"]), ("The fan is", ""))
        run = t3.runs[-1]
        self.assertEqual((run["status"], run["think"], run["stream_thought"]), ("done", True, "The fan is low."))
        self.assertGreater(run["tok_per_s"], 1.0)           # not 0.0x from the 900 s of reading

    def test_running_out_of_room_while_thinking_says_so(self):
        hub, t3, _, _ = setup("<think>\nstill going")
        t3.start(OP, wait=True, think=True)
        self.assertIn("still thinking", t3.runs[-1]["error"])

    def test_the_page_decides_and_the_default_is_off(self):
        hub, t3, _, _ = setup(answer())
        tmp = Path(tempfile.mkdtemp(prefix="fred_t3_http_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "roles.toml").write_text('default_role = "operator"\n')
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(hub, str(tmp / "roles.toml"), tmp, kiosk=False))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        for body, want in (({"note": "a"}, False), ({"note": "b", "think": True}, True)):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/tier3/run",
                                         json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "X-Fred": "1"})
            with urllib.request.urlopen(req) as r:
                self.assertTrue(json.loads(r.read())["ok"])
            for th in threading.enumerate():
                if th.name == "tier3-run":
                    th.join(5)
            self.assertEqual(t3.runs[-1]["think"], want)


class Deploy(unittest.TestCase):
    def test_what_deploy_copies_is_enough_to_import_the_hub(self):
        root = Path(__file__).resolve().parents[2]
        script = (root / "deploy/deploy_fleet.sh").read_text()
        pack = re.search(r'^  tar -cz .*?"\$\{extra\[@\]\}"', script, re.M | re.S).group(0)    # the script's own command
        tmp = Path(tempfile.mkdtemp(prefix="fred_deploy_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["bash", "-c", f'set -eo pipefail; extra=(); {pack} | tar -xz -C "$1"', "-", str(tmp)],
                       cwd=root, check=True)
        r = subprocess.run([sys.executable, "-B", "-c", "import fleet.hub.hub, fleet.hub.core_bridge, fleet.hub.tier3"],
                           cwd=tmp, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(list(tmp.glob("sim/test_*.py")))


class Pages(unittest.TestCase):
    def test_no_page_script_can_print_the_word_null(self):
        # h() skips null; the browser's own replaceChildren() and append() write it out as text
        static = Path(__file__).resolve().parents[1] / "hub/static"
        for f in static.glob("*.js"):
            js = f.read_text(encoding="utf-8")
            for call in re.finditer(r"\.(?:replaceChildren|append|prepend)\(", js):
                depth, args = 0, [""]
                for c in js[call.end():]:
                    depth += (c in "([{") - (c in ")]}")
                    if depth < 0:
                        break
                    if c == "," and not depth:
                        args.append("")
                    else:
                        args[-1] += c
                for a in args:
                    with self.subTest(file=f.name, line=js[:call.start()].count("\n") + 1):
                        self.assertNotRegex(a.strip(), r":\s*(null|undefined)$")


if __name__ == "__main__":
    unittest.main()

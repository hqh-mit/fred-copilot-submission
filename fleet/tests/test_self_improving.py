"""End-to-end and unit tests for Group A of the Self-Improving FrEDge Factory loop.

Covers:
1. Persistent 2 Hz CSV run logger + compact run summaries in CoreBridge
2. scripts/stock_to_flat.py conversion from multi-section stock FrED CSV
3. Toggleable <1 ms Tier 2 copilot hook (SafetyCheck -> learned rules -> optional policy,
   cooldowns, limits, 3-correction cap, immediate core stop)
4. Tier 3 reflection with recent_runs, core setpoint updates, rule replay verification,
   false-alarm blocking, learned_rules.json persistence, and learning_note recording
5. scripts/inject_scenario.py (all 4 scenarios) + scripts/score_and_plot.py HTML report
"""
import csv
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from fleet import common as C
from fleet.core import api
from fleet.core.fred_core import Core
from fleet.core.hardware import FakeHardware
from fleet.hub import core_bridge, tier3 as T
from fleet.hub.hub import Hub, make_handler
from fleet.tests.test_core_bridge import ADMIN, OP, PI, VIEWER, Rig, start_running
from fleet.tests.test_tier3 import FakeModel, answer
from scripts.inject_scenario import SCENARIOS, inject_scenario
from scripts.score_and_plot import compare_runs, render_report_html, score_csv
from scripts.stock_to_flat import convert_file, is_stock_csv
from sim.fault_sim import LOG_COLUMNS
from sim.learned_rules import RuleSet, load_csv_log, tiered_policy


def encoder_rule():
    return {
        "id": "encoder_half_rate_v1",
        "source_run": "baran-pi_half_rate_encoder",
        "window_s": 20,
        "when_all": [
            {"metric": "spool_duty_med", "op": ">", "value": 70.0},
            {"metric": "spool_err_med", "op": "<", "value": -3.0},
            {"metric": "d_ratio_med", "op": "<", "value": 0.85},
        ],
        "action": "hold_call",
        "reason": "Spool PWM high while encoder reads low and fiber is thin.",
    }


def make_temp_rig(pi=PI):
    tmp = Path(tempfile.mkdtemp(prefix="fred_si_"))
    db = str(tmp / "hub.sqlite")
    rig = Rig(db=db, pi=pi)
    return rig, tmp


def cleanup_rig(rig, tmp):
    rig.hub.core.close()
    rig.hub.db.close()
    shutil.rmtree(tmp, ignore_errors=True)


class RunLoggerAndStockConverter(unittest.TestCase):
    def test_running_core_logs_2hz_csv_and_summarizes(self):
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        start_running(rig)
        rig.run(10)
        # Stop machine -> run CSV is automatically archived/closed
        self.assertTrue(rig.hub.core.request(OP, PI, "stop")["ok"])
        rig.run(1)

        runs_dir = tmp / "runs"
        csvs = list(runs_dir.glob("*.csv"))
        self.assertEqual(len(csvs), 1)
        with open(csvs[0], newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            self.assertEqual(tuple(reader.fieldnames), core_bridge.RUN_CSV_COLUMNS)
            rows = list(reader)
        self.assertGreaterEqual(len(rows), 18)

        summaries = rig.hub.core.recent_run_summaries(max_runs=4)
        self.assertEqual(len(summaries), 1)
        s = summaries[0]
        self.assertEqual(s["pi"], PI)
        self.assertGreaterEqual(s["duration_s"], 8.0)
        self.assertIn("steady", s)
        self.assertIn("tail", s)
        self.assertIn("bad_mm", s)

    def test_stock_to_flat_converts_five_table_csv(self):
        tmp = Path(tempfile.mkdtemp(prefix="fred_stock_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        stock = tmp / "stock.csv"
        flat = tmp / "flat.csv"

        with open(stock, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["TEMPERATURE DATA"])
            w.writerow(["Timestamp (s)", "dt (s)", "Temperature (C)", "Temperature filtered (C)",
                        "Temperature setpoint (C)", "Temperature Duty Cycle %",
                        "Temperature Kp", "Temperature Ki", "Temperature Kd"])
            for i in range(60):
                t = 10.0 + i * 0.5
                w.writerow([f"{t:.3f}", "0.500", 95.1, 95.0, 95.0, 14.2, 1.0, 0.001, 0.05])
            w.writerow([])
            w.writerow(["EXTRUDER MOTOR DATA"])
            w.writerow(["Timestamp (s)", "Extruder RPM"])
            w.writerow(["10.000", 0.12])
            w.writerow(["25.000", 0.13])
            w.writerow([])
            w.writerow(["COOLING DATA"])
            w.writerow(["Timestamp (s)", "dt (s)", "Fan Duty Cycle %"])
            w.writerow(["10.000", "0.500", 35.0])
            w.writerow([])
            w.writerow(["DIAMETER DATA"])
            w.writerow(["Timestamp (s)", "dt (s)", "Diameter (mm)", "Diameter setpoint (mm)"])
            for i in range(60):
                t = 10.0 + i * 0.5
                d = 0.27 if t >= 25.0 else 0.35
                w.writerow([f"{t:.3f}", "0.500", d, 0.35])
            w.writerow([])
            w.writerow(["SPOOLER DATA"])
            w.writerow(["Timestamp (s)", "dt (s)", "Spooler RPM", "Spooler setpoint (RPM)",
                        "Spooler Duty Cycle %", "Spooler Kp", "Spooler Ki", "Spooler Kd"])
            for i in range(60):
                t = 10.0 + i * 0.5
                rpm = 15.0 if t >= 25.0 else 31.0
                duty = 82.0 if t >= 25.0 else 28.0
                w.writerow([f"{t:.3f}", "0.500", rpm, 31.0, duty, 1.0, 0.0, 0.0])

        self.assertTrue(is_stock_csv(stock))
        rows = convert_file(stock, flat)
        self.assertFalse(is_stock_csv(flat))
        self.assertEqual(len(rows), 60)
        self.assertAlmostEqual(rows[0]["t_s"], 0.0)
        self.assertAlmostEqual(rows[1]["t_s"], 0.5)
        with open(flat, newline="", encoding="utf-8") as fh:
            self.assertEqual(csv.DictReader(fh).fieldnames, LOG_COLUMNS)

        loaded = load_csv_log(flat)
        rs = RuleSet([encoder_rule()])
        hit = rs(loaded)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "hold_call")


class Tier2CopilotHook(unittest.TestCase):
    def test_learned_rules_persist_across_hub_restart(self):
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        res = rig.hub.core.add_learned_rule(encoder_rule())
        self.assertTrue(res["ok"], res)
        self.assertTrue((tmp / "learned_rules.json").is_file())

        rig.hub.core.close()
        rig.hub.db.close()
        hub2 = Hub(str(tmp / "hub.sqlite"), publish=rig.hub_publish, clock=rig.clock)
        self.addCleanup(hub2.db.close)
        self.addCleanup(hub2.core.close)
        rules = hub2.core.list_learned_rules()
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["id"], "encoder_half_rate_v1")

    def test_tier2_default_off_and_safety_stop_when_enabled(self):
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        self.assertFalse(rig.pi_view()["tier2_enabled"])
        self.assertFalse(rig.hub.core.set_tier2_enabled(VIEWER, PI, True)["ok"])
        self.assertTrue(rig.hub.core.set_tier2_enabled(OP, PI, True)["ok"])
        self.assertTrue(rig.pi_view()["tier2_enabled"])

        start_running(rig)
        rig.run(12)  # build >20 rows so SafetyCheck is active

        # Inject a thermistor open/short reading (0 C) -> SafetyCheck range rule stops immediately!
        t = rig.core.telemetry()
        t["temp_c"] = 0.0
        for _ in range(12):
            rig.clock.t += 0.5
            rig.core_publish("telemetry", dict(t, ts=rig.clock.t))

        self.assertEqual(rig.core.state, "idle")
        ev_kinds = [e["kind"] for e in rig.pi_view()["events"]]
        self.assertIn("tier2_stop", ev_kinds)
        self.assertIn("tier2_stop", [a["action"] for a in rig.hub.audit(20)])

    def test_tier2_heat_rule_stops_a_low_reading_thermistor(self):
        """The rule that needs memory (30 s): the hub hands SafetyCheck a copy of the log every second."""
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        self.assertTrue(rig.hub.core.set_tier2_enabled(OP, PI, True)["ok"])
        start_running(rig)
        t = rig.core.telemetry()
        for i in range(400):    # heater flat out for 200 s, the reading stays near 40 C
            rig.clock.t += 0.5
            rig.core_publish("telemetry", dict(t, ts=rig.clock.t, temp_c=40 + (i % 3) * 0.1, heater_pct=100.0))
            last = rig.pi_view()["tier2_last_action"]
            if last:
                break
        self.assertEqual((last["action"], last["source_tier"]), ("stop", "safety"))
        self.assertIn("safety/heat", last["detail"])

    def test_tier2_3_correction_cap_escalates_to_hold_call(self):
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        self.assertTrue(rig.hub.core.set_tier2_enabled(OP, PI, True)["ok"])
        rig.hub.core.set_tier2_policy(lambda rows: "fan_up")
        start_running(rig)

        # Advance past 4 cooldown intervals (fan_up wait = 30 s, step = +10%, start = 30%)
        for _ in range(260):  # 130 s at 2 Hz
            rig.clock.t += 0.5
            t = rig.core.telemetry()
            t["temp_c"] = 95.0
            t["heater_pct"] = 13.5
            t["spool_pct"] = 0.0
            t["spool_rpm"] = 0.0
            t["diameter_mm"] = 0.35 + (0.002 if int(rig.clock.t * 2) % 2 else -0.002)
            rig.core_publish("telemetry", t)

        # Start 30% -> 3 steps of +10% = 60%, then 4th step hits 3-correction cap -> hold_call!
        self.assertEqual(rig.pi_view()["desired"]["fan_pct"], 60.0)
        self.assertTrue(rig.pi_view()["tier2_held"])
        self.assertEqual(rig.pi_view()["tier2_last_action"]["action"], "hold_call")
        self.assertIn("3-correction cap", rig.pi_view()["tier2_last_action"]["detail"])

        # Verify actions & source_tier were written into the run CSV
        path = rig.hub.core.archive_run(PI)
        with open(path, newline="", encoding="utf-8") as fh:
            acts = [(r["action"], r["source_tier"]) for r in csv.DictReader(fh) if r["action"]]
        self.assertEqual(acts, [("fan_up", "tree"), ("fan_up", "tree"), ("fan_up", "tree"), ("hold_call", "tree")])

    def test_tier2_http_routes(self):
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        rig.hub.core.add_learned_rule(encoder_rule())
        (tmp / "roles.toml").write_text('default_role = "operator"\n')
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rig.hub, str(tmp / "roles.toml"), tmp, kiosk=False))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        with urllib.request.urlopen(base + "/api/core/rules") as r:
            rules = json.loads(r.read())["rules"]
        self.assertEqual([x["id"] for x in rules], ["encoder_half_rate_v1"])

        req = urllib.request.Request(
            base + "/api/core/tier2",
            json.dumps({"pi": PI, "enabled": True}).encode(),
            {"X-Fred": "1", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as r:
            res = json.loads(r.read())
        self.assertTrue(res["ok"])
        self.assertTrue(res["tier2_enabled"])


class Tier3SelfImprovingLoop(unittest.TestCase):
    def test_tier3_sees_runs_verifies_rules_blocks_false_alarms_and_applies_core_settings(self):
        rig, tmp = make_temp_rig(pi="baran-pi")
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)  # baran-pi is now in contact with fred-core!

        # Populate runs/ with 3 healthy runs + 1 half_rate_encoder incident
        inject_scenario("half_rate_encoder", tmp / "runs", pi="baran-pi", onset_s=120.0, duration_s=240.0, healthy_runs=3)

        bad_rule = {
            "id": "too_noisy_v1",
            "source_run": "baran-pi_half_rate_encoder",
            "window_s": 10,
            "when_all": [{"metric": "temp_c_med", "op": ">", "value": 50.0}],
            "action": "hold_call",
            "reason": "Overbroad rule that false-alarms on healthy runs.",
        }
        model_reply = answer(
            diagnosis="Spool encoder on baran-pi is reading half rate; PWM saturated high while fiber thinned.",
            scope="one",
            settings=[
                {"pi": "baran-pi", "name": "temperature_setpoint_c", "value": 102, "why": "Slight melt boost"},
                {"pi": "baran-pi", "name": "spool_pct", "value": 25, "why": "Lower open-loop pull"},
                {"pi": "baran-pi", "name": "spool_setpoint_rpm", "value": 28, "why": "Fallback calibration note"},
            ],
            rules=[encoder_rule(), bad_rule, {"id": "bad!", "when_all": [], "action": "stop", "reason": "bad"}],
            learning_note="Half-rate encoder shows spool_duty > 70% with spool_err < -3 rpm and thin fiber.",
        )
        model = FakeModel(model_reply)
        t3 = T.Tier3(rig.hub, model)
        rig.hub.tier3 = t3

        self.assertTrue(t3.start(OP, "Spool sounded fast on baran-pi", wait=True)["ok"])

        # Prompt must contain recent_runs with diameter/spool/bad_mm
        prompt_text = model.calls[0][-1]["content"]
        self.assertIn("recent_runs", prompt_text)
        self.assertIn("baran-pi_half_rate_encoder", prompt_text)
        self.assertIn("spool_duty", prompt_text)
        self.assertIn("bad_mm", prompt_text)

        run = t3.runs[-1]
        self.assertEqual(run["status"], "done")
        # Invalid rule rejected in check_answer
        self.assertEqual(len(run["rejected"]), 1)

        items_by_kind = {}
        for it in run["items"]:
            items_by_kind.setdefault(it["kind"], []).append(it)

        # Check auto-verified rules
        rule_items = {it["rule"]["id"]: it for it in items_by_kind["rule"]}
        good_it = rule_items["encoder_half_rate_v1"]
        noisy_it = rule_items["too_noisy_v1"]

        self.assertTrue(good_it["verification"]["passed"], good_it["verification"])
        self.assertEqual(good_it["verification"]["healthy_false_alarms"], 0)
        self.assertIn("PASS", good_it["verification"]["badge"])
        self.assertEqual(good_it["status"], "pending")

        # False-alarm rule is blocked / rejected!
        self.assertFalse(noisy_it["verification"]["passed"])
        self.assertGreater(noisy_it["verification"]["healthy_false_alarms"], 0)
        self.assertEqual(noisy_it["status"], "rejected")
        self.assertFalse(t3.decide(OP, run["id"], noisy_it["id"], True)["ok"])

        # Approving good rule persists to learned_rules.json AND records learning_note!
        r_rule = t3.decide(OP, run["id"], good_it["id"], True)
        self.assertTrue(r_rule["ok"], r_rule)
        self.assertEqual([r["id"] for r in rig.hub.core.list_learned_rules()], ["encoder_half_rate_v1"])
        notes = rig.hub.learn.payload(OP)["notes"]
        self.assertEqual(len(notes), 1)
        self.assertIn("Half-rate encoder", notes[0]["text"])

        # Approving settings updates fred-core desired setpoints for mapped keys, notes fallback for spool_setpoint_rpm
        set_items = {it["name"]: it for it in items_by_kind["setting"]}
        r_temp = t3.decide(OP, run["id"], set_items["temperature_setpoint_c"]["id"], True)
        self.assertTrue(r_temp["ok"], r_temp)
        self.assertEqual(rig.hub.core.desired["baran-pi"]["temp_c"], 102.0)
        self.assertEqual(rig.core.setpoints["temp_c"], 102.0)

        r_sp = t3.decide(OP, run["id"], set_items["spool_pct"]["id"], True)
        self.assertTrue(r_sp["ok"], r_sp)
        self.assertEqual(rig.hub.core.desired["baran-pi"]["spool_pct"], 25.0)

        r_rpm = t3.decide(OP, run["id"], set_items["spool_setpoint_rpm"]["id"], True)
        self.assertTrue(r_rpm["ok"], r_rpm)
        self.assertIn("calibration.yaml", r_rpm["note"])


class InjectorAndScoreReport(unittest.TestCase):
    def test_all_four_scenarios_and_unified_scoring_report(self):
        tmp = Path(tempfile.mkdtemp(prefix="fred_inj_"))
        self.addCleanup(shutil.rmtree, tmp, True)

        for scen in SCENARIOS:
            sdir = tmp / scen
            manifest = inject_scenario(scen, sdir, onset_s=120.0, duration_s=240.0, healthy_runs=2)
            self.assertTrue(Path(manifest["operator_note_path"]).is_file())
            self.assertGreaterEqual(len(manifest["files"]), 1)

        # Score Before vs. After (Rule Graduation) on half_rate_encoder
        inc_csv = tmp / "half_rate_encoder" / "baran-pi_half_rate_encoder.csv"
        rule = encoder_rule()
        rule_stop = dict(rule, action="stop")
        before_s, before_rows = score_csv(inc_csv, label="Run 1 (Before)")
        after_s, after_rows = score_csv(inc_csv, label="Run 2 (Graduated)", policy=tiered_policy([rule_stop]))

        self.assertEqual(before_s["data_origin"], "SIMULATED / OVERLAID")
        self.assertGreater(before_s["bad_mm"], 100.0)
        self.assertIsNone(before_s["time_to_detect_s"])

        self.assertIsNotNone(after_s["time_to_detect_s"])
        self.assertLessEqual(after_s["time_to_detect_s"], 25.0)
        self.assertEqual(after_s["false_alarms"], 0)
        self.assertLess(after_s["bad_mm"], before_s["bad_mm"])

        cmp = compare_runs(before_s, after_s)
        self.assertGreater(cmp["bad_mm_saved"], 100.0)

        # Render self-contained dark Jarvis HTML report
        html_doc = render_report_html(before_s, after_s, before_rows, after_rows, rule=rule_stop)
        self.assertIn("<svg ", html_doc)
        self.assertIn("SIMULATED / OVERLAID", html_doc)
        self.assertIn("#04090b", html_doc)
        self.assertNotIn("http://", html_doc)
        self.assertNotIn("https://", html_doc)

        # Verify PHYSICAL labeling works through exact same code path
        phys_s, _ = score_csv(inc_csv, data_origin="PHYSICAL", label="Physical Run")
        self.assertEqual(phys_s["data_origin"], "PHYSICAL")
        phys_html = render_report_html(phys_s, phys_s, before_rows, before_rows)
        self.assertIn("DATA: PHYSICAL", phys_html)




class TestStreamingTraceRulesAndParty(unittest.TestCase):
    def test_split_stream_and_live_trace(self):
        from fleet.hub.tier3 import Tier3, split_stream

        # Partial and complete <think> separation
        th, out = split_stream("<think>Checking fan vs heater duty")
        self.assertIn("Checking fan", th)
        self.assertEqual(out, "")
        th2, out2 = split_stream("<think>Fan drift detected.</think>{\"diagnosis\": \"ok\"}")
        self.assertEqual(th2, "Fan drift detected.")
        self.assertTrue(out2.startswith("{"))

        tmp = Path(tempfile.mkdtemp(prefix="fred_t3_stream_"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        t = [1000.0]
        hub = Hub(str(tmp / "hub.db"), clock=lambda: t[0])
        self.addCleanup(hub.db.close)

        class FakeStreamModel:
            base = "http://mock-cluster:9999/v1"
            def health(self): return True
            def stream(self, messages, on_token=None, think=False):
                chunks = [
                    "<think>Comparing baran-pi ",
                    "to healthy fleet baseline.</think>",
                    json.dumps({
                        "diagnosis": "Half-rate encoder slip on baran-pi.",
                        "scope": "one",
                        "actions": [],
                        "settings": [],
                        "rules": [encoder_rule()],
                    }),
                ]
                for c in chunks:
                    t[0] += 0.5
                    if on_token:
                        on_token(c)
                return "".join(chunks)

        t3 = Tier3(hub, FakeStreamModel(), clock=lambda: t[0])
        res = t3.start({"user": "Hung", "login": "hung", "role": "admin"}, note="check baran", wait=True)
        self.assertTrue(res["ok"])
        v = t3.view({"user": "Hung", "role": "admin"})
        latest = v["latest"]
        self.assertEqual(latest["status"], "done")
        self.assertIn("Comparing baran-pi", latest["stream_thought"])
        self.assertIn("Half-rate encoder", latest["stream_output"])
        self.assertGreater(latest["tokens_out"], 0)
        self.assertGreater(latest["tok_per_s"], 0)
        tools = [s["tool"] for s in latest["trace"]]
        self.assertEqual(tools, [
            "gather_fleet_telemetry", "read_run_logs", "cluster_infer",
            "validate_proposals", "replay_verify_rules",
        ])

    def test_remove_learned_rule_and_party_voice_safety(self):
        from fleet.voice import grammar

        # Voice grammar parses party_on and party_off without triggering stop_all!
        self.assertEqual(grammar.parse("party mode").intent.action, "party_on")
        self.assertEqual(grammar.parse("disco mode").intent.action, "party_on")
        self.assertEqual(grammar.parse("stop party mode").intent.action, "party_off")
        self.assertEqual(grammar.parse("back to work").intent.action, "party_off")
        # Bare stop MUST still trigger stop_all
        self.assertEqual(grammar.parse("stop").intent.action, "stop_all")
        self.assertEqual(grammar.parse("stop all").intent.action, "stop_all")

        tmp = Path(tempfile.mkdtemp(prefix="fred_party_"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        hub = Hub(str(tmp / "hub.db"), clock=lambda: 2000.0)
        self.addCleanup(hub.db.close)

        # Add & remove learned rule with RBAC check
        add = hub.core.add_learned_rule(encoder_rule())
        self.assertTrue(add["ok"])
        self.assertEqual(len(hub.core.view()["learned_rules"]), 1)
        denied = hub.core.remove_learned_rule({"user": "v", "role": "viewer"}, encoder_rule()["id"])
        self.assertFalse(denied["ok"])
        removed = hub.core.remove_learned_rule({"user": "Hung", "role": "admin"}, encoder_rule()["id"])
        self.assertTrue(removed["ok"])
        self.assertEqual(hub.core.view()["learned_rules_count"], 0)

        # Voice toggles party mode on/off, and stop_all auto-clears it
        me = {"user": "Hung", "login": "hung", "role": "admin"}
        r_on = hub.voice.say(me, "party mode", "text")
        self.assertTrue(r_on["ok"])
        self.assertTrue(hub.view(me)["party"])
        r_off = hub.voice.say(me, "stop party mode", "text")
        self.assertTrue(r_off["ok"])
        self.assertFalse(hub.view(me)["party"])

        hub.set_party(True)
        self.assertTrue(hub.party_mode)
        hub.act = lambda *a, **kw: {"ok": True}
        hub.stop_all(me)
        self.assertFalse(hub.party_mode)

    def test_tier2_rule_exception_fails_closed_without_breaking_csv(self):
        """A crashing Tier 2 policy/rule must fail closed (hold_call) and never abort telemetry or CSV logging."""
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        self.assertTrue(rig.hub.core.set_tier2_enabled(OP, PI, True)["ok"])

        calls = {"n": 0}

        def broken_policy(rows):
            calls["n"] += 1
            raise RuntimeError("broken rule math")

        rig.hub.core.set_tier2_policy(broken_policy)
        start_running(rig)

        # Advance 4 ticks (2 s): tick with Tier 2 eval throws once, fails closed to hold_call,
        # CSV continues logging, and subsequent ticks do not re-invoke broken_policy while held.
        for _ in range(4):
            rig.clock.t += 0.5
            t = rig.core.telemetry()
            t["temp_c"] = 95.0
            t["heater_pct"] = 13.5
            t["diameter_mm"] = 0.35
            rig.core_publish("telemetry", t)

        self.assertEqual(calls["n"], 1)
        pv = rig.pi_view()
        self.assertTrue(pv["tier2_held"])
        self.assertEqual(pv["tier2_last_action"]["action"], "hold_call")
        self.assertEqual(pv["tier2_last_action"]["source_tier"], "error")
        self.assertIn("RuntimeError", pv["tier2_last_action"]["detail"])
        self.assertIn("tier2_call", [e["kind"] for e in pv["events"]])
        self.assertIn("tier2_call", [a["action"] for a in rig.hub.audit(20)])

        # CSV logging kept working through and after the exception
        path = rig.hub.core.archive_run(PI)
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertGreaterEqual(len(rows), 4)
        acts = [(r["action"], r["source_tier"]) for r in rows if r["action"]]
        self.assertEqual(acts, [("hold_call", "error")])

        # SafetyCheck still overrides hold_call even after a policy crash (and clears party_mode)
        rig.hub.set_party(True)
        self.assertTrue(rig.hub.party_mode)
        rig.run(12)  # refill run_rows after archive_run so SafetyCheck window is populated
        t = rig.core.telemetry()
        t["temp_c"] = 0.0
        for _ in range(12):
            rig.clock.t += 0.5
            rig.core_publish("telemetry", dict(t, ts=rig.clock.t))
        self.assertEqual(rig.core.state, "idle")
        self.assertFalse(rig.hub.party_mode)

    def test_safety_check_exception_fails_closed_to_stop_without_flooding(self):
        """If SafetyCheck itself raises, Tier 2 fails closed to stop (not hold) and deduplicates repeated errors."""
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)
        self.assertTrue(rig.hub.core.set_tier2_enabled(OP, PI, True)["ok"])
        start_running(rig)
        rig.hub.set_party(True)

        # Replace SafetyCheck with one that always raises
        rig.hub.core.pis[PI]["safety"] = lambda rows: (_ for _ in ()).throw(ValueError("bad telemetry"))

        # First running tick triggers immediate fail-closed stop; simulate lingering "running" telemetry
        # over several more seconds to prove events & audit are not flooded with duplicate tier2_stop rows.
        running_t = dict(rig.core.telemetry(), state="running", temp_c=95.0, heater_pct=13.5, diameter_mm=0.35)
        for _ in range(8):  # 4 s at 2 Hz
            rig.clock.t += 0.5
            rig.core_publish("telemetry", dict(running_t, ts=rig.clock.t))

        self.assertEqual(rig.core.state, "idle")
        self.assertFalse(rig.hub.party_mode)
        pv = rig.pi_view()
        self.assertTrue(pv["tier2_held"])
        self.assertEqual(pv["tier2_last_action"]["action"], "stop")
        self.assertEqual(pv["tier2_last_action"]["source_tier"], "error")
        self.assertIn("ValueError", pv["tier2_last_action"]["detail"])
        self.assertEqual([e["kind"] for e in pv["events"]].count("tier2_stop"), 1)
        self.assertEqual([a["action"] for a in rig.hub.audit(30)].count("tier2_stop"), 1)

        # CSV logging still recorded all 8 ticks despite the safety exception
        path = rig.hub.core.archive_run(PI)
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertGreaterEqual(len(rows), 8)
        acts = [(r["action"], r["source_tier"]) for r in rows if r["action"]]
        self.assertEqual(acts, [("stop", "error")])

    def test_party_http_rbac_and_single_pi_stop_clears_party(self):
        """Viewers may not start Party Mode (HTTP or voice), may turn it off, and single-Pi stop clears it."""
        rig, tmp = make_temp_rig()
        self.addCleanup(cleanup_rig, rig, tmp)
        rig.run(1)

        (tmp / "roles.toml").write_text(
            'default_role = "viewer"\n[people."op@example.com"]\nname = "Op"\nrole = "operator"\n'
        )
        srv_site = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rig.hub, str(tmp / "roles.toml"), tmp, kiosk=False))
        srv_kiosk = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(rig.hub, str(tmp / "roles.toml"), tmp, kiosk=True))
        for s in (srv_site, srv_kiosk):
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)
        site_base = f"http://127.0.0.1:{srv_site.server_address[1]}"
        kiosk_base = f"http://127.0.0.1:{srv_kiosk.server_address[1]}"

        def post_party(base, payload, headers=None):
            h = {"X-Fred": "1", "Content-Type": "application/json", **(headers or {})}
            req = urllib.request.Request(base + "/api/party", json.dumps(payload).encode(), h)
            try:
                with urllib.request.urlopen(req) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.loads(e.read())

        # Viewer refused on HTTP start (403) and on voice start
        code, body = post_party(site_base, {"on": True})
        self.assertEqual(code, 403)
        self.assertFalse(body["ok"])
        self.assertFalse(rig.hub.party_mode)

        viewer = {"user": "Guest", "login": "guest", "role": "viewer"}
        v_resp = rig.hub.voice.say(viewer, "party mode", "text")
        self.assertEqual(v_resp["turn"]["state"], "refused")
        self.assertFalse(rig.hub.party_mode)

        # Operator allowed on site; kiosk allowed on kiosk port
        code, body = post_party(site_base, {"on": True}, {"Tailscale-User-Login": "op@example.com"})
        self.assertEqual(code, 200)
        self.assertTrue(body["party"])
        self.assertTrue(rig.hub.party_mode)

        # Viewer can turn party OFF (always safe)
        code, body = post_party(site_base, {"on": False})
        self.assertEqual(code, 200)
        self.assertFalse(body["party"])
        self.assertFalse(rig.hub.party_mode)

        # Kiosk can turn party ON
        code, body = post_party(kiosk_base, {"on": True})
        self.assertEqual(code, 200)
        self.assertTrue(rig.hub.party_mode)

        # Single-Pi Hub.act(..., "stop") clears party_mode immediately
        def reply_agent(topic, payload):
            if topic.endswith("/cmd"):
                cmd = json.loads(payload)
                rig.hub.on_mqtt(
                    f"fred/{PI}/reply",
                    json.dumps({"id": cmd["id"], "ok": True, "note": "stopped"}).encode(),
                )

        rig.hub.publish = reply_agent
        r_stop = rig.hub.act(OP, PI, "stop")
        self.assertTrue(r_stop["ok"])
        self.assertFalse(rig.hub.party_mode)

        # CoreBridge.request(..., "stop") also clears party_mode
        rig.hub.set_party(True)
        self.assertTrue(rig.hub.party_mode)
        r_cstop = rig.hub.core.request(OP, PI, "stop")
        self.assertTrue(r_cstop["ok"])
        self.assertFalse(rig.hub.party_mode)


if __name__ == "__main__":
    unittest.main()

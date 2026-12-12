"""The chat model's read-only tools (fleet/hub/chat_tools.py): parsing a tool call, running one as the asking person,
the loop's limits, and that nothing in the list can change a machine."""
from __future__ import annotations

import json
import unittest

from fleet import common as C
from fleet.hub import chat_tools as CT
from fleet.tests.test_fleet import OP, VIEWER, wire


class StubHub:
    """hub.act / hub.history as the chat tools use them; records every call."""

    def __init__(self):
        self.acts = []
        self.log_data = b"t,diam\n" + b"".join(f"{i},{0.30 + i / 1000}\n".encode() for i in range(100))

    def act(self, me, pi, action, args=None, want_file=False):
        self.acts.append((me["role"], pi, action, args))
        if me["role"] not in C.ACTIONS[action].roles:
            return {"ok": False, "error": f"Your role ({me['role']}) may not do that."}
        if action == "list_logs":
            return {"ok": True, "files": [{"name": "srv/old.csv", "bytes": 10, "mtime": 1},
                                          {"name": "srv/new.csv", "bytes": 99, "mtime": 5}]}
        return {"ok": True, "data": self.log_data if want_file else None}

    def history(self, pi, minutes):
        return [[1000 + 60 * i, 150 + i, 50 + i, 1] for i in range(30)]


def scripted(*replies):
    """A model that says these things in turn; .seen holds what it was shown each time."""
    seen, it = [], iter(replies)

    def ask(messages):
        seen.append(list(messages))
        return next(it)
    ask.seen = seen
    return ask


class Parsing(unittest.TestCase):
    def test_a_whole_reply_that_is_a_call(self):
        self.assertEqual(CT.parse_call('{"tool": "list_logs", "args": {"pi": "hung-pi"}}'), ("list_logs", {"pi": "hung-pi"}))
        self.assertEqual(CT.parse_call('```json\n{"tool":"fleet"}\n```'), ("fleet", {}))

    def test_several_calls_in_one_reply(self):      # the 4B asks for all four machines at once (9 Dec, real model)
        text = "\n".join(f'{{"tool": "list_logs", "args": {{"pi": "{p}"}}}}' for p in ("hung-pi", "isaac-pi", "baran-pi", "yoon-pi"))
        self.assertEqual([a["pi"] for _, a in CT.parse_calls(text)], ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi"])
        self.assertEqual(CT.parse_call(text), ("list_logs", {"pi": "hung-pi"}))
        self.assertEqual(CT.parse_calls('{"tool": "fleet"}, {"tool": "fleet"}'), [("fleet", {}), ("fleet", {})])
        self.assertEqual(CT.parse_calls('{"tool": "fleet"} and then some words'), [])     # words after a call: an answer
        self.assertEqual(len(CT.parse_calls('{"tool": "fleet"}' * 9)), CT.MAX_CALLS)

    def test_prose_is_never_a_call(self):
        for text in ("It reads 21 C.", 'I will use {"tool": "fleet"}', "{not json}", '{"answer": "x"}', ""):
            self.assertIsNone(CT.parse_call(text), text)


class Tools(unittest.TestCase):
    def test_list_and_read_a_log_as_an_operator(self):
        hub = StubHub()
        out = CT.run_tool(hub, OP, "list_logs", {"pi": "hung-pi"})
        self.assertLess(out.index("new.csv"), out.index("old.csv"))            # newest first
        out = CT.run_tool(hub, OP, "read_log", {"pi": "hung-pi", "name": "srv/new.csv", "tail": 5})
        self.assertIn("100 rows, last 5", out)
        self.assertIn("99,0.399", out)
        self.assertNotIn("90,0.39", out)
        self.assertEqual([a[2] for a in hub.acts], ["list_logs", "get_log"])

    def test_a_viewer_is_refused_by_the_hub_not_by_the_model(self):
        out = CT.run_tool(StubHub(), VIEWER, "list_logs", {"pi": "hung-pi"})
        self.assertIn("may not", out)

    def test_bad_input_and_unknown_tools_say_so(self):
        hub = StubHub()
        self.assertIn("Give pi", CT.run_tool(hub, OP, "list_logs", {"pi": "rm -rf"}))
        self.assertIn("Give pi", CT.run_tool(hub, OP, "read_log", {"pi": "hung-pi"}))
        self.assertIn("No tool called", CT.run_tool(hub, OP, "ssh", {"pi": "hung-pi", "cmd": "reboot"}))
        self.assertEqual(hub.acts, [])

    def test_tail_and_result_size_are_capped(self):
        hub = StubHub()
        hub.log_data = b"t,x\n" + b"".join(b"%d,%s\n" % (i, b"y" * 300) for i in range(500))
        out = CT.run_tool(hub, OP, "read_log", {"pi": "isaac-pi", "name": "srv/a.csv", "tail": 9999})
        self.assertLessEqual(len(out), CT.MAX_RESULT)

    def test_history_summary(self):
        out = json.loads(CT.run_tool(StubHub(), OP, "history", {"pi": "isaac-pi", "minutes": 30}))
        self.assertEqual((out["samples"], out["extruder_temp_c"]), (30, {"min": 150, "max": 179}))

    def test_nothing_in_the_list_can_change_a_machine(self):
        self.assertEqual(set(CT.TOOLS), {"fleet", "history", "list_logs", "read_log"})
        hub = StubHub()
        for name in CT.TOOLS:
            CT.run_tool(hub, OP, name, {"pi": "hung-pi", "name": "srv/new.csv"})
        self.assertTrue({a[2] for a in hub.acts} <= {"list_logs", "get_log"})

    def test_the_fleet_tool_on_a_real_hub(self):
        hub, agent, hw = wire()
        self.assertIn("machines", json.loads(CT.run_tool(hub, OP, "fleet", {})))

    def test_the_fleet_result_stays_short_when_core_gives_its_settings(self):
        """9 Dec: gather() gives each machine's core as a dict with every setting; pasting it whole made the 4B's
        second round run past its time limit."""
        import unittest.mock as mock
        from fleet.hub import tier3
        big = {"machines": {f"{n}-pi": {"status": "online", "app_running": False, "extruder_temp_c": 24.1, "cpu_temp_c": 60.2,
                                         "core": {"state": "idle", "desired": {f"k{i}": i for i in range(40)}}}
                            for n in ("hung", "isaac", "baran", "yoon")}, "recent_runs": [], "recent_events": []}
        with mock.patch.object(tier3, "gather", return_value=big):
            out = CT.run_tool(None, OP, "fleet", {})
        self.assertIn("core idle", out)
        self.assertLess(len(out), 600)


class Loop(unittest.TestCase):
    def test_a_lookup_then_an_answer(self):
        hub = StubHub()
        ask = scripted('{"tool": "list_logs", "args": {"pi": "hung-pi"}}', "Two logs; the newest is new.csv.")
        text, used = CT.converse(hub, OP, ask, [{"role": "user", "content": "what logs does hung-pi have"}])
        self.assertEqual((text, used), ("Two logs; the newest is new.csv.", ["list_logs hung-pi"]))
        self.assertIn("Result of list_logs", ask.seen[1][-1]["content"])
        self.assertIn("new.csv", ask.seen[1][-1]["content"])

    def test_one_reply_with_a_call_for_each_machine(self):
        hub = StubHub()
        four = "\n".join(f'{{"tool": "list_logs", "args": {{"pi": "{p}"}}}}' for p in C.FRED_MACHINES)
        ask = scripted(four, "Each machine has two logs.")
        text, used = CT.converse(hub, OP, ask, [{"role": "user", "content": "list the most recent logged sessions"}])
        self.assertEqual(text, "Each machine has two logs.")
        self.assertEqual(used, [f"list_logs {p}" for p in C.FRED_MACHINES])
        shown = ask.seen[1][-1]["content"]
        self.assertEqual(shown.count("Result of list_logs"), len(C.FRED_MACHINES))
        self.assertEqual(len(hub.acts), len(C.FRED_MACHINES))

    def test_a_plain_answer_uses_no_tool(self):
        ask = scripted("A FrED draws fibre.")
        self.assertEqual(CT.converse(StubHub(), OP, ask, []), ("A FrED draws fibre.", []))

    def test_a_model_that_keeps_asking_is_stopped(self):
        hub = StubHub()
        ask = scripted(*['{"tool": "fleet"}'] * 10)
        text, used = CT.converse(hub, OP, ask, [])
        self.assertEqual(len(used), CT.MAX_ROUNDS)
        self.assertEqual(len(ask.seen), CT.MAX_ROUNDS + 1)


if __name__ == "__main__":
    unittest.main()

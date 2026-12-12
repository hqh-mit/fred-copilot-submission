"""Qwen3.5 prompt format (<function=...><parameter=...> tool calls), with the same fake dllama-api upstream."""
import json
import unittest

from llm.adapter.tool_adapter import ReplyParser
from llm.adapter.tests.test_tool_adapter import BASH_TOOL, WRITE_TOOL, AdapterCase

READ_TOOL = {"type": "function", "function": {
    "name": "read", "description": "Read a file",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "number"},
                                                    "limit": {"type": "number"}}, "required": ["path"]}}}
TOOLS = (WRITE_TOOL, BASH_TOOL, READ_TOOL)
WRITE_CALL = ("<tool_call>\n<function=write>\n<parameter=path>\nhello.txt\n</parameter>\n"
              "<parameter=content>\nFrED\nline 2\n</parameter>\n</function>\n</tool_call>")


class Qwen35Test(AdapterCase):
    MODEL_ID = "dllama_model_qwen35_9b_q40.m"           # auto-detected from /v1/models

    def test_system_prompt_puts_tools_first_and_has_no_no_think(self):
        self.up.replies.append(["Hi."])
        self.collect(self.post([{"role": "system", "content": "  You are pi.\n"}, {"role": "user", "content": "hi "}],
                               tools=TOOLS))
        sent = self.up.requests[0]
        self.assertNotIn("tools", sent)
        system = sent["messages"][0]["content"]
        self.assertTrue(system.startswith("# Tools\n\nYou have access to the following functions:\n\n<tools>\n"
                                          '{"type": "function", "function": {"name": "write"'))
        self.assertIn("\n</tools>\n\nIf you choose to call a function ONLY reply in the following format", system)
        self.assertTrue(system.endswith("</IMPORTANT>\n\nYou are pi."))
        self.assertNotIn("/no_think", system)
        self.assertEqual(sent["messages"][1], {"role": "user", "content": "hi"})

    def test_single_call_split_across_pieces_with_typed_values(self):
        reply = ("I'll read it.\n\n<tool_call>\n<function=read>\n<parameter=path>\nnotes.txt\n</parameter>\n"
                 "<parameter=limit>\n20\n</parameter>\n</function>\n</tool_call>")
        self.up.replies.append([reply[i:i + 7] for i in range(0, len(reply), 7)])
        content, calls, finish = self.collect(self.post([{"role": "user", "content": "read notes"}], tools=TOOLS))
        self.assertEqual((content, finish), ("I'll read it.\n\n", "tool_calls"))
        self.assertEqual(calls[0]["name"], "read")
        self.assertEqual(json.loads(calls[0]["arguments"]), {"path": "notes.txt", "limit": 20})

    def test_two_calls_and_multiline_string(self):
        self.up.replies.append([WRITE_CALL + "\n<tool_call>\n<function=bash>\n<parameter=command>\nls -la\n"
                                "</parameter>\n</function>\n</tool_call>"])
        content, calls, finish = self.collect(self.post([{"role": "user", "content": "go"}], tools=TOOLS))
        self.assertEqual((content, finish), ("", "tool_calls"))
        self.assertEqual([c["name"] for c in calls], ["write", "bash"])
        self.assertEqual(json.loads(calls[0]["arguments"]), {"path": "hello.txt", "content": "FrED\nline 2"})
        self.assertEqual(json.loads(calls[1]["arguments"]), {"command": "ls -la"})

    def test_malformed_call_falls_back_to_text(self):
        bad = "<tool_call>\n<function=write>\n<parameter=path>\nhello.txt\n</function>\n</tool_call>"
        self.up.replies.append([bad])
        content, calls, finish = self.collect(self.post([{"role": "user", "content": "go"}], tools=TOOLS))
        self.assertEqual((content, calls, finish), (bad, [], "stop"))

    def test_history_renders_like_the_template_and_stays_byte_identical(self):
        # Turn 1 answer comes from the client only (not from this adapter): rendered the way the template does.
        history = [{"role": "system", "content": "You are pi."}, {"role": "user", "content": "make it"},
                   {"role": "assistant", "content": "Ok.", "tool_calls": [
                       {"id": "a", "type": "function", "function": {
                           "name": "read", "arguments": '{"path":"x","offset":3,"limit":[1,2]}'}},
                       {"id": "b", "type": "function", "function": {"name": "bash", "arguments": '{"command":"ls"}'}}]},
                   {"role": "tool", "tool_call_id": "a", "content": " text \n"},
                   {"role": "tool", "tool_call_id": "b", "content": "hello.txt\n"}]
        self.up.replies += [[WRITE_CALL], ["Done."]]
        content, calls, _ = self.collect(self.post(history, tools=TOOLS))
        r0 = self.up.requests[0]["messages"]
        self.assertEqual(r0[2]["content"],
                         "Ok.\n\n<tool_call>\n<function=read>\n<parameter=path>\nx\n</parameter>\n<parameter=offset>\n3"
                         "\n</parameter>\n<parameter=limit>\n[1, 2]\n</parameter>\n</function>\n</tool_call>\n"
                         "<tool_call>\n<function=bash>\n<parameter=command>\nls\n</parameter>\n</function>\n</tool_call>")
        self.assertEqual(r0[3], {"role": "user", "content": "<tool_response>\ntext\n</tool_response>\n"
                                                            "<tool_response>\nhello.txt\n</tool_response>"})
        history += [{"role": "assistant", "content": content or None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {
                "name": c["name"], "arguments": json.dumps(json.loads(c["arguments"]), separators=(",", ":"))}}
            for c in calls]}, {"role": "tool", "tool_call_id": calls[0]["id"], "content": "ok"}]
        self.collect(self.post(history, tools=TOOLS))
        r1 = self.up.requests[1]["messages"]
        self.assertEqual(r1[:len(r0)], r0)
        self.assertEqual(r1[len(r0)], {"role": "assistant", "content": WRITE_CALL})


class Qwen35ForcedFormatTest(AdapterCase):
    FORMAT = "qwen35"                                     # upstream name says nothing; the flag decides

    def test_flag_overrides_auto_detection(self):
        self.up.replies.append(["Hi."])
        self.collect(self.post([{"role": "user", "content": "hi"}], tools=TOOLS))
        self.assertTrue(self.up.requests[0]["messages"][0]["content"].startswith("# Tools\n\nYou have access"))


class Qwen35ParserTest(unittest.TestCase):
    def test_boolean_and_unknown_tool(self):
        p = ReplyParser()
        p.feed("<tool_call>\n<function=x>\n<parameter=flag>\nTrue\n</parameter>\n<parameter=n>\n5\n</parameter>\n"
               "</function>\n</tool_call>")
        # a parameter missing from the schema stays text, as in Qwen's own parser
        self.assertEqual(p.finish({"x": {"flag": "boolean"}}), ([], [("x", {"flag": True, "n": "5"})]))


if __name__ == "__main__":
    unittest.main()

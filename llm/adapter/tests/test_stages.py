"""Opening stages (one system message per part of pi's prompt), the per-request thinking switch, and the request log.
Same fake dllama-api upstream as test_tool_adapter; no model is used."""
import json
import os
import tempfile
import unittest
import urllib.request

from llm.adapter.tool_adapter import ReplyParser, split_stages, split_volatile, wants_think
from llm.adapter.tests.test_tool_adapter import BASH_TOOL, WRITE_TOOL, AdapterCase

# A system prompt laid out the way pi 0.73.1 builds it (see the brief / README "Opening stages").
BASE = ("You are an expert coding assistant operating inside pi.\n\nAvailable tools:\n- read: Read file contents\n"
        "- bash: Run commands\n\nGuidelines:\n- Be concise in your responses")
GLOBAL_FILE = ("/home/x/.pi/agent/AGENTS.md",
               "# Global rules\n\nAlways explain.\n\n## Style\n\nUse plain words.")   # its own "## " heading
PROJECT_FILE = ("/home/x/run1/AGENTS.md", "Project rules: run the tests.")
SKILLS = ("\n\nThe following skills provide specialized instructions for specific tasks.\n"
          "Use the read tool to load a skill's file when the task matches its description.\n\n<available_skills>\n"
          "  <skill>\n    <name>plot</name>\n    <description>Make plots</description>\n"
          "    <location>/home/x/.pi/skills/plot/SKILL.md</location>\n  </skill>\n</available_skills>")
CONTEXT_HEAD = "\n\n# Project Context\n\nProject-specific instructions and guidelines:\n\n"


def pi_prompt(files=(), skills=False, date="2026-12-04", cwd="/home/x/run1"):
    text = BASE
    if files:
        text += CONTEXT_HEAD + "".join("## %s\n\n%s\n\n" % f for f in files)
    if skills:
        text += SKILLS
    return text + "\nCurrent date: %s\nCurrent working directory: %s" % (date, cwd)


class SplitStagesTest(unittest.TestCase):
    def stages(self, prompt):
        stable, volatile = split_volatile(prompt)
        self.assertTrue(volatile.startswith("Current date:"))
        return stable, split_stages(stable)

    def test_base_only(self):
        stable, stages = self.stages(pi_prompt())
        self.assertEqual(stages, [BASE])

    def test_base_and_two_context_files(self):
        stable, stages = self.stages(pi_prompt([GLOBAL_FILE, PROJECT_FILE]))
        self.assertEqual(stages, [
            BASE,
            "# Project Context\n\nProject-specific instructions and guidelines:\n\n## /home/x/.pi/agent/AGENTS.md\n\n"
            + GLOBAL_FILE[1],                           # the file's own "## Style" heading did not split it
            "## /home/x/run1/AGENTS.md\n\n" + PROJECT_FILE[1]])
        self.assertEqual("\n\n".join(stages), stable)   # only the blank lines at each cut are gone

    def test_base_context_and_skills(self):
        stable, stages = self.stages(pi_prompt([GLOBAL_FILE, PROJECT_FILE], skills=True))
        self.assertEqual(len(stages), 4)
        self.assertEqual(stages[3], SKILLS.lstrip("\n"))
        self.assertEqual("\n\n".join(stages), stable.replace("\n\n\n\n", "\n\n"))

    def test_skills_without_context(self):
        stable, stages = self.stages(pi_prompt(skills=True))
        self.assertEqual(stages, [BASE, SKILLS.lstrip("\n")])

    def test_text_without_markers_is_one_stage(self):
        self.assertEqual(split_stages("You are a helper.\n\n## Notes\n\nnone"), ["You are a helper.\n\n## Notes\n\nnone"])
        self.assertEqual(split_stages(""), [])


class StagesQwen3Test(AdapterCase):
    """Qwen3 format: the tool list (and /no_think) go at the end of the base stage."""

    def send(self, prompt, extra=None):
        self.up.replies.append(["ok"])
        body = {"model": "m", "stream": True, "tools": [WRITE_TOOL, BASH_TOOL],
                "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": "hi"}]}
        body.update(extra or {})
        req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
        return self.up.requests[-1]

    def test_stages_sent_as_consecutive_system_messages(self):
        sent = self.send(pi_prompt([GLOBAL_FILE, PROJECT_FILE], skills=True))
        msgs = sent["messages"]
        self.assertEqual([m["role"] for m in msgs], ["system"] * 5 + ["user"])
        self.assertTrue(msgs[0]["content"].startswith(BASE + "\n\n# Tools\n"))
        self.assertTrue(msgs[0]["content"].endswith("</tool_call>\n\n/no_think"))
        self.assertTrue(msgs[1]["content"].startswith("# Project Context\n"))
        self.assertTrue(msgs[2]["content"].startswith("## /home/x/run1/AGENTS.md"))
        self.assertTrue(msgs[3]["content"].startswith("The following skills"))
        self.assertTrue(msgs[4]["content"].startswith("Current date: "))      # per-run lines stay out of the stages
        self.assertEqual(sent["fred_prefix_messages"], [1, 2, 3, 4])

    def test_base_only_keeps_the_plain_int(self):
        sent = self.send(pi_prompt())
        self.assertEqual(sent["fred_prefix_messages"], 1)
        self.assertEqual(len(sent["messages"]), 3)

    def test_stages_identical_across_runs_with_other_date_and_folder(self):
        a = self.send(pi_prompt([GLOBAL_FILE, PROJECT_FILE], True, "2026-12-04", "/home/x/run1"))["messages"]
        b = self.send(pi_prompt([GLOBAL_FILE, PROJECT_FILE], True, "2026-12-09", "/tmp/elsewhere"))["messages"]
        self.assertEqual(json.dumps(a[:4]).encode(), json.dumps(b[:4]).encode())   # byte-identical opening
        self.assertNotEqual(a[4], b[4])
        # Another project: base and the global file stay shared, only the project stage differs.
        c = self.send(pi_prompt([GLOBAL_FILE, ("/home/x/other/AGENTS.md", "Other rules.")], True))["messages"]
        self.assertEqual(c[:2], a[:2])
        self.assertNotEqual(c[2], a[2])

    def test_no_prefix_field_when_switched_off(self):
        self.server.RequestHandlerClass.adapter.prefix_cache = False
        self.assertNotIn("fred_prefix_messages", self.send(pi_prompt([GLOBAL_FILE])))


class StagesQwen35Test(StagesQwen3Test):
    """Qwen3.5 format: the tool list comes first, then the base text, all in the base stage."""
    MODEL_ID = "dllama_model_qwen35_4b_q40.m"

    def test_stages_sent_as_consecutive_system_messages(self):
        sent = self.send(pi_prompt([GLOBAL_FILE, PROJECT_FILE], skills=True))
        msgs = sent["messages"]
        self.assertEqual([m["role"] for m in msgs], ["system"] * 5 + ["user"])
        self.assertTrue(msgs[0]["content"].startswith("# Tools\n\nYou have access to the following functions:"))
        self.assertTrue(msgs[0]["content"].endswith("</IMPORTANT>\n\n" + BASE))
        self.assertNotIn("/no_think", json.dumps(msgs))
        self.assertEqual(msgs[2]["content"], "## /home/x/run1/AGENTS.md\n\n" + PROJECT_FILE[1])
        self.assertEqual(msgs[3]["content"], SKILLS.lstrip("\n"))
        self.assertEqual(sent["fred_prefix_messages"], [1, 2, 3, 4])


class ThinkSwitchTest(AdapterCase):
    MODEL_ID = "dllama_model_qwen35_4b_q40.m"

    def test_reasoning_effort_mapping(self):
        for body, want in [({}, False), ({"reasoning_effort": "none"}, False), ({"reasoning_effort": "off"}, False),
                           ({"reasoning_effort": "minimal"}, False), ({"reasoning_effort": "low"}, True),
                           ({"reasoning_effort": "medium"}, True), ({"reasoning_effort": "High"}, True),
                           ({"reasoning": {"effort": "medium"}}, True), ({"reasoning": {"effort": "none"}}, False)]:
            self.assertEqual(wants_think(body), want, body)
        self.assertTrue(wants_think({}, default=True))                    # --default-think on
        self.assertFalse(wants_think({"reasoning_effort": "off"}, default=True))

    def request(self, extra, stream=True):
        body = {"model": "m", "stream": stream, "tools": [BASH_TOOL],
                "messages": [{"role": "system", "content": "You are pi."}, {"role": "user", "content": "list"}]}
        body.update(extra)
        req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode()
        if not stream:
            return json.loads(raw)
        return [json.loads(line[6:])["choices"][0]["delta"] for line in raw.split("\n") if line.startswith("data: {")]

    def test_fred_think_sent_upstream(self):
        self.up.replies += [["ok"], ["ok"], ["ok"]]
        self.request({})
        self.request({"reasoning_effort": "high"})
        self.server.RequestHandlerClass.adapter.default_think = True
        self.request({})
        self.assertEqual([r["fred_think"] for r in self.up.requests], [False, True, True])

    def test_thinking_streams_as_reasoning_then_tool_call(self):
        call = "<tool_call>\n<function=bash>\n<parameter=command>\nls\n</parameter>\n</function>\n</tool_call>"
        # The thinking mentions a tool call; only the answer after </think> may be parsed as one.
        reply = "<think>\nI should list files, maybe <tool_call> later.\n</think>\n\n" + call
        self.up.replies.append([reply[i:i + 5] for i in range(0, len(reply), 5)])
        deltas = self.request({"reasoning_effort": "medium"})
        reasoning = "".join(d.get("reasoning_content") or "" for d in deltas)
        content = "".join(d.get("content") or "" for d in deltas)
        calls = [tc for d in deltas for tc in d.get("tool_calls") or []]
        self.assertEqual(reasoning, "\nI should list files, maybe <tool_call> later.\n")
        self.assertEqual(content, "")
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0]["function"]["name"], json.loads(calls[0]["function"]["arguments"])),
                         ("bash", {"command": "ls"}))
        # Reasoning comes before any answer text or call.
        first_answer = next(i for i, d in enumerate(deltas) if d.get("tool_calls"))
        self.assertTrue(all("reasoning_content" not in d for d in deltas[first_answer:]))

    def test_thinking_off_strips_the_empty_block(self):
        self.up.replies.append(["<think>\n\n</think>\n\n", "Hello."])
        deltas = self.request({})
        self.assertFalse([d for d in deltas if "reasoning_content" in d])
        self.assertEqual("".join(d.get("content") or "" for d in deltas), "Hello.")

    def test_non_streaming_returns_reasoning_content(self):
        self.up.replies.append(["<think>\nPlan.\n</think>\n\nDone."])
        msg = self.request({"reasoning_effort": "low"}, stream=False)["choices"][0]["message"]
        self.assertEqual((msg["reasoning_content"], msg["content"]), ("\nPlan.\n", "Done."))

    def test_parser_keeps_tool_calls_out_of_thinking(self):
        p = ReplyParser()
        events = p.feed('<think>\n<tool_call>\n{"name": "bash", "arguments": {}}\n</tool_call>\n</think>\nok')
        self.assertEqual([k for k, _ in events], ["think", "text"])
        self.assertEqual(p.finish(), ([], []))


class RequestLogTest(AdapterCase):
    def test_one_json_line_per_request_without_full_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "requests.jsonl")
            self.server.RequestHandlerClass.adapter.log_requests = path
            long_user = "x" * 200 + "SECRET-TAIL"
            self.up.replies += [["ok"], ["Short title"]]
            for body in ({"model": "m", "stream": True, "max_tokens": 512, "tools": [BASH_TOOL],
                          "messages": [{"role": "system", "content": pi_prompt([GLOBAL_FILE], True)},
                                       {"role": "user", "content": long_user},
                                       {"role": "assistant", "content": None, "tool_calls": [
                                           {"id": "a", "type": "function",
                                            "function": {"name": "bash", "arguments": "{\"command\": \"ls\"}"}}]},
                                       {"role": "tool", "tool_call_id": "a", "content": "f.txt"}]},
                         {"model": "m", "stream": False, "reasoning_effort": "high",
                          "messages": [{"role": "user", "content": "Summarise in 5 words"}]}):
                req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(),
                                             {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    r.read()
            with open(path, encoding="utf-8") as f:
                lines = [json.loads(line) for line in f]
        self.assertEqual(len(lines), 2)
        a, b = lines
        self.assertEqual(a["n_messages"], 4)
        self.assertEqual([m["role"] for m in a["messages"]], ["system", "user", "assistant", "tool"])
        self.assertEqual(a["messages"][1]["start"], "x" * 200)
        self.assertNotIn("SECRET-TAIL", json.dumps(lines))
        self.assertTrue(all(len(m["start"]) <= 200 for m in a["messages"]))
        self.assertEqual(a["messages"][2]["tool_calls"], ["bash"])
        self.assertEqual((a["fred_prefix_messages"], a["fred_think"], a["max_tokens"]), ([1, 2, 3], False, 512))
        self.assertEqual((a["n_tools"], a["stream"]), (1, True))
        self.assertIn("time", a)
        # Qwen3 format: the one system message upstream is the adapter's own "/no_think" line.
        self.assertEqual((b["n_messages"], b["upstream_messages"], b["fred_prefix_messages"], b["fred_think"],
                          b["max_tokens"], b["stream"]), (1, 2, 1, True, 2048, False))


if __name__ == "__main__":
    unittest.main()

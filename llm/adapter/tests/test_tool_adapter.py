"""Tests for the dllama-api tool-call adapter. A fake upstream (in-process HTTP server) streams canned SSE the way
dllama-api does; no real model is used."""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from llm.adapter import tool_adapter
from llm.adapter.tool_adapter import ReplyParser, make_server

tool_adapter.log = lambda msg: None                   # keep test output quiet

WRITE_TOOL = {"type": "function", "function": {
    "name": "write", "description": "Write a file",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                   "required": ["path", "content"]}}}
BASH_TOOL = {"type": "function", "function": {
    "name": "bash", "description": "Run a command",
    "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}


class FakeUpstream:
    """Streams the next canned reply (a list of text pieces) as dllama-api SSE, and records each request body."""

    def __init__(self, model_id="fake.m"):
        self.replies, self.requests, self.aborted = [], [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                data = json.dumps({"object": "list", "data": [{"id": model_id, "object": "model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                pieces = outer.replies.pop(0)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()

                def send(obj):
                    data = ("data: " + (obj if isinstance(obj, str) else json.dumps(obj)) + "\r\n\r\n").encode()
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))

                try:
                    for p in pieces:
                        if isinstance(p, float):        # a number in a canned reply = pause (seconds)
                            time.sleep(p)
                            continue
                        send({"object": "chat.completion.chunk",
                              "choices": [{"index": 0, "delta": {"role": "assistant", "content": p}}]})
                        self.wfile.flush()
                except OSError:                         # the adapter closed the connection mid-reply
                    outer.aborted += 1
                    self.close_connection = True
                    return
                send({"object": "chat.completion.chunk", "choices": [{"index": 0, "finish_reason": "stop"}]})
                send("[DONE]")
                self.wfile.write(b"0\r\n\r\n")
                self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]


class AdapterCase(unittest.TestCase):
    """Starts a fake dllama-api (serving MODEL_ID) and the adapter in front of it (prompt format FORMAT)."""
    MODEL_ID, FORMAT = "fake.m", "auto"

    def setUp(self):
        self.up = FakeUpstream(self.MODEL_ID)
        self.server = make_server("127.0.0.1:0", self.up.url, fmt=self.FORMAT)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.base = "http://127.0.0.1:%d/v1" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.up.server.shutdown()
        self.up.server.server_close()

    def post(self, messages, stream=True, tools=(WRITE_TOOL, BASH_TOOL)):
        body = {"model": "m", "messages": messages, "stream": stream, "tools": list(tools)}
        req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode()
        if not stream:
            return json.loads(raw)
        chunks = [json.loads(line[6:]) for line in raw.split("\n") if line.startswith("data: {")]
        self.assertTrue(raw.rstrip().endswith("data: [DONE]"))
        return chunks

    @staticmethod
    def collect(chunks):
        """Join streamed chunks the way an OpenAI client does: (content, tool calls, finish_reason)."""
        content, calls, finish = "", {}, None
        for c in chunks:
            ch = c["choices"][0]
            delta = ch["delta"]
            content += delta.get("content") or ""
            for tc in delta.get("tool_calls") or []:
                slot = calls.setdefault(tc["index"], {"id": tc.get("id"), "name": "", "arguments": ""})
                slot["name"] += tc["function"].get("name", "")
                slot["arguments"] += tc["function"].get("arguments", "")
            finish = ch["finish_reason"] or finish
        return content, [calls[k] for k in sorted(calls)], finish


class Only27BTest(AdapterCase):
    """--require-model 27b: a smaller model takes the voice bar's lookups and nothing else."""
    MODEL_ID = "qwen35_4b.node0.dls"

    def setUp(self):
        super().setUp()
        self.server.RequestHandlerClass.adapter.require_model = "27b"

    def ask(self, stream=False, tools=(), headers=None):
        body = {"messages": [{"role": "user", "content": "hi"}], "stream": stream, "tools": list(tools)}
        req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(),
                                     dict({"Content-Type": "application/json"}, **(headers or {})))
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_agent_requests_never_reach_a_small_model(self):
        for kw in ({"tools": [BASH_TOOL]}, {}, {"tools": [BASH_TOOL], "headers": {"X-Fred-Lookup": "1"}}):
            status, text = self.ask(**kw)
            self.assertEqual(status, 403, kw)
            self.assertIn("Needs 27B", text)
        status, text = self.ask(stream=True, tools=[BASH_TOOL])   # headers are out already: an error line
        self.assertIn('"error"', text)
        self.assertIn("Needs 27B", text)
        self.assertEqual(self.up.requests, [])

    def test_voice_lookup_passes(self):
        self.up.replies.append(["It is 21 degrees."])
        status, text = self.ask(headers={"X-Fred-Lookup": "1"})
        self.assertEqual(status, 200)
        self.assertIn("21 degrees", text)


class On27BTest(Only27BTest):
    MODEL_ID = "swift27b.node0.dls"

    def test_agent_requests_never_reach_a_small_model(self):
        self.up.replies.append(["Done."])
        self.assertEqual(self.ask(tools=[BASH_TOOL])[0], 200)
        self.assertEqual(len(self.up.requests), 1)


class AdapterTest(AdapterCase):

    def test_plain_text_streams_and_think_block_is_hidden(self):
        self.up.replies.append(["<think>\n\n</think>\n\n", "Hello", " Fr", "ED <b>bold</b>"])
        chunks = self.post([{"role": "user", "content": "hi"}])
        self.assertEqual(self.collect(chunks), ("Hello FrED <b>bold</b>", [], "stop"))
        self.assertFalse([c for c in chunks if "reasoning_content" in c["choices"][0]["delta"]])
        sent = self.up.requests[0]
        self.assertTrue(sent["stream"])
        self.assertNotIn("tools", sent)
        self.assertEqual(sent["messages"][0]["role"], "system")
        self.assertIn('<tools>\n{"type": "function", "function": {"name": "write"', sent["messages"][0]["content"])
        self.assertTrue(sent["messages"][0]["content"].endswith("/no_think"))

    def test_single_tool_call_split_across_pieces(self):
        self.up.replies.append(["Sure.", "\n<tool", "_call>\n{\"name\": \"write\", \"arg",
                                "uments\": {\"path\": \"hello.txt\", \"content\": \"FrED\"}}\n</tool_", "call>"])
        content, calls, finish = self.collect(self.post([{"role": "user", "content": "make hello.txt"}]))
        self.assertEqual(content, "Sure.\n")             # no piece of the tag leaks out as text
        self.assertEqual(finish, "tool_calls")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "write")
        self.assertEqual(json.loads(calls[0]["arguments"]), {"path": "hello.txt", "content": "FrED"})
        self.assertTrue(calls[0]["id"].startswith("call_"))

    def test_two_tool_calls(self):
        self.up.replies.append(['<tool_call>\n{"name": "write", "arguments": {"path": "a", "content": "x"}}\n'
                                '</tool_call>\n<tool_call>\n{"name": "bash", "arguments": {"command": "ls"}}\n'
                                '</tool_call>'])
        content, calls, finish = self.collect(self.post([{"role": "user", "content": "go"}]))
        self.assertEqual((content, finish), ("", "tool_calls"))
        self.assertEqual([c["name"] for c in calls], ["write", "bash"])
        self.assertEqual(json.loads(calls[1]["arguments"]), {"command": "ls"})
        self.assertNotEqual(calls[0]["id"], calls[1]["id"])

    def test_malformed_json_falls_back_to_text(self):
        bad = '<tool_call>\n{"name": "write", "arguments": {path: oops}\n</tool_call>'
        self.up.replies.append(["Trying: ", bad])
        content, calls, finish = self.collect(self.post([{"role": "user", "content": "go"}]))
        self.assertEqual((content, calls, finish), ("Trying: " + bad, [], "stop"))

    def test_tool_results_render_as_one_user_turn(self):
        self.up.replies.append(["Done."])
        history = [
            {"role": "system", "content": "You are pi."},
            {"role": "user", "content": [{"type": "text", "text": "make two files"}]},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "a1", "type": "function", "function": {"name": "write", "arguments": '{"path":"a"}'}},
                {"id": "a2", "type": "function", "function": {"name": "bash", "arguments": '{"command":"ls"}'}}]},
            {"role": "tool", "tool_call_id": "a1", "content": "ok1"},
            {"role": "tool", "tool_call_id": "a2", "content": [{"type": "text", "text": "a\nb"}]},
        ]
        self.collect(self.post(history))
        sent = self.up.requests[0]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "user"])
        self.assertTrue(sent[0]["content"].startswith("You are pi.\n\n# Tools\n"))
        self.assertEqual(sent[1]["content"], "make two files")
        self.assertEqual(sent[2]["content"],
                         '<tool_call>\n{"name": "write", "arguments": {"path": "a"}}\n</tool_call>\n'
                         '<tool_call>\n{"name": "bash", "arguments": {"command": "ls"}}\n</tool_call>')
        self.assertEqual(sent[3]["content"],
                         "<tool_response>\nok1\n</tool_response>\n<tool_response>\na\nb\n</tool_response>")

    def test_history_is_byte_identical_across_turns(self):
        # The model writes compact JSON; the client sends arguments back re-serialized (as JavaScript would).
        raw1 = '<think>\n\n</think>\n\nOk.\n<tool_call>\n{"name":"write","arguments":{"path":"h.txt","content":"FrED"}}\n</tool_call>'
        raw2 = '<think>\n\n</think>\n\n<tool_call>\n{"name": "bash", "arguments": {"command": "ls"}}\n</tool_call>'
        self.up.replies += [[raw1[:20], raw1[20:]], [raw2], ["<think>\n\n</think>\n\nAll done."]]
        msgs = [{"role": "system", "content": "You are pi."}, {"role": "user", "content": "make h.txt"}]
        for turn in range(3):
            content, calls, finish = self.collect(self.post(msgs))
            if turn == 2:
                self.assertEqual((content, finish), ("All done.", "stop"))
                break
            msgs = msgs + [{"role": "assistant", "content": content or None, "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"],
                              "arguments": json.dumps(json.loads(c["arguments"]), separators=(",", ":"))}}
                for c in calls]}] + [{"role": "tool", "tool_call_id": c["id"], "content": "ok"} for c in calls]
        r = [req["messages"] for req in self.up.requests]
        self.assertEqual(r[1][:len(r[0])], r[0])
        self.assertEqual(r[2][:len(r[1])], r[1])
        self.assertEqual(r[1][len(r[0])], {"role": "assistant", "content": raw1})   # exactly what the model wrote
        self.assertEqual(r[2][len(r[1])], {"role": "assistant", "content": raw2})
        self.assertEqual(json.dumps(r[1][:len(r[0])]).encode(), json.dumps(r[0]).encode())

    def test_non_streaming(self):
        self.up.replies.append(['<tool_call>\n{"name": "bash", "arguments": {"command": "ls"}}\n</tool_call>'])
        self.up.replies.append(["Just text."])
        out = self.post([{"role": "user", "content": "list"}], stream=False)
        choice = out["choices"][0]
        self.assertEqual(choice["finish_reason"], "tool_calls")
        self.assertIsNone(choice["message"]["content"])
        call = choice["message"]["tool_calls"][0]
        self.assertEqual((call["type"], call["function"]["name"]), ("function", "bash"))
        self.assertEqual(json.loads(call["function"]["arguments"]), {"command": "ls"})
        self.assertTrue(self.up.requests[0]["stream"])  # upstream is always streamed
        out = self.post([{"role": "user", "content": "hi"}], stream=False)
        self.assertEqual(out["choices"][0]["message"], {"role": "assistant", "content": "Just text."})
        self.assertEqual(out["choices"][0]["finish_reason"], "stop")

    def test_keepalive_while_the_model_reads_the_prompt(self):
        old, tool_adapter.KEEPALIVE_S = tool_adapter.KEEPALIVE_S, 0.05
        try:
            self.up.replies.append([0.4, "Hi."])
            req = urllib.request.Request(self.base + "/chat/completions", json.dumps(
                {"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode(),
                {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                first = r.readline()                    # headers and the role chunk arrive before the model answers
                raw = first.decode() + r.read().decode()
        finally:
            tool_adapter.KEEPALIVE_S = old
        self.assertTrue(first.startswith(b"data: {"))
        self.assertIn(": keepalive\n\n", raw)
        chunks = [json.loads(line[6:]) for line in raw.split("\n") if line.startswith("data: {")]
        self.assertEqual(self.collect(chunks), ("Hi.", [], "stop"))

    def test_models_passthrough(self):
        with urllib.request.urlopen(self.base + "/models", timeout=10) as r:
            self.assertEqual(json.loads(r.read())["data"][0]["id"], "fake.m")


class ParserTest(unittest.TestCase):
    def test_partial_tag_that_is_not_a_tool_call_is_released(self):
        p = ReplyParser()
        self.assertEqual(p.feed("a <tool"), [("text", "a ")])
        self.assertEqual(p.feed("box> b"), [("text", "<toolbox> b")])
        self.assertEqual(p.finish(), ([], []))

    def test_real_thinking_is_passed_on_and_blank_thinking_is_not(self):
        p = ReplyParser()
        self.assertEqual(p.feed("<think>\n"), [])
        self.assertEqual(p.feed("plan</thi"), [("think", "\nplan")])
        self.assertEqual(p.feed("nk>\n\nHi"), [("text", "Hi")])

    def test_unclosed_final_call_is_accepted(self):
        p = ReplyParser()
        p.feed('<tool_call>\n{"name": "read", "arguments": {"path": "x"}}\n')
        self.assertEqual(p.finish(), ([], [("read", {"path": "x"})]))


if __name__ == "__main__":
    unittest.main()


class PrefixHint(AdapterCase):
    """The adapter marks the system message (instructions + tools) as the reusable opening for dllama-api."""

    def test_system_message_is_marked_as_prefix(self):
        self.up.replies.append(["ok"])
        self.collect(self.post([{"role": "system", "content": "You are a coding agent."},
                                {"role": "user", "content": "hi"}]))
        self.assertEqual(self.up.requests[-1].get("fred_prefix_messages"), 1)
        self.assertEqual(self.up.requests[-1]["messages"][0]["role"], "system")

    def test_no_hint_when_switched_off(self):
        self.server.RequestHandlerClass.adapter.prefix_cache = False
        self.up.replies.append(["ok"])
        self.collect(self.post([{"role": "system", "content": "You are a coding agent."},
                                {"role": "user", "content": "hi"}]))
        self.assertNotIn("fred_prefix_messages", self.up.requests[-1])

    def test_date_and_folder_kept_out_of_the_opening(self):
        sysmsg = "You are a coding agent.\nUse tools.\nCurrent date: {d}\nCurrent working directory: {c}"
        openings = []
        for d, c in (("2026-12-04", "/home/x/run1"), ("2026-12-05", "/home/x/run2")):
            self.up.replies.append(["ok"])
            self.collect(self.post([{"role": "system", "content": sysmsg.format(d=d, c=c)},
                                    {"role": "user", "content": "hi"}]))
            msgs = self.up.requests[-1]["messages"]
            openings.append(msgs[0]["content"])
            self.assertEqual(msgs[1]["role"], "system")
            self.assertIn("Current working directory: " + c, msgs[1]["content"])
            self.assertNotIn("Current date", msgs[0]["content"])
        self.assertEqual(openings[0], openings[1])           # identical opening -> the saved state can be reused


class HangUp(AdapterCase):
    """When the client (pi) hangs up mid-reply, the adapter closes the server connection instead of reading on."""

    def test_server_connection_closed_when_client_leaves(self):
        import socket
        self.up.replies.append(["first"] + [0.1, "more"] * 60)       # about 6 s of reply
        self.up.replies.append(["ok"])
        port = int(self.base.rsplit(":", 1)[1].split("/")[0])
        body = json.dumps({"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode()
        s = socket.create_connection(("127.0.0.1", port))
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                  b"Content-Length: %d\r\n\r\n%s" % (len(body), body))
        got = b""
        while b"first" not in got:
            got += s.recv(4096)
        s.close()                                                     # pi gives up
        deadline = time.time() + 4
        while self.up.aborted == 0 and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.up.aborted, 1)                          # the fake server saw the hang-up
        t = time.time()                                               # and the next request isn't blocked
        self.collect(self.post([{"role": "user", "content": "again"}], tools=()))
        self.assertLess(time.time() - t, 3)

    def test_reply_length_is_capped(self):
        for asked, sent in ((None, 2048), (13107, 2048), (300, 300)):  # pi's summary asks for 13,107
            self.up.replies.append(["ok"])
            body = {"model": "m", "stream": False, "messages": [{"role": "user", "content": "x"}]}
            if asked:
                body["max_tokens"] = asked
            req = urllib.request.Request(self.base + "/chat/completions", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
            self.assertEqual(self.up.requests[-1]["max_tokens"], sent)

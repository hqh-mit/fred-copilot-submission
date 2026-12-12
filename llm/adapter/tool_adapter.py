#!/usr/bin/env python3
"""Tool-call adapter: an OpenAI-compatible server in front of distributed-llama's dllama-api (Qwen3 / Qwen3.5).

Tools go into the system message in the model family's own <tools> format; dllama-api is always called with
stream=true and no `tools` field; <tool_call> blocks in the reply (Qwen3 JSON or Qwen3.5 <function=...> XML) become
OpenAI tool_calls. Thinking is chosen per request (reasoning_effort -> fred_think, default --default-think off);
thinking text streams back as reasoning_content. Qwen3 also gets /no_think unless --think. The system prompt is sent
as stage messages (base, each context file, skills) so dllama-api can save its state after each one.
dllama-api reuses its KV cache only
when earlier messages (including its own last reply) are byte-identical, so the adapter remembers the raw text of each
reply and renders exactly that text when the agent sends the reply back. Standard library only.
With --require-model 27b (the default when run from the command line) a smaller model gets no agent requests, only
the voice bar's lookups, marked "X-Fred-Lookup: 1" and without tools (decision of 7 Dec 2026).
usage: python3 tool_adapter.py --listen 127.0.0.1:9991 --upstream http://127.0.0.1:9990/v1
"""
import argparse
import http.client
import json
import re
import sys
import threading
import time
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

TOOL_OPEN, TOOL_CLOSE = "<tool_call>", "</tool_call>"
THINK_OPEN, THINK_CLOSE = "<think>", "</think>"
NO_THINK = "/no_think"
# Text copied from the Qwen3 chat template (tokenizer_config.json), so the model sees what it was trained on.
TOOLS_HEAD = ("# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
              "You are provided with function signatures within <tools></tools> XML tags:\n<tools>")
TOOLS_TAIL = ("\n</tools>\n\nFor each function call, return a json object with function name and arguments within "
              "<tool_call></tool_call> XML tags:\n<tool_call>\n"
              '{"name": <function-name>, "arguments": <args-json-object>}\n</tool_call>')
# Text copied from the Qwen3.5 chat template (Qwen/Qwen3.5-2B and -9B chat_template.jinja).
TOOLS35_HEAD = "# Tools\n\nYou have access to the following functions:\n\n<tools>"
TOOLS35_TAIL = (
    "\n</tools>\n\nIf you choose to call a function ONLY reply in the following format with NO suffix:\n\n"
    "<tool_call>\n<function=example_function_name>\n<parameter=example_parameter_1>\nvalue_1\n</parameter>\n"
    "<parameter=example_parameter_2>\nThis is the value for the second parameter\nthat can span\nmultiple lines\n"
    "</parameter>\n</function>\n</tool_call>\n\n<IMPORTANT>\nReminder:\n- Function calls MUST follow the specified "
    "format: an inner <function=...></function> block must be nested within <tool_call></tool_call> XML tags\n"
    "- Required parameters MUST be specified\n- You may provide optional reasoning for your function call in natural "
    "language BEFORE the function call, but NOT after\n- If there is no function call available, answer the question "
    "like normal with your current knowledge and do not tell the user about function calls\n</IMPORTANT>")
FUNC_RE = re.compile(r"\s*<function=([^>\n]+)>(.*?)(?:</function>\s*)?$", re.S)
PARAM_RE = re.compile(r"<parameter=([^>\n]+)>\n?(.*?)\n?</parameter>", re.S)
QWEN35_NAMES = ("qwen35", "qwen3.5", "qwen3_5", "qwen36", "qwen3.6", "qwen38", "qwen3.8")
MEMO_SIZE = 512
KEEPALIVE_S = 15.0                                      # seconds between SSE keep-alive comments
LOOKUP_HEADER = "X-Fred-Lookup"                         # "1": only look something up (the hub's voice bar)


def text_of(content):
    """Message content (string, list of parts, or None) as one string, the same way every time."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p if isinstance(p, str) else p["text"] for p in content
                         if isinstance(p, str) or (isinstance(p, dict) and isinstance(p.get("text"), str)))
    return json.dumps(content, ensure_ascii=False)


def parse_args_value(args):
    """Tool-call arguments as a Python object. Strings are parsed as JSON; unparsable strings stay strings."""
    if isinstance(args, str):
        if not args.strip():
            return {}
        try:
            return json.loads(args)
        except ValueError:
            return args
    return {} if args is None else args


def call_text(name, args):
    """One tool call in Qwen3's format, exactly as its chat template writes it."""
    body = json.dumps({"name": name, "arguments": parse_args_value(args)}, ensure_ascii=False)
    return TOOL_OPEN + "\n" + body + "\n" + TOOL_CLOSE


def jinja_str(v):
    """A parameter value the way the Qwen3.5 template prints it (tojson for objects/lists, else Python str)."""
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)


def call_text35(name, args):
    """One tool call in Qwen3.5's XML format, exactly as its chat template writes it."""
    args = parse_args_value(args)
    params = "".join("<parameter=%s>\n%s\n</parameter>\n" % (k, jinja_str(v))
                     for k, v in (args.items() if isinstance(args, dict) else []))
    return "%s\n<function=%s>\n%s</function>\n%s" % (TOOL_OPEN, name, params, TOOL_CLOSE)


def typed_value(text, ptype):
    """Qwen3.5 writes every parameter as text; turn it back into the type the tool schema asks for."""
    if ptype in (None, "string") or (isinstance(ptype, list) and "string" in ptype):
        return text
    if ptype == "boolean" and text.strip() in ("True", "False"):
        return text.strip() == "True"
    try:
        return json.loads(text)
    except ValueError:
        return text


def memo_key(content, calls):
    """Order-stable key for an assistant turn: visible text plus (name, arguments) of each call."""
    norm = [[name, parse_args_value(args)] for name, args in calls]
    return json.dumps([content.strip(), norm], sort_keys=True, ensure_ascii=False)


def parse_one_call(block, schemas=None):
    """'{"name": ..., "arguments": {...}}' or '<function=name><parameter=k>v</parameter></function>'
    -> (name, args dict), or None if it is not a valid call. schemas: {tool: {param: JSON type}}."""
    m = FUNC_RE.match(block)
    if m:
        name, types = m.group(1).strip(), (schemas or {}).get(m.group(1).strip(), {})
        if PARAM_RE.sub("", m.group(2)).strip():         # stray text or a broken <parameter> block
            return None
        return name, {k.strip(): typed_value(v, types.get(k.strip())) for k, v in PARAM_RE.findall(m.group(2))}
    try:
        obj = json.loads(block.strip())
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("name"), str) or not obj["name"]:
        return None
    args = parse_args_value(obj.get("arguments", obj.get("parameters", {})))
    return (obj["name"], args) if isinstance(args, dict) else None


def parse_tool_calls(tail, schemas=None):
    """Text starting at the first <tool_call> -> list of (name, args), or None if any block is malformed.
    Text between or after blocks is dropped, as Qwen's own parsers do. A final block may lack </tool_call>."""
    calls = [parse_one_call(block.split(TOOL_CLOSE)[0], schemas) for block in tail.split(TOOL_OPEN)[1:]]
    return calls if calls and None not in calls else None


def held_prefix(text, tag):
    """Length of the longest end of `text` that could be the start of `tag` (so we hold it back)."""
    return next((n for n in range(min(len(text), len(tag) - 1), 0, -1) if tag.startswith(text[-n:])), 0)


# Lines some agents append to their system prompt that change per run (pi adds the date and the working folder).
VOLATILE_LINE = re.compile(r"^(Current date|Current working directory|Current time):")


def split_volatile(system):
    """Split trailing per-run lines (date, working folder) off the system text: (stable part, volatile part)."""
    lines = system.split("\n")
    k = len(lines)
    while k > 0 and VOLATILE_LINE.match(lines[k - 1]):
        k -= 1
    if k == len(lines) or k == 0:
        return system, ""
    return "\n".join(lines[:k]).rstrip(), "\n".join(lines[k:])


# Markers pi (0.73.1) puts between the parts of its system prompt: base instructions, then the project context files,
# then the skills list. Each part becomes its own system message (a "stage") so dllama-api can save its state after
# each one: the base is the same in every folder, the global AGENTS.md is the same everywhere, and so on.
CONTEXT_MARK = "\n\n# Project Context\n\nProject-specific instructions and guidelines:\n\n"
SKILLS_MARK = "\n\nThe following skills provide specialized instructions for specific tasks.\n"
# pi heads each context file with "## <absolute path>". A markdown heading inside a file almost never starts with
# "/" (or "C:\"), so this tells file headers apart from the files' own "## Section" headings.
FILE_HEAD = re.compile(r"\n\n## (?:/|~/|[A-Za-z]:[\\/])[^\n]*\n\n")


def split_stages(system):
    """Stable system text -> list of stage texts: [base, context file 1, context file 2, ..., skills].
    Each stage is a slice of the original text; only the blank lines at each cut are dropped (the message break
    takes their place), so "\\n\\n".join(stages) gives back the original. Text without pi's markers is one stage."""
    rest, tail = system, []
    at = rest.rfind(SKILLS_MARK)                        # last one: a context file could quote the sentence
    if at >= 0 and "<available_skills>" in rest[at:]:
        rest, tail = rest[:at], [rest[at:]]
    at = rest.find(CONTEXT_MARK)
    if at < 0:
        parts = [rest]
    else:
        context = rest[at:]
        cuts = [m.start() for m in FILE_HEAD.finditer(context)][1:]   # the first file stays with the header
        parts = [rest[:at]] + [context[a:b] for a, b in zip([0] + cuts, cuts + [len(context)])]
    return [p.strip("\n") for p in parts + tail if p.strip()]


# reasoning_effort values (OpenAI style; pi sends them) -> thinking on or off for this request.
THINK_ON = ("low", "medium", "high", "xhigh", "max")
THINK_OFF = ("none", "off", "minimal")


def wants_think(body, default=False):
    """True/False from the request's reasoning_effort (or reasoning: {effort}); `default` if it says nothing."""
    effort = body.get("reasoning_effort")
    if effort is None and isinstance(body.get("reasoning"), dict):
        effort = body["reasoning"].get("effort")
    effort = str(effort).strip().lower() if effort is not None else ""
    return True if effort in THINK_ON else False if effort in THINK_OFF else default


class ReplyParser:
    """Feed raw model text piece by piece. feed() returns events ('think' | 'text', str) that are safe to send now;
    finish() returns the last events and the parsed tool calls (or [] if none / malformed)."""

    def __init__(self):
        self.raw, self.pending, self.tail, self.mode = "", "", "", "start"

    def feed(self, piece):
        self.raw += piece
        self.pending += piece
        events = []
        while True:
            if self.mode in ("start", "lead"):          # skip leading blanks; allow one <think> block at the start
                s = self.pending.lstrip()
                if not s:
                    self.pending = ""
                    return events
                if self.mode == "start" and s.startswith(THINK_OPEN):
                    self.pending, self.mode = s[len(THINK_OPEN):], "think"
                    continue
                if self.mode == "start" and THINK_OPEN.startswith(s):
                    self.pending = s
                    return events
                self.pending, self.mode = s, "text"
            elif self.mode == "think":
                end = self.pending.find(THINK_CLOSE)
                if end < 0:                             # hold blank-only thinking (the empty /no_think block)
                    return events if not self.pending.strip() else self._release(events, "think", THINK_CLOSE)
                self._emit(events, "think", self.pending[:end] if self.pending[:end].strip() else "")
                self.pending, self.mode = self.pending[end + len(THINK_CLOSE):], "lead"
            elif self.mode == "text":
                start = self.pending.find(TOOL_OPEN)
                if start >= 0:
                    self._emit(events, "text", self.pending[:start])
                    self.tail, self.pending, self.mode = self.pending[start:], "", "tool"
                    return events
                return self._release(events, "text", TOOL_OPEN)
            else:                                       # inside tool calls: buffer everything until the end
                self.tail += self.pending
                self.pending = ""
                return events

    def finish(self, schemas=None):
        events = []
        if self.mode == "tool":
            calls = parse_tool_calls(self.tail, schemas)
            if calls:
                return events, calls
            self._emit(events, "text", self.tail)       # malformed: hand the text back unchanged
        else:
            self._emit(events, "think" if self.mode == "think" else "text", self.pending)
        self.pending = ""
        return events, []

    def _release(self, events, kind, tag):
        """Send all pending text except an ending that might be the start of `tag`."""
        cut = len(self.pending) - held_prefix(self.pending, tag)
        self._emit(events, kind, self.pending[:cut])
        self.pending = self.pending[cut:]
        return events

    @staticmethod
    def _emit(events, kind, text):
        if text:
            events.append((kind, text))


class ClientGone(Exception):
    """The client (pi) hung up: stop reading the model's reply and close the server connection."""


class UpstreamError(Exception):
    pass


class Refused(UpstreamError):
    """The loaded model may not take this request."""


class Adapter:
    def __init__(self, upstream, no_think=True, timeout=3600.0, fmt="auto", prefix_cache=True, default_think=False,
                 log_requests=None, max_tokens_cap=2048, require_model=""):
        self.require_model = require_model.lower()      # e.g. "27b": the model file name must say so ("" = any)
        self.upstream = upstream.rstrip("/")
        self.max_tokens_cap = max_tokens_cap            # dllama-api serves one request at a time: a runaway reply
                                                        # (e.g. pi's summary asks for 13,107) would block everyone
        self.prefix_cache = prefix_cache               # ask dllama-api to save/restore the opening (system message)
        self.no_think = no_think                        # Qwen3 only: /no_think in the system text
        self.default_think = default_think              # fred_think when the request names no reasoning effort
        self.log_requests = log_requests                # file for one JSON line per request (None = off)
        self.fmt = fmt                                  # "qwen3", "qwen35" or "auto" (from the upstream model name)
        self.timeout = timeout
        self.memo = OrderedDict()                       # memo_key -> raw text the model really wrote
        self.lock = threading.Lock()                    # dllama-api serves one request at a time

    def family(self):
        """Prompt format to use. 'auto' asks dllama-api for its model file name once (e.g. dllama_model_qwen35_9b)."""
        if self.fmt == "auto":
            u = urlsplit(self.upstream)
            try:
                conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=10)
                conn.request("GET", u.path + "/models")
                ids = " ".join(m.get("id", "") for m in json.loads(conn.getresponse().read()).get("data", []))
                conn.close()
            except (OSError, ValueError, AttributeError, http.client.HTTPException):
                return "qwen3"                          # not cached: try again next request
            self.fmt = "qwen35" if any(t in ids.lower() for t in QWEN35_NAMES) else "qwen3"
            log("prompt format %s (upstream model: %s)" % (self.fmt, ids))
        return self.fmt

    def check_model(self, body, lookup):
        """Raise Refused unless the loaded model may take this request. Asked every time, as the model can be
        switched while the adapter runs; a busy server answers when it is free."""
        if not self.require_model or (lookup and not body.get("tools")):
            return
        u = urlsplit(self.upstream)
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=self.timeout)
        try:
            conn.request("GET", u.path + "/models")
            name = str(json.loads(conn.getresponse().read())["data"][0]["id"])
        except (OSError, ValueError, KeyError, IndexError, TypeError, http.client.HTTPException) as e:
            raise UpstreamError("upstream unreachable: %s" % e) from e
        finally:
            conn.close()
        if not re.search(r"(?<![0-9])%s(?![a-z0-9])" % re.escape(self.require_model), name.lower()):
            need = self.require_model.upper()
            raise Refused("Needs %s: the coding agent does not run on a smaller model (loaded now: %s). Press %s on "
                          "the Advisor tab, then ask again." % (need, name, need))

    # ---- request side: OpenAI messages -> plain role/content messages for dllama-api ----
    def render_assistant(self, msg, q35=False):
        content = text_of(msg.get("content"))
        calls = [((c.get("function") or {}).get("name", ""), (c.get("function") or {}).get("arguments", "{}"))
                 for c in msg.get("tool_calls") or []]
        raw = self.memo.get(memo_key(content, calls))
        if raw is not None:
            return raw
        calls = "\n".join((call_text35 if q35 else call_text)(name, args) for name, args in calls)
        sep = "\n\n" if q35 else "\n"
        return content.strip() + (sep if content.strip() and calls else "") + calls

    def render(self, body):
        """OpenAI request -> (messages for dllama-api, number of opening stage messages at the front)."""
        msgs = body.get("messages") or []
        i, sys_parts = 0, []
        while i < len(msgs) and msgs[i].get("role") in ("system", "developer"):
            sys_parts.append(text_of(msgs[i].get("content")))
            i += 1
        system = "\n\n".join(p for p in sys_parts if p)
        system, volatile = split_volatile(system)       # before tools/no-think are added around it
        stages = split_stages(system) or [""]
        base = stages[0]                                # the tool list and switches all go into the base stage
        tools, choice = body.get("tools") or [], body.get("tool_choice")
        q35 = self.family() == "qwen35"
        clean = str.strip if q35 else (lambda x: x)     # the Qwen3.5 template trims every message
        if tools and choice != "none":
            lines = "".join("\n" + json.dumps(t, ensure_ascii=False) for t in tools)
            if q35:                                     # Qwen3.5 puts the tools first, then the system text
                base = TOOLS35_HEAD + lines + TOOLS35_TAIL + ("\n\n" + base.strip() if base.strip() else "")
            else:
                base = (base + "\n\n" if base else "") + TOOLS_HEAD + lines + TOOLS_TAIL
            if choice == "required":
                base += "\n\nYou must call a tool."
            elif isinstance(choice, dict) and (choice.get("function") or {}).get("name"):
                base += "\n\nYou must call the tool named " + choice["function"]["name"] + "."
        if self.no_think and not q35:                   # Qwen3.5: thinking is set per request with fred_think
            base = (base + "\n\n" if base else "") + NO_THINK
        stages = [s for s in [base] + stages[1:] if s]
        out = [{"role": "system", "content": s} for s in stages]
        if volatile:
            # Kept out of the opening so the opening is identical in every folder and on every day, which lets
            # dllama-api restore its saved state (prefix cache) instead of re-reading it.
            out.append({"role": "system", "content": volatile})
        responses = []
        for m in msgs[i:] + [{"role": "__end__"}]:
            role = m.get("role")
            if role == "tool":
                responses.append("<tool_response>\n" + clean(text_of(m.get("content"))) + "\n</tool_response>")
                continue
            if responses:                               # consecutive tool results become one user turn
                out.append({"role": "user", "content": "\n".join(responses)})
                responses = []
            if role == "assistant":
                out.append({"role": "assistant", "content": self.render_assistant(m, q35)})
            elif role in ("system", "developer"):
                out.append({"role": "system", "content": clean(text_of(m.get("content")))})
            elif role != "__end__":
                out.append({"role": "user", "content": clean(text_of(m.get("content")))})
        return out, len(stages)

    # ---- upstream call ----
    def payload(self, messages, n_stages, body):
        """The JSON body for dllama-api."""
        payload = {k: body[k] for k in ("temperature", "seed") if body.get(k) is not None}
        payload.update(model=body.get("model", "dllama"), messages=messages, stream=True)
        if self.prefix_cache and n_stages and len(messages) > n_stages:
            # The opening (instructions + tool list, then each context file, then the skills list) is the same in
            # many conversations. dllama-api built with prefix_state.patch saves the model's state after each stage
            # and restores the longest one it has (seconds instead of minutes). A list gives the cumulative stage
            # ends, e.g. [1, 2, 3]; one stage stays the plain 1 that older builds understand.
            payload["fred_prefix_messages"] = 1 if n_stages == 1 else list(range(1, n_stages + 1))
        # Thinking on or off for this request only; it changes just the reply's start, never the saved opening.
        payload["fred_think"] = wants_think(body, self.default_think)
        asked = body.get("max_tokens") or body.get("max_completion_tokens")
        if asked or self.max_tokens_cap:
            payload["max_tokens"] = min(int(asked or self.max_tokens_cap), self.max_tokens_cap or int(asked))
        return payload

    def log_request(self, body, payload):
        """Append one JSON line describing the request (roles and the first 200 characters only, never all of it)."""
        if not self.log_requests:
            return
        msgs = []
        for m in body.get("messages") or []:
            entry = {"role": m.get("role"), "start": text_of(m.get("content"))[:200]}
            if m.get("tool_calls"):
                entry["tool_calls"] = [(c.get("function") or {}).get("name") for c in m["tool_calls"]]
            msgs.append(entry)
        line = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "n_messages": len(msgs), "messages": msgs,
                "n_tools": len(body.get("tools") or []), "stream": bool(body.get("stream")),
                "upstream_messages": len(payload["messages"]),
                "fred_prefix_messages": payload.get("fred_prefix_messages"), "fred_think": payload.get("fred_think"),
                "max_tokens": payload.get("max_tokens")}
        try:
            with open(self.log_requests, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        except OSError as e:                            # a full disk must not stop the agent
            log("request log: %s" % e)

    def upstream_pieces(self, payload):
        """Yield the text pieces dllama-api streams back for this request."""
        u = urlsplit(self.upstream)
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=self.timeout)
        try:
            conn.request("POST", u.path + "/chat/completions", json.dumps(payload, ensure_ascii=False).encode(),
                         {"Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:
                raise UpstreamError("upstream HTTP %d: %s" % (resp.status, resp.read()[:300]))
            for line in resp:
                line = line.strip()
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                for ch in json.loads(data).get("choices", []):
                    piece = (ch.get("delta") or {}).get("content")
                    if piece:
                        yield piece
        except (OSError, http.client.HTTPException) as e:
            raise UpstreamError("upstream unreachable: %s" % e) from e
        finally:
            conn.close()

    def complete(self, body, on_event, lookup=False):
        """Run one chat completion. on_event(kind, text) gets text/think events as they arrive.
        Returns (text, calls) where calls is a list of (id, name, args)."""
        messages, n_stages = self.render(body)
        payload = self.payload(messages, n_stages, body)
        parser, text = ReplyParser(), []
        schemas = {(t.get("function") or {}).get("name"): {k: v.get("type") for k, v in
                   ((t.get("function") or {}).get("parameters") or {}).get("properties", {}).items()}
                   for t in body.get("tools") or []}

        def send(events):
            for kind, s in events:
                text.append(s if kind == "text" else "")
                on_event(kind, s)
        with self.lock:
            self.check_model(body, lookup)
            self.log_request(body, payload)
            t0, t_first, n_pieces = time.time(), None, 0
            pieces = self.upstream_pieces(payload)
            try:
                for piece in pieces:
                    n_pieces += 1
                    t_first = t_first or time.time()
                    send(parser.feed(piece))
            except ClientGone:
                # Closing the connection makes dllama-api's next write fail; it then stops generating and forgets
                # its conversation cache (prefix_tree build), so the next request is neither blocked nor wrong.
                log("client hung up after %d pieces: closed the server connection" % n_pieces)
                raise
            finally:
                pieces.close()                          # runs upstream_pieces' finally: conn.close()
            events, calls = parser.finish(schemas)
            send(events)
            content = "".join(text)
            self.memo[memo_key(content, calls)] = parser.raw
            while len(self.memo) > MEMO_SIZE:
                self.memo.popitem(last=False)
        t_end = time.time()
        t_first = t_first or t_end                      # pieces arrive about one token each (dllama-api streams)
        log("%d msgs in (%d opening stage(s), think %s), %d tool call(s); first piece after %.1f s; "
            "%d pieces in %.1f s (%.1f pieces/s)"
            % (len(messages), n_stages, "on" if payload["fred_think"] else "off", len(calls), t_first - t0,
               n_pieces, t_end - t_first,
               (n_pieces - 1) / (t_end - t_first) if n_pieces > 1 and t_end > t_first else 0.0))
        return content, [("call_" + uuid.uuid4().hex[:16], name, args) for name, args in calls]


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, file=sys.stderr, flush=True)


def tool_call_json(call_id, name, args, **extra):
    return dict(extra, id=call_id, type="function",
                function={"name": name, "arguments": json.dumps(args, ensure_ascii=False)})


class Handler(BaseHTTPRequestHandler):
    adapter = None                                      # set by make_server

    def log_message(self, fmt, *args):                  # keep stderr for our own one-line logs
        pass

    def send_json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.path.rstrip("/").endswith("/models"):
            return self.send_json(404, {"error": {"message": "not found"}})
        u = urlsplit(self.adapter.upstream)
        try:
            conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=10)
            conn.request("GET", u.path + "/models")
            resp = conn.getresponse()
            self.send_json(resp.status, json.loads(resp.read()))
        except (OSError, ValueError, http.client.HTTPException) as e:
            self.send_json(502, {"error": {"message": "upstream unreachable: %s" % e}})

    def do_POST(self):
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self.send_json(404, {"error": {"message": "not found"}})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.send_json(400, {"error": {"message": "bad JSON"}})
        lookup = self.headers.get(LOOKUP_HEADER) == "1"
        cid, created, model = "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time()), body.get("model", "dllama")
        if not body.get("stream"):
            thought = []
            try:
                content, calls = self.adapter.complete(body, lambda kind, s: thought.append(s) if kind == "think"
                                                       else None, lookup)
            except Refused as e:
                log(str(e))
                return self.send_json(403, {"error": {"message": str(e)}})
            except UpstreamError as e:
                return self.send_json(502, {"error": {"message": str(e)}})
            message = {"role": "assistant", "content": content or None}
            if "".join(thought).strip():
                message["reasoning_content"] = "".join(thought)
            if calls:
                message["tool_calls"] = [tool_call_json(*c) for c in calls]
            return self.send_json(200, {"id": cid, "object": "chat.completion", "created": created, "model": model,
                                        "choices": [{"index": 0, "message": message,
                                                     "finish_reason": "tool_calls" if calls else "stop"}]})
        lock, done, gone = threading.Lock(), threading.Event(), [False]

        def write(data):
            with lock:
                if gone[0]:
                    return
                try:
                    self.wfile.write(data)
                    self.wfile.flush()
                except OSError:                         # client left: complete() stops at the next piece
                    gone[0] = True

        def event(kind, s):
            if gone[0]:
                raise ClientGone()
            chunk({"content": s} if kind == "text" else {"reasoning_content": s})

        def chunk(delta, finish=None):
            obj = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                   "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            write(b"data: " + json.dumps(obj, ensure_ascii=False).encode() + b"\n\n")

        def keepalive():                                # reading a long prompt can take many minutes: SSE comment
            while not done.wait(KEEPALIVE_S):           # lines keep the client's idle timeout from firing
                write(b": keepalive\n\n")

        self.send_response(200)                         # headers and first chunk go out before the model starts
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        chunk({"role": "assistant", "content": ""})
        threading.Thread(target=keepalive, daemon=True).start()
        try:
            content, calls = self.adapter.complete(body, event, lookup)
        except ClientGone:
            return
        except UpstreamError as e:
            log(str(e))
            return write(b"data: " + json.dumps({"error": {"message": str(e)}}).encode() + b"\n\n")
        finally:
            done.set()
        for i, c in enumerate(calls):
            chunk({"tool_calls": [tool_call_json(*c, index=i)]})
        chunk({}, "tool_calls" if calls else "stop")
        write(b"data: [DONE]\n\n")


def make_server(listen, upstream, no_think=True, fmt="auto", prefix_cache=True, default_think=False,
                log_requests=None, max_tokens_cap=2048, require_model=""):
    host, _, port = listen.rpartition(":")
    adapter = Adapter(upstream, no_think, fmt=fmt, prefix_cache=prefix_cache, default_think=default_think,
                      log_requests=log_requests, max_tokens_cap=max_tokens_cap, require_model=require_model)
    handler = type("BoundHandler", (Handler,), {"adapter": adapter})
    return ThreadingHTTPServer((host or "127.0.0.1", int(port)), handler)


def main(argv=None):
    ap = argparse.ArgumentParser(description="OpenAI-compatible tool-call adapter for dllama-api (Qwen3, Qwen3.5).")
    ap.add_argument("--listen", default="127.0.0.1:9991", help="host:port to serve on (default 127.0.0.1:9991)")
    ap.add_argument("--upstream", default="http://127.0.0.1:9990/v1", help="dllama-api base URL, ending in /v1")
    ap.add_argument("--no-think", dest="no_think", action="store_true", default=True,
                    help="turn Qwen3 thinking off with /no_think (the default)")
    ap.add_argument("--think", dest="no_think", action="store_false", help="let Qwen3 think (slow)")
    ap.add_argument("--format", choices=("auto", "qwen3", "qwen35"), default="auto",
                    help="prompt format; auto picks qwen35 when the upstream model name says Qwen3.5/3.6/3.8")
    ap.add_argument("--no-prefix-cache", dest="prefix_cache", action="store_false", default=True,
                    help="don't ask dllama-api to save and restore the opening system message")
    ap.add_argument("--default-think", choices=("off", "on"), default="off",
                    help="thinking when a request names no reasoning_effort (sent to dllama-api as fred_think)")
    ap.add_argument("--log-requests", metavar="FILE", default=None,
                    help="append one JSON line per request (roles, first 200 characters, stages, think, max_tokens)")
    ap.add_argument("--max-tokens-cap", type=int, default=2048, metavar="N",
                    help="longest reply any request may ask for (default 2048; 0 = no cap)")
    ap.add_argument("--require-model", default="27b", metavar="NAME",
                    help="only run when dllama-api's model file name says this (default 27b; '' = any model)")
    args = ap.parse_args(argv)
    server = make_server(args.listen, args.upstream, args.no_think, args.format, args.prefix_cache,
                         default_think=args.default_think == "on", log_requests=args.log_requests,
                         max_tokens_cap=args.max_tokens_cap, require_model=args.require_model)
    log("tool adapter on http://%s/v1 -> %s (Qwen3 /no_think %s, default thinking %s)"
        % (args.listen, args.upstream, "on" if args.no_think else "off", args.default_think))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

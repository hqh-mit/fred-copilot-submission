# Tool-call adapter for dllama-api

`dllama-api` (distributed-llama) can chat, but it only understands tool calls when the client does not stream, and
it uses a made-up prompt format. Coding agents such as `pi` always stream, so their tool calls came back as plain
text and never ran. `tool_adapter.py` is a small server that sits between the agent and `dllama-api`:

- It writes the tool list into the system message in the model's own format and turns the model's `<tool_call>`
  blocks into OpenAI `tool_calls` (streamed or not). Text streams through; a broken call stays text.
  - Qwen3: `<tool_call>{"name": …, "arguments": {…}}</tool_call>`, thinking off with `/no_think`.
  - Qwen3.5 / 3.6 / 3.8: `<tool_call><function=write><parameter=path>…</parameter></function></tool_call>`.
    Values come back as text and are turned into numbers etc. using the tool's schema.
  - `--format auto` (default) picks Qwen3.5 when dllama-api's model file name says qwen35; or force `qwen3`/`qwen35`.
- Tool results go back as one user turn of `<tool_response>…</tool_response>` blocks.
- `dllama-api` only reuses its memory of the conversation (the KV cache, the model's saved work on earlier text) when
  earlier messages are byte-for-byte the same as last time. The adapter remembers the exact text of each reply and
  sends it back unchanged, so each turn only reads the new part. For Qwen3.5 its rendering matches the official
  chat template byte for byte (checked with jinja2 against the 2B and 9B templates).
- **Only the 27B runs the coding agent** (decision of 7 Dec 2026). If dllama-api's model file name doesn't say
  `27b`, requests get "Needs 27B" and never reach the model. The one exception is the voice bar's lookups, which send
  `X-Fred-Lookup: 1` and no tools. For tests with other models start it with `--require-model ""`.
- Python 3 standard library only. Tests: `python3 -m unittest discover -s llm/adapter/tests -t .`

## Run it

```bash
# Qwen3.5 needs dllama-api built with qwen35_no_think.patch and --chat-template chatml_no_think (thinking off)
./dllama-api --host 127.0.0.1 --port 9990 --nthreads 4 --buffer-float-type q80 --max-seq-len 4096 \
  --model dllama_model_qwen35_9b_q40.m --tokenizer dllama_tokenizer_qwen35_9b.t --chat-template chatml_no_think
python3 llm/adapter/tool_adapter.py --listen 127.0.0.1:9991 --upstream http://127.0.0.1:9990/v1 --require-model ""
# then pi, with its own config folder so your normal pi setup is untouched
PI_CODING_AGENT_DIR=/path/to/pi-config pi --provider dllama --model qwen3-local --tools read,bash,edit,write -p "…"
```

`/path/to/pi-config/models.json` adds one provider: `"dllama": {"baseUrl": "http://127.0.0.1:9991/v1",
"api": "openai-completions", "apiKey": "local-no-key", "models": [{"id": "qwen3-local", "contextWindow": 8192,
"maxTokens": 512}]}`. Do not set `contextWindow` to 4096: pi over-estimates its prompt size and then asks for
`max_tokens: 1`, so the model stops after one word.

## Known limits

- Tested on jarvis (3 Dec 2026), pi task "create hello.txt containing FrED, then list the folder": passed with
  Qwen3.5 9B Q40 (4 nodes on one machine) and Qwen3 1.7B Q40, with real tool calls; later turns read only the new
  ~20 tokens. Qwen3 0.6B never called a tool; it described the steps in text instead.
- Reading pi's prompt (~1,500 tokens) can take many minutes on small machines. The adapter sends the reply headers
  at once and a keep-alive line every 15 s, so pi's 5-minute idle timeout does not fire. Non-streaming requests get
  no keep-alive.
- Qwen3.5 thinking: older `dllama-api` builds ignore `fred_think` and use their `--chat-template`
  (`chatml_no_think` = off). Without that, the 9B model's own default is to think. See "Thinking switch" below.
- `dllama-api` ignores `temperature` per request (only `--temperature` at start-up counts) and serves one request at
  a time; the adapter queues requests. The cache only helps while one conversation runs at a time.

## Saved opening (prefix cache) and opening stages

The adapter tells `dllama-api` which messages at the start of a request are a shared opening
(`"fred_prefix_messages"`). A `dllama-api` built with the prefix-cache patch saves the model's state after the
opening once and restores it later instead of re-reading it (on the Pis, 32 ms instead of 11 minutes). Older builds
ignore the field. Turn it off with `--no-prefix-cache`.

**Stages.** pi (0.73.1) builds one system message: base instructions and tool notes, then `# Project Context` with
one `## <path>` block per AGENTS.md/CLAUDE.md file (global first, then the project's), then the skills list, then
the date and working folder. The adapter sends each part as its own system message, in that order:

| Stage | Holds | Same in every conversation? |
| --- | --- | --- |
| 1, base | the tool list (Qwen3.5: tools first, then pi's text; Qwen3: pi's text, then tools, then `/no_think`) | yes, for one pi version and tool set |
| 2..n, one per context file | `# Project Context` header + the first file; then one file each | the global file yes; project files per folder |
| last, skills | `The following skills ...` + `<available_skills>` | while the skills don't change |
| (not a stage) | `Current date` / `Current working directory` | no, so it is kept out |

It then sends `fred_prefix_messages: [1, 2, ..., n]` (cumulative stage ends), or the plain `1` when there is only
the base. The server restores the longest stage it has saved and saves the later ones, so a new project still
reuses the base and the global AGENTS.md. Each stage is an exact slice of pi's text; only the blank lines at each
cut are replaced by the message break, and nothing in a stage depends on the date or folder, so stages are
byte-identical across runs. A context file is recognised by a `## ` heading that is an absolute path; a file's own
`## Section` headings don't split it.

## Thinking switch

`reasoning_effort` (or `reasoning: {"effort": ...}`) in the request becomes `fred_think` for `dllama-api`:
absent, `none`, `off` or `minimal` = off; `low`, `medium`, `high` (also `xhigh`, `max`) = on. When the request says
nothing, `--default-think {off,on}` decides (default off). It changes only how the reply starts, never the opening,
so saved stages work in both modes. With thinking on, the `<think>…</think>` text streams to the client as
`reasoning_content` (the field llama.cpp and pi use) and the answer as `content`; tool calls are read only from the
answer. With thinking off, the empty think block is dropped as before. Thinking uses up `max_tokens` too, so give
pi a larger `maxTokens` when it is on. Qwen3 (not 3.5) also has `/no_think` in its base stage unless `--think`.

## Request log

`--log-requests FILE` (off by default) appends one JSON line per request: time, message count, each message's role
and its first 200 characters (plus tool-call names), number of tools, `stream`, and what went upstream
(`upstream_messages`, `fred_prefix_messages`, `fred_think`, `max_tokens`). No full contents. It is meant for
spotting the short side request pi makes at the end of a task. Keep the file under `/mnt/models/fred-llm/` on jarvis.

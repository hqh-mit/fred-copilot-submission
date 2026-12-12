"""Read-only tools for the chat model on the voice bar (Hung, 9 Dec 2026: "does it have the ability to retrieve logs
and ssh around"). Any model that answers (27B or 4B) gets the same ones.

The model never runs anything itself. It answers with one JSON line, {"tool": "<name>", "args": {...}}; the hub runs
that tool from the fixed list below, as the person who asked (their role decides what is allowed, exactly as for a
button), and gives the result back. After MAX_ROUNDS tools, or any plain answer, the loop ends.

What a tool can do: look. It reads what the hub already holds (live readings, past events, temperature history,
recent runs) and asks a Pi's agent for the list and the text of its 2 Hz run logs (the same list_logs and get_log
the Logs button uses). There is no shell and no ssh: nothing here can change a Pi, start a FrED, or run a command.
A model that wants to change something still has to say a spoken command, and a person confirms it.
"""
from __future__ import annotations

import json
import logging
import re
import time

from fleet import common as C

log = logging.getLogger("fred-hub")

MAX_ROUNDS = 3          # times the model may ask for tools in one question
MAX_CALLS = 4           # tool calls in one reply (one per machine)
MAX_RESULT = 2500       # characters of one tool result handed back to the model (it reads about 2 tokens a second)
MAX_TAIL = 30           # most log rows read at once
MAX_MINUTES = 240

HELP = (" You may look things up by answering with ONLY one JSON line instead of text: "
        '{"tool": "<name>", "args": {...}}. Tools: '
        'fleet (every machine now, recent events and runs); '
        'history {"pi": "<machine>", "minutes": 60} (its temperature history); '
        'list_logs {"pi": "<machine>"} (its run log files); '
        'read_log {"pi": "<machine>", "name": "<file from list_logs>", "tail": 20} (last rows of one log). '
        "You will be given the result; then answer in one or two short sentences, or look up one more thing. "
        "These tools only read: say plainly if you cannot see something.")

_JSON = re.compile(r"\{.*\}", re.S)


def parse_calls(text: str) -> list[tuple[str, dict]]:
    """Every tool call in the model's reply, if the whole reply is nothing but calls: one, or several JSON objects one
    after another (the 4B asks for all four machines at once). A code fence around them is fine. [] for anything else."""
    t = str(text or "").strip()
    if t.startswith("```"):
        t = t.strip("`").removeprefix("json").strip()
    calls, dec = [], json.JSONDecoder()
    while t:
        if not t.startswith("{"):
            return []
        try:
            obj, end = dec.raw_decode(t)
        except ValueError:
            return []
        if not isinstance(obj, dict) or not isinstance(obj.get("tool"), str):
            return []
        args = obj.get("args")
        calls.append((obj["tool"].strip(), args if isinstance(args, dict) else {}))
        t = t[end:].lstrip(" \t\r\n,;").removeprefix("```").strip()
    return calls[:MAX_CALLS]


def parse_call(text: str) -> tuple[str, dict] | None:
    """('read_log', {...}) if the model's whole reply is a tool call (the first, when it sent several), else None."""
    calls = parse_calls(text)
    return calls[0] if calls else None


def _cut(text: str) -> str:
    return text if len(text) <= MAX_RESULT else text[:MAX_RESULT - 1] + "…"


def _pi(args: dict) -> str | None:
    pi = str(args.get("pi") or "").strip()
    return pi if pi in C.FRED_MACHINES else None


def _fleet(hub, me, args) -> str:
    """Short on purpose: the model re-reads this whole result for its answer, and the 4B takes about 20 s per 300
    characters (9 Dec: a full result went over the time limit)."""
    from fleet.hub import tier3          # late: tier3 imports voice-side modules
    ctx = tier3.gather(hub)
    machines = {}
    for k, v in (ctx.get("machines") or {}).items():
        parts = [str(v.get("status") or "?")]
        if v.get("app_running"):
            parts.append("FrED running")
        if v.get("extruder_temp_c") is not None:
            parts.append(f"extruder {v['extruder_temp_c']} C")
        if v.get("cpu_temp_c") is not None:
            parts.append(f"cpu {v['cpu_temp_c']} C")
        core = v.get("core")
        if isinstance(core, dict) and core.get("state"):     # gather() gives a dict with the settings too: state only
            parts.append(f"core {core['state']}")
        elif core and not isinstance(core, dict):
            parts.append(f"core {core}")
        machines[k] = ", ".join(parts)
    runs = [f"{r.get('pi', '?')} {r.get('run_id', '?')} {'SIMULATED' if r.get('synthetic') else 'physical'} "
            f"diam {r.get('diam_mean_mm', '?')} mm" for r in (ctx.get("recent_runs") or [])[:4]]
    events = [f"{e['minutes_ago']} min ago {e['pi']} {e['action']} by {e['by']}"
              + ("" if e["ok"] in (None, True) else " FAILED") for e in (ctx.get("recent_events") or [])[:4]]
    return json.dumps({"machines": machines, "recent_runs": runs, "recent_events": events}, separators=(",", ":"))


def _history(hub, me, args) -> str:
    pi = _pi(args)
    if pi is None:
        return "Give pi as one of: " + ", ".join(C.FRED_MACHINES) + "."
    try:
        minutes = min(MAX_MINUTES, max(1, float(args.get("minutes") or 60)))
    except (TypeError, ValueError):
        minutes = 60
    rows = hub.history(pi, minutes)
    temps = [r[1] for r in rows if r[1] is not None]
    cpu = [r[2] for r in rows if r[2] is not None]
    if not rows:
        return f"No stored readings for {pi} in the last {minutes:g} minutes."
    step = max(1, len(rows) // 12)
    return json.dumps({"pi": pi, "minutes": minutes, "samples": len(rows),
                       "extruder_temp_c": {"min": min(temps), "max": max(temps)} if temps else None,
                       "cpu_c": {"min": min(cpu), "max": max(cpu)} if cpu else None,
                       "app_running_share": round(sum(1 for r in rows if r[3]) / len(rows), 2),
                       "every_nth": [[round(r[0]), r[1], r[2]] for r in rows[::step]]}, separators=(",", ":"))


def _list_logs(hub, me, args) -> str:
    pi = _pi(args)
    if pi is None:
        return "Give pi as one of: " + ", ".join(C.FRED_MACHINES) + "."
    r = hub.act(me, pi, "list_logs")
    if not r.get("ok"):
        return f"Could not list logs on {pi}: {r.get('error') or 'no answer'}"
    files = sorted(r.get("files") or [], key=lambda f: f.get("mtime") or 0, reverse=True)[:15]
    return json.dumps([{"name": f["name"], "bytes": f.get("bytes")} for f in files], separators=(",", ":")) \
        if files else f"{pi} has no run logs."


def _read_log(hub, me, args) -> str:
    pi, name = _pi(args), str(args.get("name") or "")
    if pi is None or not name:
        return "Give pi and name (a file from list_logs)."
    try:
        tail = min(MAX_TAIL, max(1, int(args.get("tail") or 20)))
    except (TypeError, ValueError):
        tail = 20
    r = hub.act(me, pi, "get_log", {"name": name}, want_file=True)
    if not r.get("ok") or not r.get("data"):
        return f"Could not read {name} on {pi}: {r.get('error') or 'no data'}"
    lines = r["data"].decode("utf-8", "replace").splitlines()
    head, rows = lines[:1], lines[1:]
    return _cut("\n".join([f"{name} on {pi}: {len(rows)} rows, last {min(tail, len(rows))}:", *head, *rows[-tail:]]))


TOOLS = {"fleet": _fleet, "history": _history, "list_logs": _list_logs, "read_log": _read_log}


def run_tool(hub, me, name: str, args: dict) -> str:
    fn = TOOLS.get(name)
    if fn is None:
        return f"No tool called {name}. Tools: {', '.join(TOOLS)}."
    try:
        return _cut(fn(hub, me, args))
    except Exception as e:  # noqa: BLE001  the model is told, and answers without it
        return f"The {name} tool failed: {e}"[:200]


def converse(hub, me, ask, messages: list) -> tuple[str, list[str]]:
    """ask(messages) -> text is the model. Returns (final text, the tools used, in order)."""
    used: list[str] = []
    messages = list(messages)
    for rounds in range(MAX_ROUNDS + 1):
        began = time.monotonic()
        log.info("chat round %d asks the model: %d chars in", rounds + 1, sum(len(str(m['content'])) for m in messages))
        text = str(ask(messages) or "").strip()
        log.info("chat round %d: %d chars in, %d chars out, %.0f s", rounds + 1,
                 sum(len(str(m['content'])) for m in messages), len(text), time.monotonic() - began)
        calls = parse_calls(text) if rounds < MAX_ROUNDS else []
        if not calls:
            return " ".join(text.split()), used
        results = []
        for name, args in calls:
            used.append(name + (f" {args.get('pi')}" if args.get("pi") else ""))
            results.append(f"Result of {name}{' ' + str(args['pi']) if args.get('pi') else ''}:\n"
                           f"{run_tool(hub, me, name, args)}")
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "\n".join(results) + "\n"
                      "Now answer in one or two short sentences, or look up one more thing."}]
    return "", used

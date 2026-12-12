"""fred-ask: keeps the advisor's question to the model open, apart from the hub (host-pi, 127.0.0.1 only).

dllama-api drops a question when the program listening to it goes away, so a hub restart used to lose the answer.
The hub sends its question here instead. This program listens to the model and writes every line to
<state>/<run id>.sse as it arrives; the hub reads it from there, and after a restart reads it again.

    POST /ask/<id>   body: the dllama-api chat request (stream true). Reply: the model's stream, followed live.
                     The same id again does not ask the model again.
    GET  /ask/<id>   the same stream from the start. 404 when the id is unknown.

A stream ends with `data: {"fred_keeper": {"finished": <time>}}`, or {"error": "..."} if the model broke off.
Settings from the environment: FRED_LLM_URL, FRED_ASK_PORT, STATE_DIRECTORY (set by systemd). Standard library only,
and no imports from the hub, so it does not need restarting when the hub changes.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("fred-ask")

DEFAULT_URL = "http://10.0.0.2:9990/v1"   # the same default as tier3.py
PORT = 9996
KEEP = 20                    # answers kept on disk
MAX_BODY = 1 << 20
SILENCE_S = 3600.0           # longest wait for the model's next line (it is silent while it reads the question)
ID = re.compile(r"^/ask/([A-Za-z0-9_-]{1,64})$")


def _end_line(**what) -> bytes:
    return ("\ndata: " + json.dumps({"fred_keeper": what}) + "\n\n").encode()


class Job:
    """One question: a thread reads the model into a file; any number of readers follow that file."""

    def __init__(self, path: str):
        self.path = path
        self.cond = threading.Condition()
        self.ready = threading.Event()       # the model's reply headers are in, or it never answered
        self.done = False
        self.failed: str | None = None       # set only when the model never answered
        self.ctype = "text/event-stream"

    def read_model(self, url: str, body: bytes) -> None:
        req = urllib.request.Request(url + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
        end = b""
        try:
            with open(self.path, "ab") as out:
                try:
                    with urllib.request.urlopen(req, timeout=SILENCE_S) as r:
                        self.ctype = r.headers.get("Content-Type") or self.ctype
                        with open(self.path + ".type", "w") as f:
                            f.write(self.ctype)
                        self.ready.set()
                        for line in iter(r.readline, b""):
                            with self.cond:
                                out.write(line)
                                out.flush()
                                self.cond.notify_all()
                    if "text/event-stream" in self.ctype:
                        end = _end_line(finished=time.time())
                except Exception as e:       # not reachable, timeout, cut off
                    log.warning("model: %s", e)
                    if not self.ready.is_set():
                        self.failed = str(e)[:150]
                    end = _end_line(error=f"The model stopped answering: {e}"[:200])
                with self.cond:
                    out.write(end)
        finally:
            with self.cond:
                self.done = True
                self.cond.notify_all()
            self.ready.set()

    def follow(self, write) -> None:
        with open(self.path, "rb") as f:
            while True:
                with self.cond:
                    chunk = f.read()
                    if not chunk:
                        if self.done:
                            return
                        self.cond.wait(15)
                        continue
                write(chunk)


class Keeper:
    def __init__(self, state_dir: str, url: str):
        self.dir, self.url = state_dir, url.rstrip("/")
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}
        os.makedirs(state_dir, exist_ok=True)

    def path(self, run_id: str) -> str:
        return os.path.join(self.dir, run_id + ".sse")

    def find(self, run_id: str) -> Job | None:
        """The job, or one rebuilt from the file this program left before it was restarted."""
        with self.lock:
            job = self.jobs.get(run_id)
            if job or not os.path.exists(self.path(run_id)):
                return job
            job = Job(self.path(run_id))
            try:
                with open(job.path + ".type") as f:
                    job.ctype = f.read() or job.ctype
            except OSError:
                pass
            with open(job.path, "rb") as f:
                whole = b'"fred_keeper"' in f.read()[-400:]
            if not whole and "text/event-stream" in job.ctype:
                with open(job.path, "ab") as f:
                    f.write(_end_line(error="The question keeper restarted before the answer was complete."))
            job.done = True
            job.ready.set()
            self.jobs[run_id] = job
            return job

    def ask(self, run_id: str, body: bytes) -> Job:
        known = self.find(run_id)
        if known:
            return known
        with self.lock:
            if run_id in self.jobs:
                return self.jobs[run_id]
            self._prune()
            job = self.jobs[run_id] = Job(self.path(run_id))
            open(job.path, "wb").close()
        threading.Thread(target=job.read_model, args=(self.url, body), daemon=True, name="ask-" + run_id).start()
        return job

    def _prune(self) -> None:
        files = [os.path.join(self.dir, n) for n in os.listdir(self.dir) if n.endswith(".sse")]
        for path in sorted(files, key=os.path.getmtime)[:-(KEEP - 1)]:
            run_id = os.path.basename(path)[:-4]
            if run_id in self.jobs and not self.jobs[run_id].done:
                continue
            self.jobs.pop(run_id, None)
            for p in (path, path + ".type"):
                try:
                    os.remove(p)
                except OSError:
                    pass


def server(keeper: Keeper, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        # HTTP/1.0: the connection closing is the end of the stream

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def reply(self, job: Job) -> None:
            job.ready.wait()
            if job.failed:
                self.send_error(502, "Model not reachable", job.failed)
                return
            self.send_response(200)
            self.send_header("Content-Type", job.ctype)
            self.end_headers()
            try:
                job.follow(self.wfile.write)
            except OSError:
                pass                          # the hub went away; the model is still being read

        def do_GET(self):
            m = ID.match(self.path)
            job = m and keeper.find(m.group(1))
            if not job:
                self.send_error(404, "Unknown question")
                return
            self.reply(job)

        def do_POST(self):
            m = ID.match(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            # a browser page cannot send this content type to another site without being allowed first
            if not m or not 0 < n <= MAX_BODY or self.headers.get("Content-Type") != "application/json":
                self.send_error(400, "Bad question")
                return
            self.reply(keeper.ask(m.group(1), self.rfile.read(n)))

    s = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    s.daemon_threads = True
    return s


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(name)s %(levelname)s %(message)s")
    keeper = Keeper(os.environ.get("STATE_DIRECTORY") or "/var/lib/fred-ask",
                    os.environ.get("FRED_LLM_URL") or DEFAULT_URL)
    port = int(os.environ.get("FRED_ASK_PORT") or PORT)
    log.info("keeping questions on 127.0.0.1:%d", port)
    server(keeper, port).serve_forever()


if __name__ == "__main__":
    main()

"""The question keeper (fleet/hub/ask_keeper.py): an advisor answer survives a hub restart. A tiny local server
stands in for dllama-api. No network beyond 127.0.0.1, no hardware."""
import json
import shutil
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fleet.hub import ask_keeper as K
from fleet.hub import tier3 as T
from fleet.tests.test_fleet import OP
from fleet.tests.test_tier3 import setup

REPLY = json.dumps({"diagnosis": "Fan is low on baran-pi.", "scope": "one", "actions": [], "settings": []})


def piece(text):
    return ("data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n").encode()


def serve(test, server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return server.server_address[1]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Model:
    """Sends the first half of the answer, then waits for `rest` before sending the second."""

    def __init__(self, test, cut=False):
        self.rest, self.asked, outer = threading.Event(), 0, self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a): pass

            def chunk(self, data):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                outer.asked += 1
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                self.chunk(piece(REPLY[:20]))
                outer.rest.wait(10)
                if cut:                       # the model program dies: the stream stops without its last chunk
                    self.wfile.write(b"ff\r\ndata:")
                    return
                self.chunk(piece(REPLY[20:]))
                self.chunk(b"data: [DONE]\n\n")
                self.chunk(b"")

        port = serve(test, ThreadingHTTPServer(("127.0.0.1", 0), H))
        test.addCleanup(self.rest.set)
        self.url = f"http://127.0.0.1:{port}/v1"


class Base(unittest.TestCase):
    def keeper(self, model_url, state=None):
        if state is None:
            state = tempfile.mkdtemp(prefix="fred_ask_")
            self.addCleanup(shutil.rmtree, state, True)
        k = K.Keeper(state, model_url)
        return k, f"http://127.0.0.1:{serve(self, K.server(k, 0))}"

    def ask_and_hang_up(self, keeper_url, run_id):
        """What a hub does when it is restarted mid-answer: take the first part, then vanish."""
        req = urllib.request.Request(f"{keeper_url}/ask/{run_id}", data=b'{"stream": true}',
                                     headers={"Content-Type": "application/json"})
        r = urllib.request.urlopen(req, timeout=5)
        self.assertIn(b"data:", r.readline())
        r.close()


class Keeping(Base):
    def test_the_answer_is_whole_after_the_hub_hangs_up(self):
        model = Model(self)
        _, url = self.keeper(model.url)
        self.ask_and_hang_up(url, "abc")
        model.rest.set()
        m = T.ChatModel(model.url, timeout_s=5, keeper=url)
        self.assertEqual(m.resume("abc"), REPLY)
        self.assertIsNotNone(m.finished_at)
        self.assertEqual(m.resume("abc"), REPLY)                        # and can be read again
        self.assertEqual(m.stream([], run_id="abc"), REPLY)             # the same id is not asked twice
        self.assertEqual(model.asked, 1)

    def test_a_model_that_breaks_off_is_an_error_not_a_short_answer(self):
        model = Model(self, cut=True)
        _, url = self.keeper(model.url)
        model.rest.set()
        with self.assertRaisesRegex(RuntimeError, "stopped answering"):
            T.ChatModel(model.url, timeout_s=5, keeper=url).stream([], run_id="cut")

    def test_a_model_that_is_off(self):
        _, url = self.keeper(f"http://127.0.0.1:{free_port()}/v1")
        with self.assertRaisesRegex(urllib.error.HTTPError, "502"):
            T.ChatModel("http://127.0.0.1:1/v1", timeout_s=5, keeper=url).stream([], run_id="off")

    def test_no_keeper_running_asks_the_model_directly(self):
        model = Model(self)
        model.rest.set()
        m = T.ChatModel(model.url, timeout_s=5, keeper=f"http://127.0.0.1:{free_port()}")
        with self.assertLogs("fred-hub.tier3", "WARNING"):
            self.assertEqual(m.stream([], run_id="direct"), REPLY)

    def test_half_an_answer_left_by_a_restarted_keeper_is_an_error(self):
        state = tempfile.mkdtemp(prefix="fred_ask_")
        self.addCleanup(shutil.rmtree, state, True)
        with open(f"{state}/half.sse", "wb") as f:
            f.write(piece(REPLY[:20]))
        _, url = self.keeper("http://127.0.0.1:1/v1", state)
        with self.assertRaisesRegex(RuntimeError, "keeper restarted"):
            T.ChatModel("http://127.0.0.1:1/v1", timeout_s=5, keeper=url).resume("half")

    def test_old_answers_are_removed(self):
        model = Model(self)
        model.rest.set()
        k, url = self.keeper(model.url)
        m = T.ChatModel(model.url, timeout_s=5, keeper=url)
        for i in range(K.KEEP + 3):
            m.stream([], run_id=f"r{i}")
        self.assertEqual(len([n for n in K.os.listdir(k.dir) if n.endswith(".sse")]), K.KEEP)

    def test_only_json_from_this_computer_is_a_question(self):
        _, url = self.keeper("http://127.0.0.1:1/v1")
        req = urllib.request.Request(url + "/ask/x", data=b"a=1")          # what another web page could send
        with self.assertRaisesRegex(urllib.error.HTTPError, "400"):
            urllib.request.urlopen(req, timeout=5)


class AfterARestart(Base):
    def left_running(self, hub, t3):
        """The database as a hub leaves it when it is stopped while the model is reading."""
        run_id = "deadbeef0001"
        run = {"id": run_id, "user": OP["user"], "role": OP["role"], "started": t3.clock(), "status": "running",
               "stage": "The 27B is reading the question", "note": "why?", "think": False, "model": "27B",
               "lookup": False, "talk": None, "model_start": t3.clock(), "model_end": None, "finished": None,
               "summary": None, "items": [], "rejected": [], "raw": None, "error": None, "prompt": [],
               "trace": [{"id": "infer", "status": "running", "started": t3.clock(), "finished": None,
                          "summary": "", "detail": ""}],
               "stream_thought": "", "stream_output": "", "tokens_out": 0, "tok_per_s": None}
        t3._save(run)
        return run_id

    def test_the_new_hub_shows_the_answer(self):
        hub, t3, _, _ = setup()
        model = Model(self)
        _, url = self.keeper(model.url)
        self.ask_and_hang_up(url, self.left_running(hub, t3))
        again = T.Tier3(hub, T.ChatModel(model.url, timeout_s=5, keeper=url))
        hub.tier3 = again
        self.assertTrue(again.busy())                       # still running: no second question meanwhile
        self.assertFalse(again.start(OP)["ok"])
        model.rest.set()
        again.resume(wait=True)
        run = again.runs[-1]
        self.assertEqual((run["status"], run["summary"]["diagnosis"], run["tok_per_s"]),
                         ("done", "Fan is low on baran-pi.", None))
        self.assertEqual(model.asked, 1)

    def test_a_question_the_keeper_never_had(self):
        hub, t3, _, _ = setup()
        _, url = self.keeper("http://127.0.0.1:1/v1")
        self.left_running(hub, t3)
        again = T.Tier3(hub, T.ChatModel("http://127.0.0.1:1/v1", timeout_s=5, keeper=url))
        again.resume(wait=True)
        self.assertEqual((again.runs[-1]["status"], again.runs[-1]["error"]),
                         ("error", "The hub restarted during this run."))
        self.assertFalse(again.busy())


if __name__ == "__main__":
    unittest.main()

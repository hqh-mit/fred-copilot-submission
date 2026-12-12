"""Storage tab: the agent's scan (labels, sizes, standard folders, who has a file open) and the hub's view.
Everything runs on made-up folders in a temporary directory; nothing touches a real Pi."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from fleet.agent import storage_scan as S
from fleet.agent.fred_agent import storage_loop
from fleet.hub.hub import Hub
from fleet.hub.storage_view import STALE_S, StorageStore


def write(p: Path, data: bytes | str = b"x" * 5000):
    p.parent.mkdir(parents=True, exist_ok=True)
    (p.write_text if isinstance(data, str) else p.write_bytes)(data)
    return p


class Labels(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(S.parse_label("what: 9B model\nwho: Hung\nused-by: fred-llm-api\nkind: Model\nfoo: bar"),
                         {"what": "9B model", "who": "Hung", "used-by": "fred-llm-api", "kind": "model"})

    def test_one_line(self):
        self.assertEqual(S.parse_label("# comment\nBaran's neopixel test\n"), {"what": "Baran's neopixel test"})

    def test_unknown_kind_becomes_other(self):
        self.assertEqual(S.parse_label("what: x\nkind: snacks")["kind"], "other")

    def test_empty(self):
        self.assertEqual(S.parse_label("\n  \n"), {})


class Scan(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        home, opt = self.t / "home", self.t / "opt"
        a = home / "alice"
        write(a / "Desktop" / "fred" / "main.py")
        write(a / "Desktop" / "fred" / S.LABEL, "what: FrED app\nwho: stock")
        write(a / ".config" / "x.conf")
        write(a / ".bashrc", "echo")
        write(a / "notes.txt")
        write(a / "notes.txt.label", "Alice's notes")
        m = write(a / "fred-llm" / "models" / "big.m", b"m" * 20000)
        write(a / "fred-llm" / "models" / "big.m.label", "what: Big model\nkind: model")
        os.link(m, a / "fred-llm" / "models" / "same.m")          # a hard link is counted once
        write(a / "mystery" / "blob")
        (home / "old-name").symlink_to(a)                          # a renamed login's link: skipped
        write(opt / "fred-llm" / "dllama")
        write(opt / "WidevineCdm" / "lib")
        self.home, self.opt, self.a = home, opt, a
        self.proc = self.t / "proc"
        p = self.proc / "123"
        write(p / "comm", "dllama-api\n")
        (p / "fd").mkdir()
        (p / "fd" / "3").symlink_to(m)
        write(p / "maps", f"7f00-7f10 r--p 0 b3:02 99 {opt}/fred-llm/dllama\n")
        self.roots = S.default_roots(home, opt)
        self.r = S.scan(self.roots, disk_path=str(self.t), proc=self.proc)
        self.by = {i["path"]: i for i in self.r["items"]}

    def test_roots_skip_symlinked_homes(self):
        self.assertEqual([p.name for p in self.roots], ["alice", "opt"])

    def test_items_and_paths(self):
        for p in ("~alice/Desktop", "~alice/Desktop/fred", "~alice/.config", "~alice/.bashrc", "~alice/notes.txt",
                  "~alice/fred-llm", "~alice/mystery", f"{self.opt}/fred-llm", f"{self.opt}/WidevineCdm"):
            self.assertIn(p, self.by)
        self.assertNotIn("~alice/notes.txt.label", self.by)

    def test_labels(self):
        self.assertEqual(self.by["~alice/Desktop/fred"]["label"]["what"], "FrED app")
        self.assertEqual(self.by["~alice/notes.txt"]["label"], {"what": "Alice's notes"})
        self.assertIsNone(self.by["~alice/mystery"]["label"])
        self.assertFalse(self.by["~alice/mystery"]["standard"])

    def test_standard(self):
        for p in ("~alice/.config", "~alice/.bashrc", "~alice/Desktop", f"{self.opt}/WidevineCdm"):
            self.assertTrue(self.by[p]["standard"], p)
        self.assertFalse(self.by["~alice/Desktop/fred"]["standard"])

    def test_deeper_label_is_a_child(self):
        kids = self.by["~alice/fred-llm"]["children"]
        self.assertEqual([c["path"] for c in kids], ["~alice/fred-llm/models/big.m"])
        self.assertEqual(kids[0]["label"]["kind"], "model")
        self.assertEqual(kids[0]["in_use"], ["dllama-api"])

    def test_hard_link_counted_once(self):
        size = self.by["~alice/fred-llm"]["size"]
        self.assertLess(size, 2 * 20000)
        self.assertGreaterEqual(size, 20000)

    def test_in_use(self):
        self.assertEqual(self.by["~alice/fred-llm"]["in_use"], ["dllama-api"])
        self.assertEqual(self.by[f"{self.opt}/fred-llm"]["in_use"], ["dllama-api"])
        self.assertEqual(self.by["~alice/mystery"]["in_use"], [])

    def test_disk_and_json(self):
        self.assertGreater(self.r["disk"]["total"], 0)
        json.dumps(self.r)

    def test_desktop_not_double_counted(self):
        self.assertLess(self.by["~alice/Desktop"]["size"], self.by["~alice/Desktop/fred"]["size"] + 1)

    def test_loop_publishes_retained(self):
        sent = []
        orig = S.default_roots
        S.default_roots = lambda: self.roots
        try:
            storage_loop(lambda kind, payload, retain=False: sent.append((kind, payload, retain)),
                         lambda: True, sleep=lambda s: None, once=True)
        finally:
            S.default_roots = orig
        self.assertEqual(sent[0][0], "storage")
        self.assertTrue(sent[0][2])
        self.assertTrue(sent[0][1]["items"])


def payload(items, free=5_000_000_000):
    return json.dumps({"ts": 1.0, "took_s": 0.5, "disk": {"total": 30e9, "used": 25e9, "free": free},
                       "items": items}).encode()


class HubView(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.hub = Hub(":memory:", clock=lambda: self.now[0])

    def test_copies_by_name_and_size(self):
        model = {"path": "~hung-user/fred-llm/models/m.m", "dir": False, "size": 8_500_000_000, "children": []}
        self.hub.on_mqtt("fred/yoon-pi/storage", payload([model]))
        self.hub.on_mqtt("fred/hung-pi/storage", payload([dict(model, path="~hung-pi/fred-llm/models/m.m"),
                                                          {"path": "~hung-pi/x", "dir": True, "size": 10, "children": []}]))
        v = self.hub.storage.view()
        self.assertEqual(v["pis"]["yoon-pi"]["items"][0]["copies"], ["hung-pi"])
        self.assertEqual(v["pis"]["hung-pi"]["items"][0]["copies"], ["yoon-pi"])
        self.assertEqual(v["pis"]["hung-pi"]["items"][1]["copies"], [])
        self.assertFalse(v["pis"]["isaac-pi"]["known"])

    def test_children_get_copies(self):
        kid = {"path": "~a/fred-llm/models/m.m", "dir": False, "size": 5_000_000}
        self.hub.on_mqtt("fred/hung-pi/storage", payload([{"path": "~a/fred-llm", "dir": True, "size": 6e6, "children": [kid]}]))
        self.hub.on_mqtt("fred/baran-pi/storage", payload([kid]))
        self.assertEqual(self.hub.storage.view()["pis"]["hung-pi"]["items"][0]["children"][0]["copies"], ["baran-pi"])

    def test_stale(self):
        self.hub.on_mqtt("fred/baran-pi/storage", payload([]))
        self.assertFalse(self.hub.storage.view()["pis"]["baran-pi"]["stale"])
        self.now[0] += STALE_S + 1
        self.assertTrue(self.hub.storage.view()["pis"]["baran-pi"]["stale"])

    def test_bad_payload_ignored(self):
        st = StorageStore()
        st.on_mqtt("baran-pi", b"not json")
        st.on_mqtt("baran-pi", b'{"items": "nope"}')
        self.assertFalse(st.view()["pis"]["baran-pi"]["known"])

    def test_unknown_pi_ignored(self):
        self.hub.on_mqtt("fred/evil-pi/storage", payload([]))
        self.assertNotIn("evil-pi", self.hub.storage.view()["pis"])


if __name__ == "__main__":
    unittest.main()

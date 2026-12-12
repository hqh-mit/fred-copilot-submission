"""Tests for tools/learnings/bundle.py and a dry run of sync_learnings.sh. Temp folders only, no network.

Run from the repo root: python3 -m unittest discover -s tools/learnings -t .
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.learnings import bundle as B
from tools.learnings import findings as F

SYNC = Path(B.__file__).with_name("sync_learnings.sh")
FAKE_IP = ".".join(["192", "168", "1", "20"])        # built here so no address sits in the file
FAKE_EMAIL = "someone" + "@" + "example.org"
GOOD_CHART = """<!DOCTYPE html><html><head><style>:root{--chart-1:#4a9;--foreground:#ddd}
body{color:var(--foreground)} rect{fill:var(--chart-1)}</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="5" height="5"/></svg></body></html>"""


def finding(fid: str, title: str, **over) -> dict:
    f = {"id": fid, "group": "cluster", "kind": "decision", "title": title, "value": "Decided", "method": "Decided",
         "claim": "Decided for the tests", "date": "2026-12-04 10:36", "status": "current", "written_by": "Test model",
         "thread": {"title": "Test thread", "date": "2026-12-04"}}
    f.update(over)
    return f


class BundleCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.dir = self.base / "learnings"
        self.dir.mkdir()
        self.state = self.base / "state"
        self.state.mkdir()
        self.out = self.base / "out"

    def put(self, path: Path, data) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def make(self) -> int:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = B.make(self.out, self.dir, self.state)
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        return code

    def bundle(self) -> dict:
        return json.loads((self.out / "bundle.json").read_text(encoding="utf-8"))

    def one(self, fid: str) -> dict:
        return next(f for f in self.bundle()["findings"] if f["id"] == fid)


class EvidenceTest(BundleCase):
    def test_each_kind_of_evidence(self):
        small = self.put(self.home / "runs" / "results.md", "3 threads: 2.33 tokens/s\n")
        big = self.put(self.base / "big.csv", "1,2\n" * 60000)                 # 240 KB
        png = self.put(self.base / "plot.png", b"\x89PNG\r\n\x1a\n\x00\x00")
        private = self.put(self.base / "notes.md", f"ran on {FAKE_IP}\n")
        (self.base / "a-folder").mkdir()
        ev = [{"label": "results", "path": "~/runs/results.md"}, {"label": "big", "path": str(big)},
              {"label": "png", "path": str(png)}, {"label": "notes", "path": str(private)},
              {"label": "folder", "path": str(self.base / "a-folder")},
              {"label": "readme", "path": "repo:fleet/README.md"},
              {"label": "Wire Up and Connect Fred", "path": "thread:chat, 1 Dec"}]
        F.write_finding(finding("L-001", "Evidence of every kind", evidence=ev), self.dir)
        self.assertEqual(self.make(), 0, self.stderr)
        got = self.one("L-001")["evidence"]
        self.assertEqual([e["where"] for e in got], ["copy", "jarvis", "jarvis", "jarvis", "jarvis", "repo", "thread"])
        self.assertEqual((got[0]["file"], got[0]["path"]), ("L-001-results.md", "~/runs/results.md"))
        self.assertEqual((self.out / "files" / "L-001-results.md").read_bytes(), small.read_bytes())
        self.assertEqual(got[3]["path"], str(private))
        self.assertEqual(got[5], {"label": "readme", "path": "fleet/README.md", "where": "repo",
                                  "url": "https://github.com/hqh-mit/fred-copilot/blob/main/fleet/README.md"})
        self.assertEqual(got[6], {"label": "Wire Up and Connect Fred", "path": "chat, 1 Dec", "where": "thread"})
        self.assertEqual(os.listdir(self.out / "files"), ["L-001-results.md"])
        self.assertIn("notes.md stays on jarvis (it failed the privacy check)", self.stdout)

    def test_names_are_unique_and_safe_to_serve(self):
        paths = [self.put(self.base / d / n, f"{d}\n") for d, n in
                 (("a", "results.md"), ("b", "results.md"), ("c", "RESULTS.md"), ("d", "clock results (v2).md"))]
        ev = [{"label": p.name, "path": str(p)} for p in paths]
        F.write_finding(finding("L-002", "Files with the same name", evidence=ev), self.dir)
        self.assertEqual(self.make(), 0, self.stderr)
        names = [e["file"] for e in self.one("L-002")["evidence"]]
        self.assertEqual(names, ["L-002-results.md", "L-002-results-2.md", "L-002-RESULTS-3.md",
                                 "L-002-clock-results-v2-.md"])
        self.assertEqual((self.out / "files" / names[1]).read_text(encoding="utf-8"), "b\n")
        self.assertTrue(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", n) for n in names))


class BundleFileTest(BundleCase):
    def test_held_back_findings_and_the_fields(self):
        F.write_finding(finding("L-003", "A good one", body="More detail.", history=[
            {"date": "2026-12-03 22:23", "value": "Open", "method": "Decided", "why": "first version"}]), self.dir)
        F.write_finding(finding("L-004", "Speed with no unit", kind="measured", value="fast", method="Pi",
                                evidence=[{"label": "chat", "path": "thread:a chat"}]), self.dir)
        (self.dir / "L-005.md").write_text('+++\nid = "L-005"\nnot toml at all\n+++\n', encoding="utf-8")
        self.assertEqual(self.make(), 0, self.stderr)
        b = self.bundle()
        self.assertEqual([f["id"] for f in b["findings"]], ["L-003"])
        held = {h["id"]: h["reason"] for h in b["held_back"]}
        self.assertEqual(sorted(held), ["L-004", "L-005"])
        self.assertIn("no number", held["L-004"])
        self.assertIn("TOML", held["L-005"])
        self.assertIn("HELD    L-004", self.stdout)
        f = b["findings"][0]
        self.assertEqual(list(f)[:10], ["id", "group", "kind", "title", "value", "method", "claim", "date",
                                        "date_label", "status"])
        self.assertEqual((f["date_label"], f["tags"], f["report"], f["body"]), ("4 Dec 10:36", [], "", "More detail."))
        self.assertEqual((f["history"][0]["date_label"], f["thread"]["date_label"]), ("3 Dec 22:23", "4 Dec"))
        self.assertEqual(f["checksum"], F.read_finding(self.dir / "L-003.md")["checksum"])
        self.assertNotIn("file", f)
        self.assertNotIn("chart", f)
        self.assertIsNone(b["gaps"])
        self.assertRegex(b["built"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")

    def test_a_privacy_problem_stops_everything(self):
        F.write_finding(finding("L-006", "A fine finding"), self.dir)
        self.assertEqual(self.make(), 0, self.stderr)
        before = (self.out / "bundle.json").read_bytes()
        F.write_finding(finding("L-007", "Leaks an address", note=f"ask {FAKE_EMAIL}"), self.dir)
        self.assertEqual(self.make(), 2)
        self.assertIn("PRIVACY L-007: an email address", self.stderr)
        self.assertEqual((self.out / "bundle.json").read_bytes(), before)       # the earlier bundle is untouched
        self.out = self.base / "new-out"
        self.assertEqual(self.make(), 2)
        self.assertFalse(self.out.exists())

    def test_the_output_folder(self):
        F.write_finding(finding("L-008", "A fine finding"), self.dir)
        self.out.mkdir()
        (self.out / "keep.txt").write_text("mine", encoding="utf-8")
        self.assertEqual(self.make(), 1)
        self.assertEqual(sorted(os.listdir(self.out)), ["keep.txt"])
        (self.out / "keep.txt").unlink()
        self.assertEqual(self.make(), 0, self.stderr)
        (self.out / "files" / "stale.md").write_text("old", encoding="utf-8")
        (self.out / "sync.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.make(), 0, self.stderr)                          # an earlier bundle is replaced whole
        self.assertEqual(sorted(os.listdir(self.out)), ["bundle.json", "charts", "files"])
        self.assertEqual(os.listdir(self.out / "files"), [])

    def test_gaps(self):
        F.write_finding(finding("L-009", "A fine finding"), self.dir)
        gaps = {"run": "2026-12-04T09:00:00", "files": [
            {"path": str(self.home / "runs" / "NOTEBOOK.md"), "mtime": "2026-12-04T11:00:00"},
            {"path": f"/mnt/models/fred-llm/{FAKE_IP}/run.log", "mtime": "2026-12-04T11:30:00"}]}
        (self.state / "gaps.json").write_text(json.dumps(gaps), encoding="utf-8")
        self.assertEqual(self.make(), 0, self.stderr)
        g = self.bundle()["gaps"]
        self.assertEqual(g["run"], "2026-12-04T09:00:00")
        self.assertEqual(g["files"], [{"path": "~/runs/NOTEBOOK.md", "mtime": "2026-12-04T11:00:00"}])
        self.assertIn("gaps: 1 file left out (privacy check)", self.stdout)


class ChartTest(BundleCase):
    def test_which_chart_pages_are_copied(self):
        pages = {"good": GOOD_CHART,
                 "fallback": "<style>rect{fill:var(--chart-2, #48c)}</style><svg xmlns='http://www.w3.org/2000/svg'/>",
                 "web": GOOD_CHART.replace("</body>", "<a href='https://example.org/x'>x</a></body>"),
                 "theme": "<style>rect{fill:var(--chart-1)} body{color:var(--foreground)}</style>",
                 "script": GOOD_CHART.replace("</body>", '<script src="d3.min.js"></script></body>'),
                 "big": GOOD_CHART + "<!--" + "x" * B.MAX_COPY + "-->"}
        for i, (name, html) in enumerate(pages.items()):
            self.put(self.home / "charts" / f"{name}.html", html)
            F.write_finding(finding(f"L-01{i}", f"Chart page {name}", chart={
                "caption": "Made up for the tests.", "bars": [["a", 1, "hi"]], "page": f"~/charts/{name}.html"}),
                self.dir)
        self.assertEqual(self.make(), 0, self.stderr)
        got = {f["title"].split()[-1]: f["chart"] for f in self.bundle()["findings"]}
        self.assertEqual((got["good"]["page_file"], got["good"]["page"]), ("L-010-good.html", "~/charts/good.html"))
        self.assertEqual((self.out / "charts" / "L-010-good.html").read_text(encoding="utf-8"), GOOD_CHART)
        self.assertEqual(got["fallback"]["page_file"], "L-011-fallback.html")
        for name in ("web", "theme", "script", "big"):
            self.assertNotIn("page_file", got[name], name)
        self.assertEqual(sorted(os.listdir(self.out / "charts")), ["L-010-good.html", "L-011-fallback.html"])
        for words in ("chart page web.html not copied (it links to the internet)", "--chart-1 without defining it",
                      "script.html not copied (it loads other files)", "big.html not copied (over 200 KB)"):
            self.assertIn(words, self.stdout)

    def test_chart_rules(self):
        ok = ["<svg xmlns='http://www.w3.org/2000/svg'><rect fill='url(#grad)'/></svg>",
              "<style>:root{--chart-3: #abc} rect{fill: var(--chart-3)}</style>",
              "<img src='data:image/gif;base64,R0lGODlhAQABAAAAACw='><a href='#top'>top</a>"]
        bad = {"<a href='http://www.w3.org.example.net/'>x</a>": "internet",
               "<a href='https://www.w3.org/'>x</a>": "internet",
               "<link rel='stylesheet' href='site.css'>": "loads",
               "<style>body{background:url(paper.png)}</style>": "loads",
               "<style>@import 'x.css';</style>": "loads",
               "<script>fetch('data.json')</script>": "loads",
               "<style>p{color:var(--foreground-muted)}</style>": "--foreground-muted",
               f"<p>host {FAKE_IP}</p>": "privacy"}
        for page in ok:
            self.assertIsNone(B.chart_problem(page), page)
        for page, words in bad.items():
            self.assertIn(words, B.chart_problem(page) or "", page)


class SyncDryRunTest(unittest.TestCase):
    """sync_learnings.sh --dry-run only: ssh and curl are tripwires here, and nothing may call them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root, self.home, tools = self.base / "root", self.base / "home", self.base / "bin"
        self.findings = self.root / "docs" / "learnings"
        for d in (self.findings, self.home, tools):
            d.mkdir(parents=True)
        for name in ("ssh", "curl"):
            (tools / name).write_text(f'#!/bin/sh\ntouch "{self.base}/{name}-called"\nexit 1\n', encoding="utf-8")
            (tools / name).chmod(0o755)
        F.write_finding(finding("L-001", "A decision for the dry run"), self.findings)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{tools}{os.pathsep}{os.environ.get('PATH', '')}",
                        FRED_LEARNINGS_ROOT=str(self.root), FRED_HUB_SSH=str(tools / "ssh"),
                        FRED_HUB_URL="http://localhost:9", TMPDIR=str(self.base))
        for key in ("FRED_FINDINGS", "FRED_LEARNINGS_STATE"):
            self.env.pop(key, None)

    def sync(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SYNC), *args], env=self.env, cwd=self.base, capture_output=True,
                              text=True, timeout=60)

    def assert_nothing_left_jarvis(self):
        self.assertEqual(sorted(p.name for p in self.base.glob("*-called")), [])
        self.assertEqual(sorted(p.name for p in self.base.glob("tmp*")), [])         # the temp bundle is gone
        self.assertFalse((self.home / ".cache" / "fred-learnings-backups").exists())
        self.assertFalse((self.findings / "marks.json").exists())

    def test_dry_run_lists_the_bundle(self):
        r = self.sync("--dry-run", "--manual")
        self.assertEqual(r.returncode, 0, r.stderr)
        for words in ("bundle.json", "sync.json", '"interval_s": 0', '"paused": false', "Nothing was sent"):
            self.assertIn(words, r.stdout)
        self.assertIn('"interval_s": 900', self.sync("--dry-run").stdout)
        self.assert_nothing_left_jarvis()
        log = (self.home / ".cache" / "fred-learnings-sync.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log), 2)
        self.assertRegex(log[0], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d dry-run exit 0: dry run: 1 findings, 0 held back$")

    def test_paused(self):
        (self.root / "PAUSED").touch()
        r = self.sync("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Paused", r.stdout)
        self.assertIn('"paused": true', r.stdout)
        self.assert_nothing_left_jarvis()

    def test_a_privacy_problem_exits_2(self):
        F.write_finding(finding("L-002", "Leaks an address", note=f"mail {FAKE_EMAIL}"), self.findings)
        r = self.sync("--dry-run")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("the privacy check stopped the copy", r.stderr)
        self.assert_nothing_left_jarvis()

    def test_unknown_option(self):
        self.assertEqual(self.sync("--now").returncode, 1)
        self.assertEqual(sorted(p.name for p in self.base.glob("*-called")), [])


if __name__ == "__main__":
    unittest.main()

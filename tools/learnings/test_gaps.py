"""Tests for tools/learnings/gaps.py: fake result files with set times, in temp folders (never /mnt/models).

    python3 -m unittest discover -s tools/learnings -t .
"""
import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tools.learnings import findings as F
from tools.learnings import gaps as G

HOUR = 3600


class GapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.home = t / "home"
        self.root = self.home / "models"                    # stands in for /mnt/models/fred-llm (inside HOME: ~)
        self.repo = self.home / ".t3" / "projects" / "fred-copilot"
        self.findings, self.state = t / "findings", t / "state"
        for d in (self.root, self.repo / "docs" / "design-memos" / "a", self.findings):
            d.mkdir(parents=True)
        self.now = datetime(2026, 12, 4, 12, 0).timestamp()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def file(self, rel, hours_ago, base=None):
        p = (base or self.root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("results\n")
        ts = self.now - hours_ago * HOUR
        os.utime(p, (ts, ts))
        return p

    def cite(self, path, hours_ago=None, date=None):
        self.n += 1
        d = date or datetime.fromtimestamp(self.now - hours_ago * HOUR).strftime("%Y-%m-%d %H:%M")
        F.write_finding({"id": f"L-{self.n:03d}", "title": f"finding {self.n}", "date": d,
                         "evidence": [{"label": "results", "path": str(path)}]}, root=self.findings)

    def gaps(self, days=2):
        g, private = G.find_gaps(days, now=self.now, root=self.root, repo=self.repo, findings_dir=self.findings)
        return [x["path"] for x in g], private


class Coverage(GapTest):
    def test_recent_file_no_finding_points_at_is_a_gap(self):
        self.file("a/REPORT.md", 1)
        self.assertEqual(self.gaps(), (["~/models/a/REPORT.md"], 0))

    def test_file_cited_by_a_recent_finding_is_covered(self):
        self.cite(self.file("b/RESULTS.md", 1), hours_ago=2)
        self.cite(self.file("b2/RESULTS.md", 3), hours_ago=1)          # finding newer than the file
        self.assertEqual(self.gaps(), ([], 0))

    def test_a_finding_more_than_a_day_older_than_the_file_does_not_cover_it(self):
        self.cite(self.file("c/NOTEBOOK.md", 1), hours_ago=1 + 24 + 1)
        self.cite(self.file("g/COMPARISON.md", 1), hours_ago=1 + 24)    # exactly a day older: covered
        self.assertEqual(self.gaps()[0], ["~/models/c/NOTEBOOK.md"])

    def test_the_newest_citing_finding_decides(self):
        p = self.file("d/MATH.md", 1)
        self.cite(p, hours_ago=5 * 24)
        self.cite(p, hours_ago=20)
        self.assertEqual(self.gaps()[0], [])

    def test_a_date_without_time_counts_as_the_end_of_that_day(self):
        p = self.file("h/BENCHMARKS.md", 1)                             # changed 4 Dec 11:00
        self.cite(p, date="2026-12-03")                                 # 3 Dec 23:59: 11 h older, covered
        q = self.file("i/BENCHMARKS.md", 1)
        self.cite(q, date="2026-12-02")                                 # 2 Dec 23:59: 35 h older, a gap
        self.assertEqual(self.gaps()[0], ["~/models/i/BENCHMARKS.md"])

    def test_tilde_and_repo_evidence_paths(self):
        self.cite("~/models/f/BENCHMARKS.md", hours_ago=0)
        self.file("f/BENCHMARKS.md", 1)
        self.file("docs/DECISIONS.md", 2, base=self.repo)
        self.cite("repo:docs/DECISIONS.md", hours_ago=1)
        self.file("docs/design-memos/a/SYNTHESIS.md", 3, base=self.repo)  # nobody cites it
        self.assertEqual(self.gaps()[0], ["~/.t3/projects/fred-copilot/docs/design-memos/a/SYNTHESIS.md"])


class Scope(GapTest):
    def test_old_files_and_other_names_are_left_out(self):
        self.file("e/results.md", 5 * 24)
        self.file("e/notes.md", 1)
        self.file("e/SYNTHESIS.md", 1)                                  # only counts in the repo's design memos
        self.assertEqual(self.gaps(), ([], 0))
        self.assertEqual(self.gaps(days=7)[0], ["~/models/e/results.md"])

    def test_caches_venvs_and_build_folders_are_skipped(self):
        for d in ("hf-cache/x", "venvs/y", "tts-venv", "build", "dllama/src", "llama-build", "triton-cache", "env"):
            self.file(f"{d}/REPORT.md", 1)
        (self.root / "env" / "pyvenv.cfg").write_text("home = /usr/bin\n")
        self.file("kept/RESULTS.md", 1)
        self.assertEqual(self.gaps()[0], ["~/models/kept/RESULTS.md"])

    def test_newest_first_and_privacy_check(self):
        self.file("old/REPORT.md", 30)
        self.file("new/REPORT.md", 2)
        self.file("modulo/REPORT.md", 1)                                # a personal project's name: left out
        self.assertEqual(self.gaps(), (["~/models/new/REPORT.md", "~/models/old/REPORT.md"], 1))


class Output(GapTest):
    def test_gaps_json_has_the_bundle_shape(self):
        self.file("a/REPORT.md", 1)
        g, _ = G.find_gaps(2, now=self.now, root=self.root, repo=self.repo, findings_dir=self.findings)
        out = G.write_gaps(g, state_dir=self.state, run="2026-12-04T12:00:00")
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(out, self.state / "gaps.json")
        self.assertEqual(doc, {"run": "2026-12-04T12:00:00",
                               "files": [{"path": "~/models/a/REPORT.md", "mtime": "2026-12-04T11:00:00"}]})
        self.assertFalse((self.state / "gaps.json.tmp").exists())

    def test_main_writes_and_prints(self):
        for d, text in (("now", "new\n"), ("was", "old\n")):            # main() uses the real clock
            (self.root / d).mkdir()
            (self.root / d / "RESULTS.md").write_text(text)
        ts = time.time() - 3 * 24 * HOUR
        os.utime(self.root / "was" / "RESULTS.md", (ts, ts))
        buf = io.StringIO()
        with mock.patch.object(G, "RESULT_ROOT", self.root), mock.patch.object(F, "FINDINGS_DIR", self.findings), \
                mock.patch.object(F, "STATE_DIR", self.state), contextlib.redirect_stdout(buf):
            self.assertEqual(G.main(["--days", "2"]), 0)
        text = buf.getvalue()
        self.assertIn("Gap list: 1 result file changed in the last 2 days with no finding pointing at it:", text)
        self.assertIn("~/models/now/RESULTS.md", text)
        files = json.loads((self.state / "gaps.json").read_text(encoding="utf-8"))["files"]
        self.assertEqual([f["path"] for f in files], ["~/models/now/RESULTS.md"])

    def test_summary_when_nothing_is_missing(self):
        self.assertIn("Gap list: none.", G.summary([], 0, 2))


if __name__ == "__main__":
    unittest.main()

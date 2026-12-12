"""Tests for tools/learnings/log.py: new, add-version, find, lint and the exclusive id. Temp folders only, no network.

Run from the repo root: python3 -m unittest discover -s tools/learnings -t .
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.learnings import findings as F
from tools.learnings import lint as L
from tools.learnings import log as LOG

LOG_PY = Path(LOG.__file__).resolve()
FAKE_IP = ".".join(["192", "168", "1", "20"])        # built here so no address sits in the file
FAKE_EMAIL = "someone" + "@" + "example.org"


def sample(fid: str, title: str, **over) -> dict:
    f = {"id": fid, "group": "cluster", "kind": "decision", "title": title, "value": "Decided", "method": "Decided",
         "claim": "A decision written for the tests", "date": "2026-12-04 10:00", "status": "current",
         "written_by": "tests", "thread": {"title": "Tests", "date": "2026-12-04"}}
    f.update(over)
    return f


class LogCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.dir = self.base / "learnings"
        self.dir.mkdir()
        self.ev = self.base / "results.md"
        self.ev.write_text("3 threads: 2.32 tokens/s\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"FRED_MODEL": "Test model (unit tests)"})
        env.start()
        self.addCleanup(env.stop)

    def log(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = LOG.main(["--dir", str(self.dir), *args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def new(self, title="Qwen 9B speed on 4 Pis", value="2.32 tokens/s", *more):
        return self.log("new", "--group", "cluster", "--kind", "measured", "--title", title, "--value", value,
                        "--method", "Pi", "--claim", f"Qwen3.5 9B on 4 Pis writes {value} with 3 cores",
                        "--thread-title", "Pi speed thread", "--evidence", f"results.md|{self.ev}", *more)

    def read(self, fid: str) -> dict:
        return F.read_finding(F.finding_path(fid, self.dir))

    def files(self) -> list[str]:
        return sorted(p.name for p in self.dir.glob("L-*.md"))


class NewTest(LogCase):
    def test_new_writes_a_finding_the_lint_accepts(self):
        code, out, err = self.new()
        self.assertEqual((code, out.strip()), (0, "L-200 added"), err)
        f = self.read("L-200")
        self.assertEqual((f["status"], f["method"], f["written_by"]), ("current", "Pi", "Test model (unit tests)"))
        self.assertRegex(f["date"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(f["thread"], {"title": "Pi speed thread", "date": f["date"][:10]})
        self.assertEqual(f["evidence"], [{"label": "results.md", "path": str(self.ev)}])
        self.assertEqual(L.lint_all(self.dir), {"L-200": []})

    def test_the_kind_gives_the_word_and_the_status(self):
        code, _, err = self.log("new", "--group", "voice", "--kind", "decision", "--title",
                                "Voice control starts switched off", "--method", "Decided", "--claim",
                                "Voice changes are off by default; Hung turns them on", "--thread-title", "Voice mode")
        self.assertEqual(code, 0, err)
        code, _, err = self.log("new", "--group", "Pis and method", "--kind", "open-question", "--title",
                                "Does the wired switch give addresses", "--method", "pi", "--claim",
                                "Nobody has checked whether the wired switch hands out addresses",
                                "--thread-title", "Wiring", "--tags", "headless, ui")
        self.assertEqual(code, 0, err)
        a, b = self.read("L-200"), self.read("L-201")
        self.assertEqual((a["value"], a["status"], a["group"]), ("Decided", "current", "voice"))
        self.assertEqual((b["value"], b["status"], b["kind"], b["group"], b["method"], b["tags"]),
                         ("Open", "open", "open question", "pis", "Pi", ["headless", "ui"]))

    def test_bad_lines_are_refused_and_nothing_is_written(self):
        cases = [(("This title is far too long to fit in forty chars",), "title is 48 characters"),
                 (("Qwen 9B speed", "fast"), "no number"),
                 (("Qwen 9B speed", "2.32 tok/s"), "short forms"),
                 (("Speed 2.32 tokens/s on 4 Pis",), "repeats the number")]
        for args, msg in cases:
            code, out, err = self.new(*args)
            self.assertEqual(code, 1, (args, out, err))
            self.assertIn(msg, err)
            self.assertIn("Nothing was written", err)
        code, _, err = self.log("new", "--group", "proc", "--kind", "measured", "--title", "Speed lost to heat",
                                "--value", "8–9%", "--method", "Pi", "--claim", "Heat costs only 8–9% of the speed")
        self.assertEqual(code, 1)
        self.assertIn("[thread] title is missing", err)
        self.assertIn("at least one [[evidence]]", err)
        self.assertEqual(self.files(), [])

    def test_a_privacy_problem_exits_2(self):
        code, _, err = self.new("Qwen 9B speed on 4 Pis", "2.32 tokens/s", "--note", f"measured from {FAKE_IP}")
        self.assertEqual(code, 2, err)
        self.assertIn(f"PRIVACY IP address {FAKE_IP}", err)
        code, _, err = self.new("Another title", "2.32 tokens/s", "--evidence", "memory|~/.claude/memory/MEMORY.md")
        self.assertEqual(code, 2, err)
        self.assertEqual(self.files(), [])

    def test_the_same_title_points_to_the_existing_finding(self):
        self.assertEqual(self.new()[0], 0)
        code, _, err = self.new("qwen 9B SPEED on 4 Pis", "2.5 tokens/s")
        self.assertEqual(code, 1)
        self.assertIn("same title as L-200", err)

    def test_usage_errors_exit_1_never_2(self):
        code, _, err = self.log("new", "--group", "nowhere", "--kind", "decision", "--title", "T", "--method",
                                "Decided", "--claim", "C")
        self.assertEqual(code, 1)
        self.assertIn("group 'nowhere' is not one of", err)
        self.assertEqual(self.log("add-version", "L-200")[0], 1)          # no --why

    def test_paths_and_labels(self):
        home = self.base / "home"
        (home / "runs").mkdir(parents=True)
        (home / "runs" / "speed.csv").write_text("threads,speed\n3,2.32\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            code, _, err = self.new("Qwen 9B speed on 4 Pis", "2.32 tokens/s", "--evidence",
                                    str(home / "runs" / "speed.csv"), "--evidence", "repo:fleet/README.md",
                                    "--evidence", "thread:Wire Up and Connect Fred")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read("L-200")["evidence"][1:], [
            {"label": "speed.csv", "path": "~/runs/speed.csv"},
            {"label": "README.md", "path": "repo:fleet/README.md"},
            {"label": "Wire Up and Connect Fred", "path": "thread:Wire Up and Connect Fred"}])


class IdTest(LogCase):
    def test_ids_start_after_the_seed_and_never_reuse_a_marked_one(self):
        F.write_finding(sample("L-150", "A seed finding"), self.dir)
        self.assertEqual(self.new()[1].strip(), "L-200 added")
        F.write_finding(sample("L-205", "Written by hand"), self.dir)
        self.assertEqual(self.new("Second title")[1].strip(), "L-206 added")
        (self.dir / "marks.json").write_text('{"marks": {"L-230": {"keep": true}}}', encoding="utf-8")
        self.assertEqual(self.new("Third title")[1].strip(), "L-231 added")

    def test_a_clash_takes_the_next_id(self):
        real, calls = LOG.next_id, []

        def racing(root):
            fid = real(root)
            calls.append(fid)
            if len(calls) == 2:        # another session takes the id between our look and our exclusive create
                F.write_finding(sample(fid, "Taken by another session"), root, exclusive=True)
            return fid

        with mock.patch.object(LOG, "next_id", racing):
            code, out, err = self.new()
        self.assertEqual((code, out.strip()), (0, "L-201 added"), err)
        self.assertEqual(calls, ["L-200", "L-200", "L-201"])
        self.assertEqual(self.read("L-200")["title"], "Taken by another session")
        self.assertEqual(self.read("L-201")["title"], "Qwen 9B speed on 4 Pis")

    def test_parallel_sessions_get_different_ids_from_any_folder(self):
        procs = [subprocess.Popen(
            [sys.executable, str(LOG_PY), "--dir", str(self.dir), "new", "--group", "cluster", "--kind", "decision",
             "--title", f"Parallel decision number {i}", "--method", "Decided", "--claim",
             f"Decision {i} written by session {i}", "--thread-title", "Parallel test"],
            cwd=self.base, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(6)]
        outs = [p.communicate(timeout=60) for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 6, outs)
        self.assertEqual(sorted(out.split()[0] for out, _ in outs), [f"L-{n}" for n in range(200, 206)])
        self.assertEqual(self.files(), [f"L-{n}.md" for n in range(200, 206)])


class AddVersionTest(LogCase):
    def setUp(self):
        super().setUp()
        code, _, err = self.new("Qwen 9B speed on 4 Pis", "2.32 tokens/s", "--date", "2026-12-03 22:23",
                                "--why", "first run, 4 threads")
        self.assertEqual(code, 0, err)

    def version(self, value, date, *more):
        return self.log("add-version", "L-200", "--value", value, "--claim",
                        f"Qwen3.5 9B on 4 Pis writes {value} with 3 cores", "--date", date, *more)

    def test_versions_go_to_history_oldest_first(self):
        code, out, err = self.version("2.33 tokens/s", "2026-12-03 23:11", "--why", "thread test", "--noticed-by", "Hung")
        self.assertEqual((code, out.strip()), (0, "L-200 updated"), err)
        code, _, err = self.version("2.54 tokens/s", "2026-12-04 06:41", "--why", "clock test", "--written-by",
                                    "Other model", "--evidence", f"again|{self.ev}")
        self.assertEqual(code, 0, err)
        f = self.read("L-200")
        self.assertEqual((f["value"], f["why"], f["written_by"], f["date"]),
                         ("2.54 tokens/s", "clock test", "Other model", "2026-12-04 06:41"))
        self.assertNotIn("noticed_by", f)
        self.assertEqual([h["value"] for h in f["history"]], ["2.32 tokens/s", "2.33 tokens/s"])
        self.assertEqual([h["why"] for h in f["history"]], ["first run, 4 threads", "thread test"])
        self.assertEqual(f["history"][1]["noticed_by"], "Hung")
        self.assertEqual(f["history"][0]["written_by"], "Test model (unit tests)")
        self.assertEqual(len(f["evidence"]), 1)                    # the same path is not added twice
        self.assertEqual(L.lint_all(self.dir), {"L-200": []})

    def test_refusals(self):
        code, _, err = self.version("2.40 tokens/s", "2026-12-01 09:00", "--why", "older than the current one")
        self.assertEqual(code, 1)
        self.assertIn("later than the current version", err)
        code, _, err = self.log("add-version", "L-200", "--why", "same again", "--method", "Pi")
        self.assertEqual(code, 1)
        self.assertIn("Nothing changed", err)
        code, _, err = self.log("add-version", "L-200", "--value", "2.40 tokens/s", "--why", "claim not updated")
        self.assertEqual(code, 1)
        self.assertIn("The claim still says 2.32", err)
        code, _, err = self.log("add-version", "L-999", "--value", "1 tokens/s", "--why", "no such finding")
        self.assertEqual(code, 1)
        self.assertIn("No finding L-999", err)
        self.assertEqual(self.read("L-200")["value"], "2.32 tokens/s")
        self.assertNotIn("history", self.read("L-200"))

    def test_an_open_question_becomes_a_dead_end(self):
        code, _, err = self.log("new", "--group", "proc", "--kind", "open question", "--title",
                                "Can the Pi GPU run the model", "--method", "Pi", "--claim",
                                "Not known yet whether the V3D GPU can run the model", "--thread-title", "GPU")
        self.assertEqual(code, 0, err)
        code, out, err = self.log("add-version", "L-201", "--kind", "dead end", "--replaced-by", "200",
                                  "--why", "no driver for compute", "--claim", "The V3D GPU can't run the model")
        self.assertEqual((code, out.strip()), (0, "L-201 updated"), err)
        f = self.read("L-201")
        self.assertEqual((f["kind"], f["status"], f["value"], f["replaced_by"]), ("dead end", "dead end", "Dead end", "L-200"))
        self.assertEqual(f["history"][0]["value"], "Open")

    def test_a_version_written_meanwhile_is_kept(self):
        real, done = LOG._checksum, []

        def meanwhile(path):
            if not done:               # another session adds a version between our read and our write
                done.append(1)
                f = {k: v for k, v in F.read_finding(path).items() if k not in ("checksum", "file")}
                f["history"] = [{"date": f["date"], "value": f["value"], "method": "Pi", "why": "first run"}]
                f.update(value="2.33 tokens/s", claim="Qwen3.5 9B on 4 Pis writes 2.33 tokens/s with 3 cores",
                         date="2026-12-03 23:11", why="thread test")
                F.write_finding(f, path.parent)
            return real(path)

        with mock.patch.object(LOG, "_checksum", meanwhile):
            code, _, err = self.version("2.54 tokens/s", "2026-12-04 06:41", "--why", "clock test")
        self.assertEqual(code, 0, err)
        self.assertEqual([h["value"] for h in self.read("L-200")["history"]], ["2.32 tokens/s", "2.33 tokens/s"])


class FindAndLintTest(LogCase):
    def test_every_word_must_match_in_any_case(self):
        self.new("Qwen 9B speed on 4 Pis", "2.32 tokens/s", "--tags", "function calling")
        self.log("new", "--group", "voice", "--kind", "decision", "--title", "Voice control starts switched off",
                 "--method", "Decided", "--claim", "Voice changes are off by default", "--thread-title", "Voice")
        code, out, _ = self.log("find", "QWEN", "pis")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("L-200  2.32 tokens/s"), out)
        self.assertIn("1 finding.", out)
        self.assertNotIn("L-201", out)
        self.assertIn("L-201  Decided", self.log("find", "l-201")[1])
        self.assertIn("L-200", self.log("find", "function", "calling")[1])
        self.assertIn("No finding matches 'qwen voice'", self.log("find", "qwen voice")[1])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(LOG.main(["find", "voice", "--dir", str(self.dir)]), 0)    # --dir after the command
        self.assertIn("L-201", out.getvalue())

    def test_lint_command(self):
        self.new()
        code, out, _ = self.log("lint")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "lint: clean"))
        F.write_finding(sample("L-201", "Speed with no unit", kind="measured", value="fast"), self.dir)
        code, out, _ = self.log("lint")
        self.assertEqual(code, 1)
        self.assertIn("ERROR   L-201", out)


if __name__ == "__main__":
    unittest.main()

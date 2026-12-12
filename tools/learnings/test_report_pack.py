"""Tests for tools/learnings/report_pack.py. Temp folders only: never the live docs/learnings/.

    python3 -m unittest discover -s tools/learnings -t .
"""
import contextlib
import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from unittest import mock

from tools.learnings import findings as F
from tools.learnings import report_pack as R

SVG_NS = "{http://www.w3.org/2000/svg}"


def finding(fid, **kw):
    f = {"id": fid, "group": "models", "kind": "measured", "title": f"Title of {fid}", "value": "5 runs",
         "method": "Pi", "claim": f"Claim of {fid}: 5 runs", "date": "2026-12-04 10:00", "status": "current",
         "written_by": "Claude Opus 5.5 (test thread)", "thread": {"title": "Test thread", "date": "2026-12-04"}}
    f.update(kw)
    return f


class PackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root, self.ev, self.out, self.marks = t / "findings", t / "ev", t / "pack", t / "marks.json"
        (self.ev / "sub").mkdir(parents=True)
        self.root.mkdir()
        (self.ev / "runs.csv").write_text("run,score\n1,46\n2,45\n")
        (self.ev / "sub" / "runs.csv").write_text("run,score\n3,44\n")
        (self.ev / "notes.md").write_text("# notes\n")
        (self.ev / "big.json").write_text(json.dumps({"rows": list(range(100))}) + "\n")  # ~400 bytes
        (self.ev / "quiz.csv").write_text("q\n(A) one (B) two (C) three\n")        # a pasted test question
        ev = lambda name: {"label": name, "path": str(self.ev / name)}             # noqa: E731
        self.seed = [
            finding("L-001", report="rationale", method="Simulated", value="46 of 50",
                    claim="Decision tree: 46 of 50 on the action set", noticed_by='Hung: "why 47?"',
                    why="answer key v2", note="Simulated answer key.",
                    evidence=[ev("runs.csv"), ev("notes.md"), ev("sub/runs.csv")],
                    history=[{"date": "2026-12-04 03:11", "value": "47 of 50", "method": "Simulated",
                              "why": "first answer key"}],
                    chart={"caption": "Simulated answer key v2, 50 questions.", "unit": " of 50", "max": 50,
                           "bars": [["Decision tree", 46, "hi"], ["Qwen3.5 27B", 45],
                                    ['Always "hold" & <stop>', 20, "base"]]},
                    body="Does tier 2 need a language model?"),
            finding("L-002", report="data", method="Calculated", group="cluster",
                    evidence=[ev("big.json"), {"label": "gone", "path": str(self.ev / "missing.csv")}]),
            finding("L-003", group="proc"),
            finding("L-004", report="evidence", group="fred"),
            finding("L-005", written_by="GPT-6 Luna (voice thread)", group="voice", noticed_by="",
                    history=[{"date": "2026-12-02 09:00", "value": "3 runs", "why": "first try"},
                             {"date": "2026-12-03 09:00", "value": "4 runs", "why": "rerun",
                              "noticed_by": "the lead's check of the log"}]),
            finding("L-006", report="evidence", group="pis", evidence=[ev("quiz.csv")]),
            finding("L-007", report="data", note="see ~/.claude/notes for more"),          # private path
        ]
        for f in self.seed:
            F.write_finding(f, root=self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, marks=None):
        if marks is not None:
            self.marks.write_text(json.dumps({"marks": marks}))
        return R.build(self.out, findings_dir=self.root, marks_path=self.marks, now=datetime(2026, 12, 4, 15, 0))

    def text(self):
        return (self.out / "report-pack.md").read_text(encoding="utf-8")

    def block(self, fid):
        """The markdown of one pick, from its heading to the next heading."""
        t = self.text()
        start = t.index(f"#### {fid} ")
        nxt = [i for i in (t.find("\n#", start + 1),) if i > 0]
        return t[start:nxt[0] if nxt else len(t)]


class Picks(PackTest):
    def test_without_marks_the_suggestions_are_the_picks(self):
        r = self.build()
        self.assertEqual(sorted(r["picks"]), ["L-001", "L-002", "L-004", "L-006"])
        self.assertIn("L-007", [fid for fid, _ in r["held"]])                  # private path: held back
        t = self.text()
        self.assertIn("no marks file yet", t.lower())
        self.assertNotIn("#### L-003", t)
        self.assertNotIn("#### L-007", t)
        self.assertIn("## Held back", t)
        self.assertLess(t.index("## Rationale"), t.index("#### L-001"))
        self.assertLess(t.index("## Data (20"), t.index("#### L-002"))
        self.assertLess(t.index("### Pi cluster"), t.index("#### L-002"))

    def test_marks_pick_remove_and_keep(self):
        sums = {f["id"]: f["checksum"] for f in F.load_all(self.root)}
        base = {"flag": False, "changed": None, "by": "marker-login-xyz", "at": 1764860000, "checksum": None}
        r = self.build({
            "L-001": {**base, "keep": True, "flag": True, "pick": None, "changed": False, "checksum": sums["L-001"]},
            "L-002": {**base, "keep": True, "pick": None, "changed": True},           # kept, changed since
            "L-003": {**base, "keep": False, "pick": True},                            # Hung picked it
            "L-004": {**base, "keep": False, "pick": False},                           # Hung removed it
            "L-006": {**base, "keep": True, "pick": None, "checksum": "000000000000"},  # file changed since
        })
        self.assertEqual(sorted(r["picks"]), ["L-001", "L-002", "L-003", "L-006"])
        self.assertEqual(r["removed"], ["L-004"])
        t = self.text()
        self.assertNotIn("#### L-004", t)
        self.assertIn("Hung removed 1 suggestion: L-004", t)
        self.assertLess(t.index("## Picked by Hung, no pillar suggested"), t.index("#### L-003"))
        self.assertIn("Hung picked it for the report", self.block("L-003"))
        self.assertIn("Kept by Hung: yes (last marked ", self.block("L-001"))
        self.assertIn("**Flagged** by Hung: check it before using it.", self.block("L-001"))
        self.assertNotIn("Flagged", self.block("L-003"))
        self.assertIn("needs Keep again", self.block("L-002"))
        self.assertIn("needs Keep again", self.block("L-006"))
        self.assertIn("Hung kept 1 of the 4; 2 more were kept but have changed since", t)
        self.assertNotIn("marker-login-xyz", t)                                    # `by` is never shown

    def test_marks_are_read_defensively(self):
        def load(doc):
            self.marks.write_text(doc if isinstance(doc, str) else json.dumps(doc))
            return R.load_marks(self.marks)
        m, _ = load({"marks": {"L-001": {"keep": {"on": True}, "pick": {"on_": 0}, "flag": {"on_": "true"}}}})
        self.assertEqual((m["L-001"]["keep"], m["L-001"]["pick"], m["L-001"]["flag"]), (True, False, True))
        m, _ = load({"marks": [{"id": "L-002", "mark": "keep", "on_": 1}, {"id": "L-002", "mark": "pick", "on": None}]})
        self.assertEqual((m["L-002"]["keep"], m["L-002"]["pick"]), (True, None))
        m, _ = load({"L-003": {"keep": "true"}, "synced": "2026-12-04T10:00:00"})   # no "marks" wrapper
        self.assertEqual(list(m), ["L-003"])
        self.assertTrue(m["L-003"]["keep"])
        m, line = load("{not json")
        self.assertEqual(m, {})
        self.assertIn("could not be read", line)
        self.marks.unlink()
        self.assertEqual(R.load_marks(self.marks)[0], {})
        f = {"checksum": "abc"}
        self.assertTrue(R.is_kept(f, {"keep": True, "checksum": "abc"}))
        self.assertFalse(R.is_kept(f, {"keep": True, "checksum": "abd"}))
        self.assertFalse(R.is_kept(f, {"keep": True, "changed": True}))


class Content(PackTest):
    def test_simulated_and_calculated_are_labelled(self):
        self.build()
        self.assertIn("- **46 of 50** · **Simulated**: from simulated data, not measured", self.block("L-001"))
        self.assertIn("**Calculated**: worked out, not measured", self.block("L-002"))
        self.assertIn("| **Simulated** |", self.text())                           # the figures table

    def test_history_evidence_and_body(self):
        self.build()
        b = self.block("L-001")
        self.assertIn("4 Dec 03:11 · 47 of 50 (Simulated) · first answer key", b)
        self.assertIn('4 Dec 10:00 · 46 of 50 (Simulated), now · answer key v2 · noticed by Hung: "why 47?"', b)
        self.assertIn(f"`{self.ev / 'notes.md'}`", b)
        self.assertIn("copied as `data/L-001-runs.csv`", b)
        self.assertIn("> Does tier 2 need a language model?", b)
        self.assertIn("one version so far", self.block("L-004"))

    def test_svg_is_safe_valid_print_xml(self):
        r = self.build()
        self.assertEqual(r["figures"], {"L-001": "figures/L-001.svg"})               # only L-001 has bars
        raw = (self.out / "figures" / "L-001.svg").read_text(encoding="utf-8")
        root = ET.fromstring(raw.encode("utf-8"))
        self.assertEqual(root.tag, SVG_NS + "svg")
        for el in root.iter():
            self.assertNotIn(el.tag.replace(SVG_NS, ""), ("script", "style", "foreignObject", "image", "a"))
            self.assertNotIn("style", el.attrib)
            self.assertFalse([a for a in el.attrib if a.lower().startswith("on") or a.endswith("href")])
        self.assertNotIn("<script", raw.lower())
        self.assertNotIn("http://", raw.replace('xmlns="http://www.w3.org/2000/svg"', ""))
        self.assertEqual(root.find(SVG_NS + "rect").get("fill"), "#ffffff")
        words = " ".join(t for el in root.iter(SVG_NS + "text") for t in el.itertext())
        for want in ("L-001 · Title of L-001", "Simulated", "Decision tree", "46 of 50", 'Always "hold" & <stop>',
                     "20 of 50 · baseline", "Simulated answer key v2, 50 questions."):
            self.assertIn(want, words)

    def test_svg_handles_negative_and_bad_bars(self):
        f = finding("L-050", chart={"caption": "c", "unit": "%", "bars": [["drop", -8.5, "hi"], ["zero", 0],
                                                                          ["bad", "x"], ["flag", True]]})
        root = ET.fromstring(R.svg_figure(f).encode("utf-8"))
        words = " ".join(t for el in root.iter(SVG_NS + "text") for t in el.itertext())
        self.assertIn("-8.5%", words)
        self.assertNotIn("bad", words)
        self.assertEqual(len(list(root.iter(SVG_NS + "path"))), 1)                  # a zero bar draws nothing
        self.assertIsNone(R.svg_figure(finding("L-051")))


class Data(PackTest):
    def test_data_copies_and_what_is_not_copied(self):
        with mock.patch.object(R, "DATA_MAX", 200):
            r = self.build()
        self.assertEqual(sorted(c["file"] for c in r["copies"]), ["data/L-001-runs-2.csv", "data/L-001-runs.csv"])
        self.assertEqual((self.out / "data" / "L-001-runs.csv").read_bytes(), (self.ev / "runs.csv").read_bytes())
        self.assertFalse((self.out / "data" / "L-001-notes.md").exists())            # not a data file
        why = {Path(s["src"]).name: s["why"] for s in r["skipped"]}
        self.assertIn("over the 200 bytes limit", why["big.json"])
        self.assertIn("not found", why["missing.csv"])
        self.assertIn("privacy check", why["quiz.csv"])
        self.assertFalse((self.out / "data" / "L-006-quiz.csv").exists())
        t = self.text()
        self.assertIn(f"| `data/L-001-runs.csv` | L-001 | 20 bytes | `{self.ev / 'runs.csv'}` |", t)
        self.assertIn("Not copied:", t)

    def test_rerun_removes_only_its_own_files(self):
        self.build()
        self.assertTrue((self.out / "figures" / "L-001.svg").exists())
        (self.out / "figures" / "hand-made.svg").write_text("<svg/>")
        (self.out / "keep-me.txt").write_text("mine")
        self.build({"L-001": {"keep": False, "flag": False, "pick": False}})           # Hung removes L-001
        self.assertFalse((self.out / "figures" / "L-001.svg").exists())
        self.assertFalse((self.out / "data" / "L-001-runs.csv").exists())
        self.assertTrue((self.out / "figures" / "hand-made.svg").exists())
        self.assertTrue((self.out / "keep-me.txt").exists())


class AiUse(PackTest):
    def test_counts(self):
        findings = F.load_all(self.root)
        sums = {f["id"]: f["checksum"] for f in findings}
        marks = {"L-001": {"keep": True, "checksum": sums["L-001"]}, "L-002": {"keep": True, "changed": True},
                 "L-005": {"flag": True}}
        picks, _, _ = R.select(findings, marks)
        a = R.ai_use(findings, marks, picks)
        self.assertEqual(a["findings"], 7)
        self.assertEqual(a["writers"], {"Claude Opus 5.5": [6, 1, 4], "GPT-6 Luna": [1, 0, 0]})
        self.assertEqual((a["by_model"], a["kept"], a["kept_picks"], a["rekeep"], a["flagged"]), (7, 1, 1, 1, 1))
        self.assertEqual((a["corrections"], a["corrected"]), (3, 2))
        self.assertEqual(dict(a["noticed"]), {"Hung": 1, "a model": 1, "not recorded": 1})
        self.assertEqual((a["first"], a["last"]), ("2026-12-02", "2026-12-04"))

    def test_counts_in_the_pack(self):
        self.build()
        t = self.text()
        self.assertIn("## AI-use counts", t)
        self.assertIn("| Claude Opus 5.5 | 6 | 0 | 4 |", t)
        self.assertIn("Corrections: 3 in 2 findings", t)
        self.assertIn("Who noticed them: Hung 1 · a model 1 · not recorded 1.", t)

    def test_who_noticed(self):
        cases = {
            'Hung, 10:17: "but the table says 3 cores at 1500 wrote the most words?"': "Hung",
            'Hung: "is the model slower?"': "Hung",                     # quoted words don't count
            "the answer-key council, with Hung's answers": "Hung with a model",
            "the CPU thread's notebook": "a model",
            "the lead's warm runs between council rounds": "a model",
            "Isaac at the machine": "a teammate",
            "the unit test": "other",
            "": "not recorded",
            None: "not recorded",
        }
        for text, want in cases.items():
            self.assertEqual(R.noticer_kind(text), want, text)
        self.assertEqual(R.writer_name("Claude Opus 5.5 (Pi 4 CPU thread)"), "Claude Opus 5.5")
        self.assertEqual(R.writer_name(""), "not recorded")


class Cli(PackTest):
    def test_main_writes_the_pack(self):
        buf = io.StringIO()
        with mock.patch.object(F, "FINDINGS_DIR", self.root), contextlib.redirect_stdout(buf):
            code = R.main([str(self.out), "--marks", str(self.marks)])
        self.assertEqual(code, 0)
        self.assertIn("Report pack: 4 picks, 1 figure, 3 data files", buf.getvalue())
        self.assertTrue((self.out / "report-pack.md").exists())


if __name__ == "__main__":
    unittest.main()

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import tex_authorship_audit as audit  # noqa: E402

REVIEW = '% authorship-review: {"version":1,"status":"revised","by":"Me","color":"#112233","hash":"' + "b" * 64 + '"}'
DOC = "\n".join([
    "\\documentclass{article}",
    "\\begin{document}",
    "These are my own five words.",
    "%[&AI: Claude]",
    REVIEW,
    "Three AI words.",
    "%[/&AI: Claude]",
    "%[@Jane Doe]",
    "Two coauthor.",
    "%[/@Jane Doe]",
    "% a comment that must not count",
    "\\end{document}",
])


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


class ParseTests(unittest.TestCase):
    def test_counts_by_kind(self):
        r = audit.parse(DOC)
        self.assertEqual(r["words"]["ai"], 3)
        self.assertEqual(r["words"]["human_coauthor"], 2)
        self.assertEqual(r["words"]["owner"], 6)  # "These are my own five words" + "article"
        self.assertEqual(r["passages"], {"ai": 1, "human_coauthor": 1, "reference": 0})
        self.assertEqual(r["ai_tool_labels"], {"AI: Claude": 1})
        self.assertEqual(r["ai_review_status"], {"reviewed": 0, "revised": 1, "unreviewed": 0})
        self.assertEqual(r["marker_problems"], [])

    def test_coauthor_names_hashed_by_default(self):
        labels = audit.parse(DOC)["coauthor_labels"]
        self.assertTrue(all(k.startswith("sha256:") for k in labels))
        self.assertIn("Jane Doe", audit.parse(DOC, include_names=True)["coauthor_labels"])

    def test_problems(self):
        r = audit.parse("%[/&AI: Claude]\n%[&AI: X]\ntext")
        self.assertEqual(len(r["marker_problems"]), 2)


class GitTests(unittest.TestCase):
    def test_removal_commit_and_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q")
            git(root, "config", "user.email", "t@example.invalid")
            git(root, "config", "user.name", "t")
            (root / "main.tex").write_text(DOC, encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-qm", "draft with authorship")
            clean = "\n".join(l for l in DOC.splitlines() if not l.lstrip().startswith(("%[", "% authorship-")))
            (root / "main.tex").write_text(clean, encoding="utf-8")
            git(root, "commit", "-qam", "Removed Authorship for submission")
            report = audit.build_report(root, timeline_limit=5)
            self.assertEqual(report["current"]["words"]["ai"], 0)
            before = report["before_authorship_removal"]
            self.assertIsNotNone(before)
            self.assertEqual(before["declarations"]["words"]["ai"], 3)
            self.assertEqual(len(report["timeline"]), 2)
            self.assertEqual(report["timeline"][0]["ai_words"], 3)
            self.assertNotIn("Three AI words", json.dumps(report))


if __name__ == "__main__":
    unittest.main()

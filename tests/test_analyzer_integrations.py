import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ZERO = "0" * 64


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def write_vscode_log(path, events):
    """Write events the way extension.js does: JSON.stringify insertion order, hash chain."""
    prev, lines = ZERO, []
    for fields in events:
        e = {"schema": "writing-provenance/v1", "observed_at_utc": "2026-12-01T00:00:00Z", "event_id": "x", **fields,
             "previous_event_hash": prev}
        e["event_hash"] = hashlib.sha256(json.dumps(e, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        prev = e["event_hash"]
        lines.append(json.dumps(e, separators=(",", ":"), ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class AnalyzerIntegrationTest(unittest.TestCase):
    def test_report_includes_latex_and_editor_signals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            for name in ("analyze_research_evidence.py", "tex_authorship_audit.py"):
                shutil.copy(REPO / "scripts" / name, root / "scripts" / name)
            git(root, "init", "-q")
            git(root, "config", "user.email", "t@example.invalid")
            git(root, "config", "user.name", "t")
            (root / "paper.tex").write_text("Mine mine mine.\n%[&AI: Claude]\nAI text here.\n%[/&AI: Claude]\n", encoding="utf-8")
            git(root, "add", "paper.tex")
            git(root, "commit", "-qm", "draft")
            (root / "paper.tex").write_text("Mine mine mine.\nAI text here.\n", encoding="utf-8")
            git(root, "commit", "-qam", "Removed Authorship")
            store = root / ".writing-provenance"
            store.mkdir()
            write_vscode_log(store / "vscode-events.jsonl", [
                {"event_type": "editor_environment_observed", "evidence_class": "environment_observed",
                 "editor_app": "Visual Studio Code", "editor_builtin_ai": None,
                 "ai_extensions_installed": [{"id": "anthropic.claude-code", "tool": "claude-code", "active": True}],
                 "companion_extensions": [{"id": "odv-hu.tex-authorship", "name": "tex-authorship", "installed": True, "active": True},
                                          {"id": "inlinr.inlinr-vscode", "name": "inlinr", "installed": True, "active": False}]},
                {"event_type": "document_changed", "evidence_class": "editor_observed", "path": "overleaf:Paper/main.tex",
                 "document_source": "overleaf-workshop-remote", "changed_ranges": [
                     {"shape": "bulk_insert", "inserted_characters": 120, "declared_authorship": ["ai"]},
                     {"shape": "typed", "inserted_characters": 1}]},
            ])
            out = subprocess.run(["python3", "scripts/analyze_research_evidence.py", "--tex-timeline", "5"],
                                 cwd=root, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            audit = json.loads((root / "public-evidence" / "research-evidence-audit.json").read_text())
            self.assertTrue(audit["verdict"].startswith("AI-ASSISTED TEXT DECLARED"), audit["verdict"])
            self.assertIn("before markers were removed", audit["verdict"])
            sig = audit["editor_signals"]
            self.assertEqual(sig["edit_shapes"], {"bulk_insert": 1, "typed": 1})
            self.assertEqual(sig["document_sources"], {"overleaf-workshop-remote": 1})
            self.assertEqual(sig["latest_environment"]["companions"]["inlinr"], "installed")
            report = (root / "public-evidence" / "research-evidence-report.md").read_text()
            self.assertIn("## 5. LaTeX authorship declarations", report)
            self.assertNotIn("AI text here", report + json.dumps(audit))


if __name__ == "__main__":
    unittest.main()

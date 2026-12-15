import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import text_fingerprint as tf  # noqa: E402
import ai_attribution  # noqa: E402

ZERO = "0" * 64
AI_TEXT = ("Dual gradient matching aligns the gradients of the selected subset with those of the full "
           "training set while enforcing a fairness constraint on every group.")
MINE = "We wrote this introduction ourselves and it describes the experimental setting in plain words."
SAMPLES = [
    "Hello, World! \\textbf{Bold} 50% % comment\nnext_line café",
    "Ünïcödé ﬁ ligature and \\cite{key} text\\% with escaped percent and \\begin{equation} x_1 \\end{equation}",
    AI_TEXT,
]


def write_chain(path, events, sort):
    prev, lines = ZERO, []
    for fields in events:
        e = {"schema": "t", "observed_at_utc": "2026-12-15T00:00:00Z", "event_id": "x", **fields, "previous_event_hash": prev}
        e["event_hash"] = hashlib.sha256(json.dumps(e, sort_keys=sort, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        prev = e["event_hash"]
        lines.append(json.dumps(e, sort_keys=sort, separators=(",", ":"), ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class FingerprintTests(unittest.TestCase):
    def test_python_and_javascript_agree(self):
        js = ("const c=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
              "console.log(JSON.stringify(s.map(t=>[c.words(t),c.shingles(t)])))")
        out = subprocess.run(["node", "-e", js, str(REPO / "vscode-provenance" / "classify.js"), json.dumps(SAMPLES)],
                             capture_output=True, text=True, check=True).stdout
        for text, (w, sh) in zip(SAMPLES, json.loads(out)):
            self.assertEqual(tf.words(text), w, text)
            self.assertEqual(tf.shingles(text), sh, text)

    def test_coverage(self):
        sh = set(tf.shingles(AI_TEXT))
        doc = MINE + "\n" + AI_TEXT
        covered, total = tf.covered_words(doc, sh)
        self.assertEqual(covered, len(tf.words(AI_TEXT)))
        self.assertEqual(total, len(tf.words(doc)))
        reworded = AI_TEXT.replace("aligns", "matches").replace("fairness", "parity").replace("selected", "chosen")
        self.assertLess(tf.covered_words(reworded, sh)[0], covered)

    def test_no_text_in_fingerprints(self):
        self.assertTrue(all(len(h) == 16 and all(c in "0123456789abcdef" for c in h) for h in tf.shingles(AI_TEXT)))


class ClaudeHookTests(unittest.TestCase):
    def run_hook(self, root, payload):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root)}
        return subprocess.run([sys.executable, str(REPO / "integrations/claude-code/record_ai_edit.py")],
                              input=json.dumps(payload), text=True, capture_output=True, env=env)

    def test_records_fingerprints_only_with_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            shutil.copy(REPO / "scripts/text_fingerprint.py", root / "scripts")
            payload = {"session_id": "s1", "tool_name": "Edit",
                       "tool_input": {"file_path": str(root / "paper/main.tex"), "old_string": "x", "new_string": AI_TEXT}}
            r = self.run_hook(root, payload)
            self.assertEqual(r.returncode, 0)
            self.assertFalse((root / ".writing-provenance/claude-code-events.jsonl").exists())
            (root / ".writing-provenance").mkdir()
            (root / ".writing-provenance/consent.json").write_text("{}")
            self.assertEqual(self.run_hook(root, payload).returncode, 0)
            self.assertEqual(self.run_hook(root, {**payload, "tool_name": "Write", "tool_input": {"file_path": "/etc/outside.tex", "content": AI_TEXT}}).returncode, 0)
            raw = (root / ".writing-provenance/claude-code-events.jsonl").read_text()
            events = [json.loads(l) for l in raw.splitlines()]
            self.assertEqual(len(events), 1)  # the outside-project write is ignored
            self.assertEqual(events[0]["path"], "paper/main.tex")
            self.assertEqual(events[0]["new_text_shingles"], tf.shingles(AI_TEXT))
            self.assertNotIn("gradients", raw)

    def test_bad_input_never_fails(self):
        r = subprocess.run([sys.executable, str(REPO / "integrations/claude-code/record_ai_edit.py")], input="not json", text=True, capture_output=True)
        self.assertEqual(r.returncode, 0)

    def test_settings_merge_keeps_existing_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".claude").mkdir()
            (root / ".claude/settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]},
                "hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}]}}))
            cmd = [sys.executable, str(REPO / "scripts/install_claude_code_hook.py"), "--root", str(root),
                   "--hook-source", str(REPO / "integrations/claude-code/record_ai_edit.py")]
            subprocess.run(cmd, check=True, capture_output=True)
            subprocess.run(cmd, check=True, capture_output=True)  # idempotent
            s = json.loads((root / ".claude/settings.json").read_text())
            self.assertEqual(s["permissions"], {"allow": ["Bash(ls)"]})
            self.assertEqual(len(s["hooks"]["PostToolUse"]), 2)
            self.assertTrue((root / ".claude/hooks/record_ai_edit.py").is_file())


class AnalyzerAttributionTests(unittest.TestCase):
    def test_report_measures_current_ai_share(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            for name in ("analyze_research_evidence.py", "tex_authorship_audit.py", "text_fingerprint.py", "ai_attribution.py"):
                shutil.copy(REPO / "scripts" / name, root / "scripts" / name)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "paper").mkdir()
            (root / "paper/main.tex").write_text(MINE + "\n" + AI_TEXT + "\n", encoding="utf-8")
            store = root / ".writing-provenance"
            store.mkdir()
            write_chain(store / "claude-code-events.jsonl", [{"event_type": "claude_code_file_edit", "path": "paper/main.tex",
                        "new_text_shingles": tf.shingles(AI_TEXT)}], sort=True)
            write_chain(store / "vscode-events.jsonl", [{"event_type": "unsaved_buffer_changed", "changed_ranges": [
                {"shape": "bulk_insert", "attribution": "external_paste_unknown", "text_shingles": tf.shingles(MINE)}]}], sort=False)
            r = subprocess.run([sys.executable, "scripts/analyze_research_evidence.py", "--tex-timeline", "0", "--no-overleaf-autodiscover"],
                               cwd=root, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            audit = json.loads((root / "public-evidence/research-evidence-audit.json").read_text())
            cd = audit["automatic_ai_attribution"]["current_documents"]
            self.assertEqual(cd["ai_matched_words"], len(tf.words(AI_TEXT)))
            self.assertEqual(cd["matched_words_by_source"]["external_paste_unknown"], len(tf.words(MINE)))
            self.assertTrue(audit["verdict"].startswith("AI-ASSISTED TEXT RECORDED"), audit["verdict"])
            self.assertIn("Claude Code", audit["verdict"])
            report = (root / "public-evidence/research-evidence-report.md").read_text()
            self.assertIn("## 5. Automatic AI attribution", report)
            self.assertNotIn("gradients", report + json.dumps(audit))


if __name__ == "__main__":
    unittest.main()

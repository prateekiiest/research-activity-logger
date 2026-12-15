#!/usr/bin/env python3
"""Claude Code PostToolUse hook: record AI file edits as fingerprints, never text.

Installed into a research project as .claude/hooks/record_ai_edit.py and
registered in .claude/settings.json for Edit|Write|MultiEdit|NotebookEdit.
Runs only when the one-stop installer recorded consent
(.writing-provenance/consent.json). Always exits 0 so it never blocks Claude.
"""
import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ZERO = "0" * 64
TEXT_EXTS = {".tex", ".bib", ".md", ".rst", ".txt"}


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or Path.cwd()).resolve()
    store = root / ".writing-provenance"
    if not (store / "consent.json").is_file():
        return
    sys.path.insert(0, str(root / "scripts"))
    try:
        import text_fingerprint
    except ImportError:
        text_fingerprint = None

    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    raw_path = ti.get("file_path") or ti.get("notebook_path") or ""
    if tool == "Write":
        new_texts = [ti.get("content")]
    elif tool == "Edit":
        new_texts = [ti.get("new_string")]
    elif tool == "MultiEdit":
        new_texts = [e.get("new_string") for e in ti.get("edits") or [] if isinstance(e, dict)]
    elif tool == "NotebookEdit":
        new_texts = [ti.get("new_source")]
    else:
        return
    new_texts = [t for t in new_texts if isinstance(t, str)]
    try:
        rel = Path(raw_path).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return  # edits outside the project are not recorded
    if rel.startswith(".writing-provenance/") or rel.startswith(".git/"):
        return

    joined = "\n".join(new_texts)
    event = {
        "event_type": "claude_code_file_edit",
        "evidence_class": "ai_tool_observed",
        "source": "Claude Code PostToolUse hook",
        "tool_name": tool,
        "path": rel,
        "session_id": data.get("session_id") if isinstance(data.get("session_id"), str) else None,
        "new_text_sha256": hashlib.sha256(joined.encode("utf-8")).hexdigest(),
        "new_character_count": len(joined),
        "content_recorded": False,
        "interpretation": "Claude Code wrote this text into the file. Fingerprints (SHA-256 prefixes of 8-word windows) allow later overlap measurement; the text itself is not stored.",
    }
    if text_fingerprint and Path(rel).suffix.lower() in TEXT_EXTS:
        event["new_text_shingles"] = text_fingerprint.shingles(joined)

    log = store / "claude-code-events.jsonl"
    prev = ZERO
    if log.exists():
        lines = log.read_text(encoding="utf-8").splitlines()
        if lines:
            try:
                prev = json.loads(lines[-1]).get("event_hash", ZERO)
            except ValueError:
                prev = "CHAIN_READ_ERROR"
    e = {"schema": "claude-code-provenance/v1", "observed_at_utc": datetime.now(timezone.utc).isoformat(),
         "event_id": str(uuid.uuid4()), **event, "previous_event_hash": prev}
    e["event_hash"] = hashlib.sha256(json.dumps(e, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(e, sort_keys=True, ensure_ascii=False) + "\n")
    try:
        log.chmod(0o600)
    except OSError:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never interfere with Claude Code
    sys.exit(0)

#!/usr/bin/env python3
"""Register the Claude Code provenance hook in a project's .claude/settings.json (merging, never overwriting)."""
import argparse
import json
import shutil
from pathlib import Path

HOOK_CMD = 'python3 "$CLAUDE_PROJECT_DIR/.claude/hooks/record_ai_edit.py"'
MATCHER = "Edit|Write|MultiEdit|NotebookEdit"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True)
    ap.add_argument("--hook-source", required=True, help="path to integrations/claude-code/record_ai_edit.py")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    hooks_dir = root / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(a.hook_source, hooks_dir / "record_ai_edit.py")
    settings_path = root / ".claude" / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    except ValueError:
        print(f"{settings_path} is not valid JSON; not modified. Add a PostToolUse hook running: {HOOK_CMD}")
        return 1
    post = settings.setdefault("hooks", {}).setdefault("PostToolUse", [])
    if any(h.get("command") == HOOK_CMD for entry in post for h in entry.get("hooks", [])):
        print("Claude Code provenance hook already registered.")
        return 0
    post.append({"matcher": MATCHER, "hooks": [{"type": "command", "command": HOOK_CMD}]})
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print("Registered Claude Code provenance hook in .claude/settings.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

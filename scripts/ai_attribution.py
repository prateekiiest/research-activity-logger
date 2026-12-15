#!/usr/bin/env python3
"""Automatic AI attribution: how much of the current manuscript still matches recorded AI text.

Sources (all recorded automatically, nothing is written into the documents):
  claude_code            Claude Code Edit/Write tool calls (PostToolUse hook)      exact
  cursor                 Cursor Agent / Tab file edits (Cursor hooks)               exact
  ai_chat_paste          pastes whose clipboard came from an AI chat site/app        high confidence
  ai_completion_likely   block inserted at the cursor while an AI assistant was active, not a paste   heuristic
  external_paste_unknown pastes from outside the project with no known source        reported separately, not counted as AI

Each source keeps only SHA-256 prefixes of 8-word windows. A word of the current
document counts as AI-matched when it lies in a window whose fingerprint was
recorded from an AI source. Rewording AI text removes the match, so the share
measures AI text that is still (near-)verbatim, not ideas or structure.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import text_fingerprint as tf

AI_SOURCES = ("claude_code", "cursor", "ai_chat_paste", "ai_completion_likely")
LABELS = {
    "claude_code": "Claude Code edits (hook, exact)",
    "cursor": "Cursor Agent/Tab edits (hook, exact)",
    "ai_chat_paste": "Pasted from an AI chat site or app",
    "ai_completion_likely": "Inline AI completion (likely)",
    "external_paste_unknown": "External paste, source unknown (not counted as AI)",
}
SKIP_DIRS = {".git", ".writing-provenance", "node_modules", ".venv", "public-evidence"}


def collect(records_by_log):
    """records_by_log: {log name: [event dicts]} -> ({source: set(shingles)}, {source: Counter of tools}, insert counts)."""
    sets, tools, counts = defaultdict(set), defaultdict(lambda: defaultdict(int)), defaultdict(int)
    for name, records in records_by_log.items():
        for e in records:
            et = e.get("event_type", "")
            if et == "claude_code_file_edit" and e.get("new_text_shingles"):
                sets["claude_code"].update(e["new_text_shingles"]); counts["claude_code"] += 1
                tools["claude_code"]["Claude Code"] += 1
            if et in ("cursor_afterFileEdit", "cursor_afterTabFileEdit"):
                for ed in e.get("edits") or []:
                    if ed.get("new_text_shingles"):
                        sets["cursor"].update(ed["new_text_shingles"]); counts["cursor"] += 1
                        tools["cursor"]["Cursor Tab" if et.endswith("TabFileEdit") else "Cursor Agent"] += 1
            for r in e.get("changed_ranges") or []:
                src = r.get("attribution")
                if src in ("ai_chat_paste", "ai_completion_likely", "external_paste_unknown") and r.get("text_shingles"):
                    sets[src].update(r["text_shingles"]); counts[src] += 1
                    tools[src][r.get("ai_tool") or "unknown"] += 1
    return sets, tools, counts


def _documents(root, exts):
    for p in sorted(Path(root).rglob("*")):
        if p.is_file() and p.suffix.lower() in exts and not any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            yield p


def coverage(root, sets, exts=(".tex",)):
    root = Path(root).resolve()
    ai_union = set().union(*(sets.get(s, set()) for s in AI_SOURCES))
    total = 0
    per_source = defaultdict(int)
    ai_words = 0
    files = files_with_ai = 0
    for p in _documents(root, set(exts)):
        text = p.read_text(encoding="utf-8", errors="replace")
        files += 1
        c, n = tf.covered_words(text, ai_union)
        total += n
        ai_words += c
        files_with_ai += 1 if c else 0
        for src in list(AI_SOURCES) + ["external_paste_unknown"]:
            if sets.get(src):
                per_source[src] += tf.covered_words(text, sets[src])[0]
    return {"files_scanned": files, "files_with_ai_matches": files_with_ai, "total_words": total,
            "ai_matched_words": ai_words, "ai_matched_share": round(ai_words / total, 4) if total else None,
            "matched_words_by_source": dict(per_source)}


def build(root, records_by_log, exts=(".tex",)):
    sets, tools, counts = collect(records_by_log)
    cov = coverage(root, sets, exts)
    return {
        "schema": "ai-attribution/v1",
        "document_extensions": list(exts),
        "recorded_inserts_by_source": dict(counts),
        "ai_tools_by_source": {k: dict(v) for k, v in tools.items()},
        "current_documents": cov,
        "interpretation": ("Matched words are words of the current documents that lie in an 8-word window whose fingerprint "
                           "was recorded entering the project from an AI source. Reworded AI text no longer matches; text that "
                           "entered through unobserved channels (other editors, other machines, retyping) is not attributed. "
                           "'Inline AI completion (likely)' is a heuristic. Sources may overlap, so per-source counts can sum to "
                           "more than the total."),
    }


def render_markdown(r):
    c = r["current_documents"]
    pct = lambda v: "n/a" if v is None else f"{v * 100:.1f}%"
    lines = [f"- Documents scanned ({', '.join(r['document_extensions'])}): {c['files_scanned']}; with AI matches: {c['files_with_ai_matches']}",
             f"- **AI-matched words: {c['ai_matched_words']} of {c['total_words']} ({pct(c['ai_matched_share'])})**", "",
             "| Source | Recorded inserts | Matched words now | Tools |", "|---|---:|---:|---|"]
    for src in list(AI_SOURCES) + ["external_paste_unknown"]:
        n = r["recorded_inserts_by_source"].get(src, 0)
        if not n and src not in AI_SOURCES:
            continue
        tools = ", ".join(f"{k} ({v})" for k, v in sorted(r["ai_tools_by_source"].get(src, {}).items())) or "—"
        lines.append(f"| {LABELS[src]} | {n} | {c['matched_words_by_source'].get(src, 0)} | {tools} |")
    lines += ["", r["interpretation"]]
    return "\n".join(lines)


def main(argv=None):
    sys_path = Path(__file__).resolve().parent
    import sys
    sys.path.insert(0, str(sys_path))
    import analyze_research_evidence as are
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ext", action="append", default=None, help="document extension to scan (default .tex; repeatable)")
    ap.add_argument("--json", metavar="PATH")
    a = ap.parse_args(argv)
    logs = {n: are.verify_log(p, o)["records"] for n, (p, o) in are.LOGS.items()}
    r = build(are.ROOT, logs, tuple(a.ext or [".tex"]))
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(render_markdown(r))


if __name__ == "__main__":
    main()

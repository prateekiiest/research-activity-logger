#!/usr/bin/env python3
"""Summarize TeX Authorship declarations (AI / co-author / reference passages) in LaTeX sources.

Reads the comment markers written by the TeX Authorship VS Code extension
(https://github.com/odv-hu/tex-authorship):

    %[&AI: Claude]        ...  %[/&AI: Claude]        AI-origin passage
    %[@Co-author name]    ...  %[/@Co-author name]    human co-author passage
    %[*Reference]         ...  %[/*Reference]         reference / quoted passage
    % authorship-review: {"version":1,"status":"reviewed"|"revised",...}

Text outside a marked passage counts as the document owner's own text.

The markers are *self-declarations* made by the writer. This audit reports what
was declared; it cannot detect undeclared AI text and does not verify review
fingerprints. No document text is written to the output: only counts, AI tool
labels and (optionally) hashed co-author labels.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

MARKER_RE = re.compile(r"^\s*%\[(/?)([@&*])([^\]\r\n]+)\]\s*$")
REVIEW_RE = re.compile(r"^\s*%\s*authorship-review:\s*(.*)$")
SOURCE_RE = re.compile(r"^\s*%\s*authorship-source:")
WORD_RE = re.compile(r"[^\W\d_](?:[\w'-]*\w)?", re.UNICODE)
# Commands whose arguments are keys/names, not prose: drop command and arguments.
KEY_ARG_RE = re.compile(r"\\(?:documentclass|usepackage|RequirePackage|begin|end|label|ref|eqref|autoref|cref|Cref|cite[a-zA-Z]*|nocite|input|include|includegraphics|bibliography|bibliographystyle|addbibresource|url|href)\*?(?:\[[^\]]*\])*(?:\{[^}]*\})?")
COMMAND_RE = re.compile(r"\\[A-Za-z@]+\*?")
KINDS = {"&": "ai", "@": "human_coauthor", "*": "reference"}
ALL_KINDS = ("owner", "ai", "human_coauthor", "reference")
REMOVAL_GREP = "Removed Authorship"
SKIP_DIRS = {".git", ".writing-provenance", "node_modules", ".venv", "public-evidence"}


def _strip_comment(line):
    """Drop an unescaped LaTeX comment so commented-out text is not counted."""
    out, prev = [], ""
    for ch in line:
        if ch == "%" and prev != "\\":
            break
        out.append(ch)
        prev = ch
    return "".join(out)


def _measure(line):
    body = COMMAND_RE.sub(" ", KEY_ARG_RE.sub(" ", _strip_comment(line)))
    chars = sum(1 for ch in body if not ch.isspace() and ch not in "{}")
    return chars, len(WORD_RE.findall(body))


def _label_id(label):
    return "sha256:" + hashlib.sha256(label.encode("utf-8")).hexdigest()[:12]


def parse(text, include_names=False):
    """Return per-kind counts and passage metadata for one LaTeX source text."""
    chars, words = Counter(), Counter()
    passages = Counter()
    ai_labels = Counter()
    coauthor_labels = Counter()
    reviews = Counter()
    problems = []
    stack = []
    pending_review_for = None
    for n, line in enumerate(text.splitlines(), 1):
        m = MARKER_RE.match(line)
        if m:
            close, prefix, label = m.group(1) == "/", m.group(2), m.group(3).strip()
            key = prefix + label
            if not close:
                kind = KINDS[prefix]
                stack.append({"key": key, "kind": kind, "line": n, "reviewed": None})
                passages[kind] += 1
                if kind == "ai":
                    ai_labels[label] += 1
                    pending_review_for = stack[-1]
                elif kind == "human_coauthor":
                    coauthor_labels[label if include_names else _label_id(label)] += 1
                continue
            idx = next((i for i in range(len(stack) - 1, -1, -1) if stack[i]["key"] == key), None)
            if idx is None:
                problems.append({"line": n, "problem": "closing marker without matching opening marker"})
                continue
            for unclosed in stack[idx + 1:]:
                problems.append({"line": unclosed["line"], "problem": "passage not closed before an enclosing passage closed"})
            closed = stack[idx]
            if closed["kind"] == "ai":
                reviews[closed["reviewed"] or "unreviewed"] += 1
            del stack[idx:]
            pending_review_for = None
            continue
        r = REVIEW_RE.match(line)
        if r:
            try:
                data = json.loads(r.group(1))
                status = data.get("status") if data.get("version") == 1 else None
            except (ValueError, AttributeError):
                status = None
            if status in ("reviewed", "revised") and pending_review_for is not None:
                pending_review_for["reviewed"] = status
            else:
                problems.append({"line": n, "problem": "review metadata not directly after an AI opening marker or not valid version 1 data"})
            pending_review_for = None
            continue
        if SOURCE_RE.match(line):
            continue
        pending_review_for = None
        kind = stack[-1]["kind"] if stack else "owner"
        c, w = _measure(line)
        chars[kind] += c
        words[kind] += w
    for unclosed in stack:
        problems.append({"line": unclosed["line"], "problem": "passage never closed"})
        if unclosed["kind"] == "ai":
            reviews[unclosed["reviewed"] or "unreviewed"] += 1
    return {
        "characters": {k: chars[k] for k in ALL_KINDS},
        "words": {k: words[k] for k in ALL_KINDS},
        "passages": {k: passages[k] for k in ALL_KINDS if k != "owner"},
        "ai_tool_labels": dict(sorted(ai_labels.items())),
        "coauthor_labels": dict(sorted(coauthor_labels.items())),
        "ai_review_status": {k: reviews[k] for k in ("reviewed", "revised", "unreviewed")},
        "marker_problems": problems,
    }


def _merge(total, part):
    for field in ("characters", "words", "passages", "ai_tool_labels", "coauthor_labels", "ai_review_status"):
        for k, v in part[field].items():
            total[field][k] = total[field].get(k, 0) + v
    total["marker_problem_count"] += len(part["marker_problems"])


def _share(counts):
    whole = sum(counts.values())
    return {k: (round(v / whole, 4) if whole else None) for k, v in counts.items()}


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def _is_git(root):
    try:
        return _git(root, "rev-parse", "--is-inside-work-tree").strip() == "true"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def _tex_files_worktree(root):
    found = []
    for p in sorted(root.rglob("*.tex")):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        found.append((rel.as_posix(), lambda p=p: p.read_text(encoding="utf-8", errors="replace")))
    return found


def _tex_files_at(root, rev):
    names = [n for n in _git(root, "ls-tree", "-r", "--name-only", rev).splitlines() if n.endswith(".tex")]
    return [(n, lambda n=n: _git(root, "show", f"{rev}:{n}")) for n in names
            if not any(part in SKIP_DIRS for part in Path(n).parts)]


def audit(root, rev=None, include_names=False, per_file=True):
    root = Path(root).resolve()
    files = _tex_files_at(root, rev) if rev else _tex_files_worktree(root)
    total = {"characters": {}, "words": {}, "passages": {}, "ai_tool_labels": {}, "coauthor_labels": {},
             "ai_review_status": {}, "marker_problem_count": 0}
    details = {}
    for name, read in files:
        part = parse(read(), include_names)
        _merge(total, part)
        if per_file and (sum(part["passages"].values()) or part["marker_problems"]):
            details[name] = {"words": part["words"], "passages": part["passages"],
                             "ai_review_status": part["ai_review_status"],
                             "marker_problems": part["marker_problems"]}
    for k in ALL_KINDS:
        total["characters"].setdefault(k, 0)
        total["words"].setdefault(k, 0)
    total["declared_word_share"] = _share(total["words"])
    total["declared_character_share"] = _share(total["characters"])
    total["tex_files_scanned"] = len(files)
    total["files_with_declarations"] = details if per_file else None
    total["revision"] = rev or "working tree"
    return total


def removal_commits(root):
    """Commits whose message contains TeX Authorship's 'Removed Authorship' cleanup convention."""
    try:
        out = _git(root, "log", "--format=%H%x00%cI", "--fixed-strings", "--regexp-ignore-case",
                   f"--grep={REMOVAL_GREP}", "--", "*.tex")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    rows = [line.split("\0") for line in out.splitlines() if line.strip()]
    return [{"commit": h, "committed_at": t} for h, t in rows]


def timeline(root, limit):
    """Declared AI share at each of the last `limit` commits that touched .tex files."""
    try:
        out = _git(root, "log", f"-n{int(limit)}", "--format=%H%x00%cI", "--", "*.tex")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    points = []
    for line in reversed(out.splitlines()):
        if not line.strip():
            continue
        commit, when = line.split("\0")
        a = audit(root, rev=commit, per_file=False)
        points.append({"commit": commit, "committed_at": when,
                       "ai_words": a["words"]["ai"],
                       "total_words": sum(a["words"].values()),
                       "ai_word_share": a["declared_word_share"]["ai"],
                       "ai_passages": a["passages"].get("ai", 0)})
    return points


def build_report(root, rev=None, timeline_limit=0, include_names=False):
    root = Path(root).resolve()
    git = _is_git(root)
    current = audit(root, rev=rev, include_names=include_names)
    report = {
        "schema": "tex-authorship-audit/v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_tool": "TeX Authorship markers (odv-hu/tex-authorship)",
        "current": current,
        "before_authorship_removal": None,
        "timeline": [],
        "interpretation": ("Counts describe passages the writer declared with TeX Authorship markers. "
                           "Undeclared AI text is not detectable from markers; declared shares are self-reports, "
                           "not measurements. Review fingerprints are not re-verified. Counts are source-level "
                           "estimates and differ slightly from the typeset counts printed by the LaTeX package."),
    }
    if git and not rev:
        removals = removal_commits(root)
        if removals:
            latest = removals[0]["commit"]
            try:
                before = audit(root, rev=latest + "^", include_names=include_names)
                report["before_authorship_removal"] = {"removal_commit": latest,
                                                       "removal_committed_at": removals[0]["committed_at"],
                                                       "declarations": before}
            except subprocess.CalledProcessError:
                pass
        if timeline_limit:
            report["timeline"] = timeline(root, timeline_limit)
    return report


def render_markdown(report):
    c = report["current"]
    w, s = c["words"], c["declared_word_share"]
    pct = lambda v: "n/a" if v is None else f"{v * 100:.1f}%"
    lines = ["# LaTeX authorship declarations", "",
             f"Source: {report['source_tool']} — revision: {c['revision']} — .tex files scanned: {c['tex_files_scanned']}", "",
             "| Declared author | Words (source estimate) | Share | Passages |", "|---|---:|---:|---:|",
             f"| Owner (unmarked) | {w['owner']} | {pct(s['owner'])} | — |",
             f"| AI | {w['ai']} | {pct(s['ai'])} | {c['passages'].get('ai', 0)} |",
             f"| Human co-authors | {w['human_coauthor']} | {pct(s['human_coauthor'])} | {c['passages'].get('human_coauthor', 0)} |",
             f"| References / quoted | {w['reference']} | {pct(s['reference'])} | {c['passages'].get('reference', 0)} |", "",
             "- AI tool labels declared: " + (json.dumps(c["ai_tool_labels"]) if c["ai_tool_labels"] else "none"),
             "- AI passage review status: " + json.dumps(c["ai_review_status"]),
             f"- Marker problems: {c['marker_problem_count']}"]
    b = report.get("before_authorship_removal")
    if b:
        bw = b["declarations"]["declared_word_share"]
        lines += ["", f"Authorship markers were removed in commit `{b['removal_commit'][:12]}` ({b['removal_committed_at']}). "
                  f"Immediately before removal the declared AI share was {pct(bw['ai'])} of words "
                  f"({b['declarations']['passages'].get('ai', 0)} AI passages)."]
    if report.get("timeline"):
        lines += ["", "### Declared AI share over Git history", "", "| Commit | Date | AI words | Total words | AI share |", "|---|---|---:|---:|---:|"]
        for p in report["timeline"]:
            lines.append(f"| `{p['commit'][:10]}` | {p['committed_at']} | {p['ai_words']} | {p['total_words']} | {pct(p['ai_word_share'])} |")
    lines += ["", report["interpretation"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--root", default=".", help="research project root (default: current directory)")
    p.add_argument("--rev", help="audit a Git revision instead of the working tree")
    p.add_argument("--timeline", type=int, default=0, metavar="N", help="also compute declared AI share for the last N commits touching .tex files")
    p.add_argument("--include-coauthor-names", action="store_true", help="report human co-author labels verbatim instead of hashed")
    p.add_argument("--json", metavar="PATH", help="write the machine-readable report here")
    p.add_argument("--markdown", metavar="PATH", help="write a Markdown summary here")
    a = p.parse_args(argv)
    report = build_report(a.root, a.rev, a.timeline, a.include_coauthor_names)
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if a.markdown:
        Path(a.markdown).parent.mkdir(parents=True, exist_ok=True)
        Path(a.markdown).write_text(render_markdown(report), encoding="utf-8")
    if not a.json and not a.markdown:
        sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# LaTeX, Overleaf and AI-tool companions

Research Activity Logger records *how* research artifacts changed. Three
VS Code extensions add information it cannot collect on its own. This guide
explains how they fit together and what each contributes to the evidence
report.

| Companion | Extension ID | What it adds | Where its data lives |
|---|---|---|---|
| [TeX Authorship](https://github.com/odv-hu/tex-authorship) (optional, `--with-tex-authorship`) | `odv-hu.tex-authorship` | Writer-declared AI / co-author / reference passages inside `.tex` files | In the `.tex` source as comment markers (travels with Git) |
| [Overleaf Workshop](https://github.com/overleaf-workshop/Overleaf-Workshop) | `iamhyc.overleaf-workshop` | Edit Overleaf projects inside VS Code so they are observed live | Overleaf (remote mode) or a local folder (Local Replica) |
| [inlinr](https://github.com/inlinrhq/inlinr-vscode) | `inlinr.inlinr-vscode` | Coding/writing time and AI-tool attribution dashboard | inlinr.com (cloud) |

All three are optional. The logger works without them; with them, the report
gains the sections described below.

```mermaid
flowchart LR
    O[Overleaf project] -- Overleaf Workshop --> V[VS Code]
    T[TeX Authorship<br/>Paste as AI / Mark as...] --> F[.tex markers]
    V --> F
    V -- Writing Provenance v0.2 --> L[.writing-provenance/vscode-events.jsonl<br/>edit shapes, environment, declaration counts]
    F -- Git commits --> A[tex_authorship_audit.py<br/>shares, timeline, pre-removal state]
    L --> R[analyze_research_evidence.py]
    A --> R
    I[inlinr] -. heartbeats .-> C[(inlinr.com dashboard)]
    R --> M[Evidence report + JSON audit]
```

## Setup

The one-stop installer sets up all of this:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/prateekiiest/research-activity-logger/main/install.sh) ~/work/my-paper
```

It installs Overleaf Workshop in VS Code and registers the Claude Code hook.
TeX Authorship is installed only with `--with-tex-authorship`, because it
writes markers into your LaTeX; automatic attribution (below) needs no
markers. inlinr is installed only with `--with-inlinr`, because it uploads
activity heartbeats to inlinr.com. The installer also copies `scripts/tex_authorship_audit.py` into
the project, adds `.vscode/extensions.json` recommending the companions (only if
the project has none), and records your consent so that recording starts in
VS Code without any further step.

In VS Code, **● Provenance** in the status bar shows that recording is on;
click it to generate and open the evidence report. Run **Writing Provenance:
Show Companion Integrations** to see which companions and AI assistants are
present.

## Automatic AI attribution (no markers)

Nothing is written into your documents. AI text is recognized as it enters:

| Source | How it is recognized | Confidence |
|---|---|---|
| Claude Code | `PostToolUse` hook on Edit / Write / MultiEdit / NotebookEdit, registered in `.claude/settings.json` (merged, never overwritten) | Exact |
| Cursor | Existing Cursor `afterFileEdit` / `afterTabFileEdit` hooks | Exact |
| AI chat paste | The pasted text equals the clipboard, and the clipboard's source is an AI chat site or app. On macOS the extension reads the source URL that Chromium-based browsers attach (`org.chromium.source-url`) and the `org.nspasteboard.source` app id some apps publish. Only the host or app is kept. | High |
| Inline completion | A block (2+ lines or 80+ characters) inserted at the cursor, not a paste, replacing at most 2 characters, while an AI assistant is active | Likely |
| External paste, unknown source | A paste from outside the open project documents with no source information (for example Safari, Firefox, PDFs, native apps) | Reported separately; not counted as AI |
| Internal move | A paste whose text already existed in the open documents (cut and paste of your own text) | Ignored |

For attributed inserts the log keeps SHA-256 prefixes of each 8-word window
of the text, not the text. The report fingerprints the current `.tex` files
the same way. A word counts as AI-matched when it lies in a window recorded
from an AI source. Its *Automatic AI attribution* section shows matched words
per source and tool, and the verdict begins with *AI-ASSISTED TEXT RECORDED*
when anything matches.

Run it alone with `python3 scripts/ai_attribution.py` (add `--ext .md` for
Markdown). Turn the editor part off with the setting
`writingProvenance.autoAttributeAI`.

**Limits.** Text that reaches the files any other way is not attributed. That
includes AI text retyped by hand, pasted in another editor, written on another
machine, or pasted from an app that does not publish its source. Reworded AI
text stops matching, so the share measures near-verbatim AI text, not ideas.
Inline-completion detection is a heuristic: snippets inserted while an AI
assistant is active can be counted. Copy buttons in some chat apps may not
attach a source URL; those pastes then appear as *external paste, source
unknown*.

## TeX Authorship: declared authorship (optional)

Paste with **Paste as AI: Claude** (or *Mark Selection as…*) and TeX Authorship
wraps the passage in markers:

```latex
%[&AI: Claude]
Text the assistant produced.
%[/&AI: Claude]
```

The logger uses these markers in three places:

1. **Live, in VS Code.** On open and save of a `.tex` file, the extension logs a
   `tex_authorship_summary` event: characters per declared author kind, number
   of passages, AI tool labels, and Reviewed / Revised / unreviewed counts. When
   an inserted change itself contains markers (a *Paste as AI*), that change
   carries `declared_authorship: ["ai"]`. No text is stored.
2. **From Git, in the report.** `scripts/tex_authorship_audit.py` scans the
   `.tex` files, reports declared word shares, and walks the last N commits
   (`--tex-timeline`, default 20) to show how the declared AI share evolved.
3. **After cleanup for submission.** TeX Authorship's *Remove Authorship from
   This Document* expects a commit message containing “Removed Authorship”.
   The auditor finds the latest such commit and audits the revision just
   before it, so the report still states what was declared even though the
   submitted source has no markers.

Run the auditor alone:

```bash
python3 scripts/tex_authorship_audit.py --timeline 30 --markdown public-evidence/tex-authorship.md
```

Human co-author labels are reported as short hashes unless you pass
`--include-coauthor-names`. The installed GitHub Actions workflow runs the
auditor on every push and adds the table to the run summary. That works on
GitHub because markers live in committed files.

**Limits.** Markers are self-declarations. Text that was never marked is
counted as the owner's. The auditor does not re-verify TeX Authorship review
fingerprints. Counts are source-level estimates and differ slightly from the
typeset counts the LaTeX package prints.

## Overleaf Workshop: observing Overleaf edits

Overleaf Workshop offers two modes. Both are supported.

**Local Replica (recommended).** Run *Overleaf Workshop: Open Project Locally*
and choose a folder **inside the research Git repository** being monitored.
Enable `overleaf-workshop.localReplica.syncOnFileChange` if you want every save
pushed to Overleaf. The files are ordinary local files, so the macOS collector,
the VS Code extension and Git all see them with no extra configuration.

**Remote mode.** Files open as `overleaf-workshop://…` and never touch disk.
Writing Provenance v0.2 tracks them (`writingProvenance.trackOverleafWorkshop`,
on by default) and tags each event `document_source: overleaf-workshop-remote`
with paths like `overleaf:<project>/main.tex`. A remote workspace has no local
folder, so the log is written to:

- `writingProvenance.evidenceRoot`, if set. Point it at your research
  repository so everything lands in one `.writing-provenance/`.
- otherwise, VS Code's private storage for this extension
  (`…/globalStorage/prateekiiest.batchcoresets-writing-provenance/overleaf-workshop-evidence/`).
  The report finds and includes this log automatically. To use a specific log
  instead, pass `--overleaf-workshop-log <path>`; to leave it out, pass
  `--no-overleaf-autodiscover`.

The macOS collector does not see remote-mode edits. Edits made in the Overleaf
web editor, outside VS Code, are still visible only after a Git sync.

## Edit shapes (all documents)

Every logged change now carries a `shape`:

| Shape | Meaning |
|---|---|
| `typed` | One or two characters inserted (keystrokes, auto-closing brackets) |
| `small_insert` | A short insert below the bulk threshold (autocomplete, word replace) |
| `bulk_insert` | At least 2 line breaks or 80 characters in a single change |
| `deletion` | Text removed without insertion |
| `undo_redo` | VS Code reported the change as undo or redo |

Bulk inserts are a shape, not a verdict: pastes, snippets, formatters,
find-and-replace and AI completions all produce them. With the opt-in setting
`writingProvenance.matchClipboardOnBulkInsert`, the extension compares a bulk
insert to the clipboard in memory and records only `matches_clipboard:
true/false`. The clipboard text is never stored.

## inlinr: time and AI-tool attribution

inlinr sends heartbeats (relative file path, language, branch, active AI tool,
line counts) to inlinr.com and shows time and AI-attributed lines per project.
The logger does not import that data, because it is not stored locally. It
records only whether inlinr is installed or active in the
`editor_environment_observed` event. To include inlinr in an evidence package,
export or screenshot the relevant dashboard view yourself and reference it.

Privacy note for papers: inlinr transmits file paths. For confidential
manuscripts, set `hide_file_names = true` under `[behavior]` in
`~/.inlinr/config.toml`, or use `inlinr: Pause tracking`.

## Editor environment

On enable, at startup and whenever extensions change, the logger records an
`editor_environment_observed` event. It lists the editor app (VS Code, Cursor,
Windsurf), known AI-assistant extensions that are installed (Copilot, Claude
Code, Codex, Gemini, Codeium, Continue, Cline, Roo, Tabnine, Amazon Q, Cody)
and their active state, plus the companions above. Presence is not use: Copilot,
for example, activates at startup whether or not you accept a suggestion.

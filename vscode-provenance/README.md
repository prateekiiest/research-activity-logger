# Writing Provenance for VS Code / Cursor

Local provenance capture for VS Code document-buffer changes and supported Cursor AI/editor events. Events identify what the instrumented editor reported; they do not establish who authored text.

## One-command setup (macOS)

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/prateekiiest/research-activity-logger/main/install.sh) /absolute/path/to/your/research-project
```

The installer packages and installs this extension together with TeX Authorship and Overleaf Workshop. It also installs the background collector and project files, and asks for your consent once in the terminal. It records that consent in `.writing-provenance/consent.json`, so the extension starts recording when you open the project: there is no Command Palette step. **● Provenance** in the status bar shows the state; click it to generate and open the evidence report.

Without the installer, open the project and run **Writing Provenance: Initialize This Research Workspace**, then confirm the prompts. **Writing Provenance: Disable Tracking** stops capture, and that choice is respected even when installer consent exists. Deleting `consent.json` (or `install.sh --uninstall`) stops installer-enabled recording the next time the project opens.

## What is captured

### VS Code

While explicitly enabled, the extension observes document-change events, including unsaved buffers, for configured file extensions. By default it stores relative paths, timestamps, buffer hashes, document versions, change metadata, and dirty/saved state, not document text. Full buffer snapshots are optional and disabled by default.

### Cursor

When project hooks are installed and enabled, supported Cursor events may include agent session start/end, prompt/response metadata, Agent file edits, and inline Tab edits. Prompt/response content and edit text are not written to the hook log; hashes and metadata remain local. Hook coverage depends on Cursor version and execution mode. If the project already has `.cursor/hooks.json`, merge the supplied hook entries manually rather than replacing the existing configuration.

### Additional signals (v0.2)

- **Edit shapes.** Each change is classified as `typed`, `small_insert`, `bulk_insert` (at least 2 line breaks or 80 characters), `deletion` or `undo_redo`. Shapes describe how text entered the buffer, not who wrote it.
- **Clipboard match (opt-in, off by default).** With `writingProvenance.matchClipboardOnBulkInsert`, bulk inserts are compared to the clipboard in memory and only `matches_clipboard: true/false` is logged.
- **TeX Authorship declarations.** For `.tex` files, counts of passages marked with [TeX Authorship](https://github.com/odv-hu/tex-authorship) (`%[&AI: …]`, `%[@…]`, `%[*…]`), AI tool labels and review status are logged on open and save (`recordTexAuthorship`, on by default). Inserts that contain markers are flagged `declared_authorship`.
- **Overleaf Workshop.** Documents opened through [Overleaf Workshop](https://github.com/overleaf-workshop/Overleaf-Workshop) in remote mode (`overleaf-workshop://`) are tracked (`trackOverleafWorkshop`, on by default). Without a local workspace folder, logs go to `writingProvenance.evidenceRoot` or to the extension's private storage; *Show Status* prints the path.
- **Automatic AI attribution (v0.3).** Pastes from AI chat sites and apps, likely inline completions, and external pastes of unknown source are labelled with `attribution` (and `ai_tool` / `source_host`), plus `text_shingles` fingerprints. See the [companion guide](https://github.com/prateekiiest/research-activity-logger/blob/main/docs/companion-integrations.md#automatic-ai-attribution-no-markers).
- **Editor environment.** Installed AI-assistant extensions and companion extensions (TeX Authorship, Overleaf Workshop, inlinr) are recorded when they change. Presence is not use.

Run **Writing Provenance: Show Companion Integrations** to check what is installed. See the [companion guide](https://github.com/prateekiiest/research-activity-logger/blob/main/docs/companion-integrations.md).

## Evidence classes and limitations

| Evidence class | Meaning | Does not prove |
|---|---|---|
| `editor_observed` | VS Code reported a document buffer/change event | Who authored the text or whether AI was used |
| `editor_or_ai_tool_observed` | Cursor emitted the named hook event | That every changed character came from AI, or that every AI interaction was captured |
| `self_declared` | TeX Authorship markers in the buffer declared these passages | That unmarked text is human-written |
| `environment_observed` | These extensions were installed/active | That an installed AI assistant was used |
| Inference (not an event) | Analysis correlates tool events with subsequent changes | Definitive authorship or causation |

A VS Code-only extension cannot universally detect every AI provider, browser chat, terminal workflow, or third-party extension. Missing events are not proof that AI was not used.

## Privacy defaults

- No telemetry, network calls, automatic uploads, keylogging, clipboard capture, or screenshots.
- Automatic AI attribution (`autoAttributeAI`, on by default) compares inserts of 20+ characters with the clipboard in memory. On macOS it asks the pasteboard for the copied content's source URL or app (via `osascript`) and keeps only the host or app id. For attributed inserts it logs hashed 8-word fingerprints (16-hex SHA-256 prefixes), never the text. Nothing is written into your documents.
- No raw document text, prompts, or responses are stored by default.
- Full VS Code buffer snapshots are off by default; enabling them stores confidential text locally.
- Logs live under `.writing-provenance/`, which should remain private and ignored by Git.
- Review generated reports and evidence before sharing.

## Verify and report

From the research repository root:

```bash
python3 scripts/verify_macos_provenance.py --snapshots
python3 scripts/analyze_research_evidence.py
```

The macOS verifier checks available collector event chains and saved snapshot hashes. The analyzer writes a reviewer-friendly Markdown report and a JSON audit summary. These checks support integrity review of available records; they do not prove completeness, immutability, or authorship.

## Disable / uninstall

- VS Code: run **Writing Provenance: Disable Tracking**.
- Cursor hooks: `python3 .cursor/hooks/record_provenance.py --disable`.
- macOS background collector: `python3 scripts/install_macos_provenance.py --uninstall --root /absolute/path/to/project`.

Disabling or uninstalling collection does not delete evidence already recorded. Remove local evidence manually only after deciding whether you need to preserve it.

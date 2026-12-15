# Evidence schema and interpretation

Sanitized periodic manifests use schema_version 2 and are described by schemas/reviewer-manifest-v2.schema.json.

## Manifest fields

| Field | Meaning |
|---|---|
| schema_version | Manifest schema version (2). |
| created_at_utc | Collector-reported UTC creation time; independently trusted only if the matching timestamp proof verifies. |
| collector_version | Collector implementation version label. |
| git_head | Git HEAD observed locally when the manifest was made. |
| previous_manifest_sha256 | SHA-256 of the previous manifest's exact file bytes, or 64 zeroes for the first manifest. |
| logs | SHA-256 and byte size of available local event logs; log contents are not included. |
| tracked_artifacts_by_extension | Path-free lists of SHA-256 hashes and byte sizes for tracked files, grouped by extension. |
| manifest_payload_sha256 | SHA-256 of canonical JSON for all other fields (UTF-8, sorted keys, compact separators, no trailing newline). |
| note | Interpretation warning. |

The previous-manifest chain uses SHA-256 of the previous manifest's exact serialized bytes, including its final newline. The payload digest is calculated before adding manifest_payload_sha256.

## Additional local signals

The `logs` map may include `launchd_stdout` and `launchd_stderr` digests, plus `cold_turkey_statistics_export` when `.writing-provenance/cold-turkey-statistics-export.json` is present at manifest time. Only SHA-256 and byte size enter the sanitized manifest; the source files are not copied into the reviewer package. Collector heartbeat and error records remain in the private macOS event log, whose digest is represented by `logs.macos`.

Cold Turkey export digests are integrity references to a researcher-supplied local export, not parsed statistics or independent confirmation of blocker enforcement. Reviewers need the original export to inspect its contents, and the researcher should share it only after removing sensitive site/application details.

## Event records

The local macOS event log is JSON Lines. Each event includes schema, observed_at_utc, event_id, event_type, evidence_class, event-specific metadata, previous_event_hash, and event_hash. Raw logs remain local by default.

### VS Code extension events (v0.2)

`vscode-events.jsonl` keeps the v1 hash-chain format (JSON in insertion order, SHA-256 over the event without `event_hash`). Version 0.2 adds:

| Field / event | Meaning |
|---|---|
| `changed_ranges[].shape` | `typed`, `small_insert`, `bulk_insert`, `deletion`, `undo_redo` or `no_op` |
| `changed_ranges[].inserted_line_breaks` | Line breaks in the inserted text |
| `changed_ranges[].matches_clipboard` | Only with the opt-in clipboard setting, on bulk inserts |
| `changed_ranges[].declared_authorship` | TeX Authorship kinds opened by markers inside the inserted text |
| `change_shapes` | Count of shapes in this change event |
| `document_source` | `overleaf-workshop-remote` for Overleaf Workshop remote documents |
| `tex_authorship_summary` event | `declared_characters`, `passages`, `ai_tool_labels`, `ai_review_status`, `marker_problems` for a `.tex` buffer (`evidence_class: self_declared`) |
| `editor_environment_observed` event | `editor_app`, `editor_builtin_ai`, `ai_extensions_installed`, `companion_extensions`, `overleaf_workspace_open` (`evidence_class: environment_observed`) |

Version 0.3 adds, on attributed `changed_ranges`: `attribution` (`ai_chat_paste`, `ai_completion_likely`, `external_paste_unknown`, `web_paste`, `internal_move`), `ai_tool`, `source_host` and `text_shingles` (unique 16-hex SHA-256 prefixes of normalized 8-word windows; see `scripts/text_fingerprint.py`).

`claude-code-events.jsonl` (schema `claude-code-provenance/v1`, sorted-key hash chain like the macOS log) holds `claude_code_file_edit` events: `tool_name`, `path`, `session_id`, `new_text_sha256`, `new_character_count`, `new_text_shingles`. Cursor `afterFileEdit` / `afterTabFileEdit` edit summaries gain `new_text_shingles`.

`scripts/ai_attribution.py` produces `ai-attribution/v1`: `recorded_inserts_by_source`, `ai_tools_by_source` and `current_documents` (`total_words`, `ai_matched_words`, `ai_matched_share`, `matched_words_by_source`). The analyzer embeds it as `automatic_ai_attribution`.

`scripts/tex_authorship_audit.py` writes `tex-authorship-audit/v1` JSON: `current` (declared words/characters/shares per kind, passages, AI labels, review status), `before_authorship_removal`, and `timeline`.

## External timestamp proofs

An .ots file commits to the exact bytes of its corresponding manifest. A proof is meaningful only when the reviewer has both manifest and proof and successfully verifies it. A timestamp request, mere proof-file presence, or pending calendar operation is not proof of a completed Bitcoin timestamp.

Hash consistency is not completeness. A local timestamp is not an external timestamp. A Git author field is not identity verification. Missing events are not evidence of non-use. Artifact hashes establish byte equality only when candidate artifacts are independently hashed and compared.

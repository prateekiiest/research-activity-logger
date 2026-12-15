#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 1 ]]; then
  echo "Usage: $0 /absolute/path/to/research-git-repository" >&2
  exit 2
fi
SOURCE="$(cd "$(dirname "$0")" && pwd)"
TARGET="$(cd "$1" && pwd)"
TOOL_ROOT="$(cd "$SOURCE/.." && pwd)"
if [[ ! -e "$TARGET/.git" ]]; then
  echo "Target must be a local Git working tree: $TARGET" >&2
  exit 2
fi
mkdir -p "$TARGET/scripts" "$TARGET/.github/workflows" "$TARGET/docs/provenance" "$TARGET/schemas"
for name in macos_provenance.py cold_turkey_stats.py install_macos_provenance.py verify_macos_provenance.py export_public_evidence.py analyze_research_evidence.py verify_reviewer_package.py tex_authorship_audit.py text_fingerprint.py ai_attribution.py install_claude_code_hook.py; do
  cp "$SOURCE/$name" "$TARGET/scripts/$name"
done
cp "$TOOL_ROOT/docs/reviewer-guide.md" "$TARGET/docs/provenance/REVIEWER_GUIDE.md"
cp "$TOOL_ROOT/docs/evidence-schema.md" "$TARGET/docs/provenance/EVIDENCE_SCHEMA.md"
cp "$TOOL_ROOT/schemas/reviewer-manifest-v2.schema.json" "$TARGET/schemas/reviewer-manifest-v2.schema.json"
WORKFLOW="$TARGET/.github/workflows/research-provenance.yml"
if [[ ! -e "$WORKFLOW" ]]; then
  cp "$TOOL_ROOT/templates/research-project-provenance.yml" "$WORKFLOW"
  echo "Installed GitHub Actions workflow: .github/workflows/research-provenance.yml"
else
  echo "Existing $WORKFLOW found; not overwriting it. Review the template at $TOOL_ROOT/templates/research-project-provenance.yml and merge manually if desired."
fi
RECOMMEND="$TARGET/.vscode/extensions.json"
if [[ ! -e "$RECOMMEND" ]]; then
  mkdir -p "$TARGET/.vscode"
  cp "$TOOL_ROOT/templates/vscode-extensions.json" "$RECOMMEND"
  echo "Added VS Code extension recommendations: .vscode/extensions.json"
else
  echo "Existing .vscode/extensions.json found; not overwriting it. Recommended companions: odv-hu.tex-authorship, iamhyc.overleaf-workshop (optional: inlinr.inlinr-vscode)."
fi
touch "$TARGET/.gitignore"
if ! grep -qxF '.writing-provenance/' "$TARGET/.gitignore"; then
  printf '\n# Private local research provenance (never commit raw logs or snapshots)\n.writing-provenance/\n' >> "$TARGET/.gitignore"
fi
add_ignores() {
  local header="$1"; shift
  local missing=()
  for pattern in "$@"; do grep -qxF "$pattern" "$TARGET/.gitignore" || missing+=("$pattern"); done
  if (( ${#missing[@]} )); then
    printf '\n# %s\n' "$header" >> "$TARGET/.gitignore"
    printf '%s\n' "${missing[@]}" >> "$TARGET/.gitignore"
  fi
}
add_ignores "Python bytecode" "__pycache__/" "*.py[cod]"
add_ignores "LaTeX build output" "*.aux" "*.bbl" "*.bcf" "*.blg" "*.fdb_latexmk" "*.fls" "*.lof" "*.lot" "*.out" "*.run.xml" "*.synctex.gz" "*.toc" "*.xdv"
if [[ ! -e "$TARGET/.cursor/hooks.json" ]]; then
  mkdir -p "$TARGET/.cursor/hooks"
  cp "$TOOL_ROOT/.cursor/hooks.json" "$TARGET/.cursor/hooks.json"
  cp "$TOOL_ROOT/.cursor/hooks/record_provenance.py" "$TARGET/.cursor/hooks/record_provenance.py"
  python3 "$TARGET/.cursor/hooks/record_provenance.py" --enable
elif [[ -f "$TARGET/.cursor/hooks/record_provenance.py" ]]; then
  cp "$TOOL_ROOT/.cursor/hooks/record_provenance.py" "$TARGET/.cursor/hooks/record_provenance.py"
  echo "Updated the Cursor hook recorder (.cursor/hooks.json left unchanged)."
else
  echo "Existing .cursor/hooks.json found; not overwriting it. Merge the research-provenance hook entries manually."
fi
python3 "$TARGET/scripts/install_claude_code_hook.py" --root "$TARGET" --hook-source "$TOOL_ROOT/integrations/claude-code/record_ai_edit.py"
python3 "$TARGET/scripts/install_macos_provenance.py" --root "$TARGET"
echo "Installed collector for: $TARGET"
echo "The scripts, reviewer guide, schema, workflow and .gitignore change are in the target working tree; review and commit them."
if [[ -z "${RAL_ONE_STOP:-}" ]] && ! command -v ots >/dev/null 2>&1; then
  echo "Optional: install OpenTimestamps for external anchors: python3 -m pip install --user opentimestamps-client"
fi

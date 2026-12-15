#!/usr/bin/env bash
# Research Activity Logger: one-stop installer.
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/prateekiiest/research-activity-logger/main/install.sh) ~/work/my-paper
#   bash install.sh [options] [/path/to/research-project]     (from a clone)
#
# One run sets up everything for a research project; after that nothing needs
# to be started by hand:
#   - background collector (macOS LaunchAgent): saved files, Git HEAD, hourly
#     heartbeats, 6-hourly manifests, OpenTimestamps when available, and an
#     evidence report regenerated every 6 hours
#   - VS Code: Writing Provenance (starts recording automatically and attributes
#     AI pastes / completions without touching your files), Overleaf Workshop
#   - Claude Code and Cursor hooks that record AI file edits as fingerprints
#   - project files: scripts, GitHub Actions workflow, .gitignore,
#     .vscode/extensions.json
#
# Options:
#   -y, --yes        do not ask for confirmation
#   --with-inlinr    also install the inlinr extension (uploads heartbeats to inlinr.com)
#   --with-tex-authorship  also install TeX Authorship (manual AI markers as LaTeX comments)
#   --no-open        do not open the project in VS Code at the end
#   --status         show what is installed and running for the project
#   --uninstall      stop collection for the project (evidence is kept)
#   -h, --help       show this help
set -euo pipefail

REPO_URL="https://github.com/prateekiiest/research-activity-logger.git"
TOOLKIT_HOME="${RAL_HOME:-$HOME/research-activity-logger}"
EXT_ID="prateekiiest.batchcoresets-writing-provenance"
COMPANIONS=(iamhyc.overleaf-workshop)

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
step() { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\033[31mError:\033[0m %s\n' "$*" >&2; exit 1; }
usage() { sed -n '2,25p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; }

MODE=install; YES=0; WITH_INLINR=0; WITH_TEXA=0; OPEN=1; TARGET=""
for arg in "$@"; do
  case "$arg" in
    -y|--yes) YES=1 ;;
    --with-inlinr) WITH_INLINR=1 ;;
    --with-tex-authorship) WITH_TEXA=1 ;;
    --no-open) OPEN=0 ;;
    --status) MODE=status ;;
    --uninstall) MODE=uninstall ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $arg (see --help)" ;;
    *) [[ -z "$TARGET" ]] || die "only one project path may be given"; TARGET="$arg" ;;
  esac
done

# --- Locate the toolkit (clone it when run straight from curl) ---------------
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || true)"
if [[ -n "$SELF_DIR" && -f "$SELF_DIR/scripts/install_into_project.sh" ]]; then
  TOOL_ROOT="$SELF_DIR"
else
  command -v git >/dev/null || die "Git is required. Install the Xcode command line tools: xcode-select --install"
  if [[ -d "$TOOLKIT_HOME/.git" ]]; then
    git -C "$TOOLKIT_HOME" pull --ff-only --quiet || warn "Could not update $TOOLKIT_HOME; using the existing copy."
  else
    git clone --quiet "$REPO_URL" "$TOOLKIT_HOME"
  fi
  exec bash "$TOOLKIT_HOME/install.sh" "$@"
fi

[[ "$(uname -s)" == "Darwin" ]] || die "The background collector currently supports macOS only."
command -v git >/dev/null || die "Git is required. Install the Xcode command line tools: xcode-select --install"
command -v python3 >/dev/null || die "python3 is required. Install the Xcode command line tools: xcode-select --install"

TARGET="${TARGET:-$PWD}"
[[ -d "$TARGET" ]] || die "Project folder not found: $TARGET"
TARGET="$(cd "$TARGET" && pwd)"
[[ "$TARGET" != "$TOOL_ROOT" ]] || die "Give the path of your research project, not of this toolkit."
[[ "$TARGET" != "$HOME" && "$TARGET" != "/" ]] || die "Refusing to monitor your whole home folder or disk. Give a project folder."

# --- VS Code command-line tool (found even when not on PATH) ----------------
CODE=""
for c in code \
  "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code" \
  "$HOME/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code" \
  cursor "/Applications/Cursor.app/Contents/Resources/app/bin/cursor"; do
  if command -v "$c" >/dev/null 2>&1; then CODE="$(command -v "$c")"; break; fi
  if [[ -x "$c" ]]; then CODE="$c"; break; fi
done

CONSENT="$TARGET/.writing-provenance/consent.json"

if [[ "$MODE" == status ]]; then
  bold "Research provenance status: $TARGET"
  if python3 "$TOOL_ROOT/scripts/install_macos_provenance.py" --root "$TARGET" --status; then ok "Background collector running"; else warn "Background collector not running"; fi
  if [[ -f "$CONSENT" ]]; then ok "Automatic VS Code recording consented"; else warn "No installer consent recorded (VS Code recording must be enabled by hand)"; fi
  if grep -q record_ai_edit.py "$TARGET/.claude/settings.json" 2>/dev/null; then ok "Claude Code hook registered"; else warn "Claude Code hook not registered (rerun the installer)"; fi
  if [[ -n "$CODE" ]]; then
    installed="$("$CODE" --list-extensions 2>/dev/null | tr 'A-Z' 'a-z')"
    for id in "$EXT_ID" "${COMPANIONS[@]}"; do
      if grep -qx "$id" <<<"$installed"; then ok "VS Code extension $id"; else warn "VS Code extension $id not installed"; fi
    done
    if grep -qx inlinr.inlinr-vscode <<<"$installed"; then ok "VS Code extension inlinr.inlinr-vscode (optional)"; fi
  else
    warn "VS Code command-line tool not found"
  fi
  for log in macos-events.jsonl vscode-events.jsonl cursor-events.jsonl; do
    f="$TARGET/.writing-provenance/$log"
    if [[ -f "$f" ]]; then ok "$log: $(wc -l <"$f" | tr -d ' ') events, last at $(tail -n1 "$f" | python3 -c 'import json,sys; print(json.loads(sys.stdin.read()).get("observed_at_utc","?"))' 2>/dev/null)"; fi
  done
  report="$TARGET/.writing-provenance/reports/research-evidence-report.md"
  if [[ -f "$report" ]]; then ok "Latest report: $report"; head -n 3 "$report" | tail -n 1 | sed 's/^/    /'; else warn "No report generated yet"; fi
  exit 0
fi

if [[ "$MODE" == uninstall ]]; then
  bold "Stopping research provenance for: $TARGET"
  python3 "$TOOL_ROOT/scripts/install_macos_provenance.py" --root "$TARGET" --uninstall || true
  rm -f "$CONSENT" && ok "Automatic VS Code recording consent removed (takes effect when VS Code reopens the project)"
  [[ -f "$TARGET/.cursor/hooks/record_provenance.py" ]] && python3 "$TARGET/.cursor/hooks/record_provenance.py" --disable >/dev/null 2>&1 && ok "Cursor hooks disabled"
  echo "Evidence in $TARGET/.writing-provenance/ was kept. VS Code extensions were left installed."
  exit 0
fi

# --- Plan and one-time consent -----------------------------------------------
bold "Research Activity Logger: one-stop setup"
echo "Project: $TARGET"
echo
echo "This will:"
[[ -e "$TARGET/.git" ]] || echo "  - create a Git repository in the project (git init)"
echo "  - start a background collector (macOS LaunchAgent) that records saved-file hashes and"
echo "    snapshots, Git HEAD changes, manifests and an evidence report every 6 hours"
if [[ -n "$CODE" ]]; then
  echo "  - install VS Code extensions: Writing Provenance, Overleaf Workshop$([[ $WITH_TEXA == 1 ]] && echo ', TeX Authorship')$([[ $WITH_INLINR == 1 ]] && echo ', inlinr')"
  echo "  - start VS Code recording for this project automatically, including automatic attribution of"
  echo "    AI pastes and completions (the clipboard is compared in memory; nothing is added to your files)"
else
  echo "  - (VS Code not found: editor extensions will be skipped)"
fi
echo "  - add scripts, Claude Code and Cursor hooks, a GitHub Actions workflow and .gitignore entries"
echo "  - install the OpenTimestamps client if possible (external timestamps for manifests)"
echo
echo "Everything stays on this Mac in $TARGET/.writing-provenance/ (ignored by Git)."
echo "Nothing is uploaded$([[ $WITH_INLINR == 1 ]] && echo ' except by inlinr, which sends heartbeats to inlinr.com'). No document text is stored by the editor"
echo "extension or the hooks; AI-attributed text is kept only as hashed 8-word fingerprints."
if [[ "$YES" != 1 ]]; then
  printf '\nProceed? [y/N] '
  read -r answer </dev/tty || answer=""
  [[ "$answer" =~ ^[Yy] ]] || { echo "Nothing was changed."; exit 1; }
fi

# --- 1. Git -------------------------------------------------------------------
step "1/6 Project repository"
if [[ -e "$TARGET/.git" ]]; then ok "Git repository found"; else git -C "$TARGET" init --quiet && ok "Created a Git repository"; fi

# --- 2. VS Code extensions ----------------------------------------------------
step "2/6 VS Code extensions"
if [[ -n "$CODE" ]]; then
  if ! command -v npx >/dev/null 2>&1 && command -v brew >/dev/null 2>&1; then
    warn "Node.js not found; installing it with Homebrew (needed once to package the extension)"
    brew install node >/dev/null || true
  fi
  if command -v npx >/dev/null 2>&1; then
    TMP_DIR="$(mktemp -d)"; trap 'rm -rf "$TMP_DIR"' EXIT
    (cd "$TOOL_ROOT/vscode-provenance" && npx --yes @vscode/vsce package --no-dependencies --out "$TMP_DIR/writing-provenance.vsix" >/dev/null 2>&1) \
      && "$CODE" --install-extension "$TMP_DIR/writing-provenance.vsix" --force >/dev/null 2>&1 \
      && ok "Writing Provenance" || warn "Could not package/install Writing Provenance; run this installer again later"
  else
    warn "Node.js is needed once to package Writing Provenance. Install it from https://nodejs.org and rerun."
  fi
  for id in "${COMPANIONS[@]}"; do
    "$CODE" --install-extension "$id" >/dev/null 2>&1 && ok "$id" || warn "Could not install $id (check your network)"
  done
  if [[ "$WITH_TEXA" == 1 ]]; then
    "$CODE" --install-extension odv-hu.tex-authorship >/dev/null 2>&1 && ok "odv-hu.tex-authorship" || warn "Could not install TeX Authorship"
  fi
  if [[ "$WITH_INLINR" == 1 ]]; then
    "$CODE" --install-extension inlinr.inlinr-vscode >/dev/null 2>&1 && ok "inlinr.inlinr-vscode (sign in from its status-bar item)" || warn "Could not install inlinr"
  fi
else
  warn "VS Code not found; skipped. Install VS Code and rerun to add the editor integrations."
fi

# --- 3. Project files and background collector ------------------------------
step "3/6 Project files and background collector"
RAL_ONE_STOP=1 bash "$TOOL_ROOT/scripts/install_into_project.sh" "$TARGET" 2>&1 | sed 's/^/  /'

# --- 4. Automatic VS Code recording -----------------------------------------
step "4/6 Automatic recording consent"
mkdir -p "$TARGET/.writing-provenance" && chmod 700 "$TARGET/.writing-provenance"
python3 - "$CONSENT" <<'PY'
import json, sys
from datetime import datetime, timezone
path = sys.argv[1]
json.dump({"schema": "writing-provenance-consent/v1",
           "granted_at_utc": datetime.now(timezone.utc).isoformat(),
           "granted_by": "install.sh",
           "vscode_tracking": True,
           "note": "Created by the one-stop installer after the user agreed. Delete this file (or run install.sh --uninstall) to stop automatic VS Code recording."},
          open(path, "w"), indent=2)
PY
chmod 600 "$CONSENT"
ok "VS Code will start recording for this project automatically (status bar: ● Provenance)"

# --- 5. External timestamps ---------------------------------------------------
step "5/6 OpenTimestamps (optional)"
USER_BIN="$(python3 -c 'import site; print(site.getuserbase())')/bin"
if command -v ots >/dev/null 2>&1 || [[ -x "$USER_BIN/ots" ]]; then
  ok "OpenTimestamps client available"
elif python3 -m pip install --user --quiet opentimestamps-client >/dev/null 2>&1; then
  ok "Installed OpenTimestamps client"
  python3 "$TOOL_ROOT/scripts/install_macos_provenance.py" --root "$TARGET" >/dev/null && ok "Collector restarted with timestamping enabled"
else
  warn "Could not install the OpenTimestamps client automatically; manifests stay local-only (optional)"
fi

# --- 6. First report and open -------------------------------------------------
step "6/6 First evidence report"
if (cd "$TARGET" && python3 scripts/analyze_research_evidence.py --output-dir .writing-provenance/reports >/dev/null 2>&1); then
  ok "Report: $TARGET/.writing-provenance/reports/research-evidence-report.md"
else
  warn "The first report could not be generated yet; the collector will retry automatically"
fi
if [[ "$OPEN" == 1 && -n "$CODE" ]]; then "$CODE" "$TARGET" >/dev/null 2>&1 && ok "Opened the project in VS Code"; fi

echo
bold "All set. Everything now runs automatically."
cat <<EOF
  - Work as usual in VS Code, Cursor or Overleaf Workshop.
  - AI text is attributed automatically: Claude Code and Cursor edits, pastes from AI chat
    sites, and likely inline completions. Nothing is written into your .tex files.
  - Overleaf: in Overleaf Workshop use "Open Project Locally" into $TARGET.
  - Report: click "● Provenance" in the VS Code status bar, or open
    .writing-provenance/reports/research-evidence-report.md (refreshed every 6 hours).
  - Commit the added scripts and workflow when convenient:
      git -C "$TARGET" add scripts .github .gitignore .vscode docs schemas .cursor .claude && git -C "$TARGET" commit -m "Set up research provenance"

  Check:      bash "$TOOL_ROOT/install.sh" --status "$TARGET"
  Uninstall:  bash "$TOOL_ROOT/install.sh" --uninstall "$TARGET"
EOF

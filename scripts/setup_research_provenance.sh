#!/usr/bin/env bash
# Kept for existing instructions: the one-stop installer at the repository root does everything.
#   bash scripts/setup_research_provenance.sh [options] /path/to/research-project
exec bash "$(cd "$(dirname "$0")/.." && pwd)/install.sh" "$@"

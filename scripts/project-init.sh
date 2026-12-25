#!/usr/bin/env bash
# freehand-dsh per-project scaffold — mirrors the "Per-project setup" section
# of README.md. Idempotent: existing files are never overwritten; the
# AGENTS.md contract is appended as a managed block only when its markers
# are absent.
#
# Usage: scripts/project-init.sh <project-dir>
# Environment: FREEHAND_DSH_MARKET_REGISTRY (default http://127.0.0.1:8123/npm/)
set -euo pipefail

WS="$(cd "${1:?usage: project-init.sh <project-dir>}" && pwd)"
REGISTRY="${FREEHAND_DSH_MARKET_REGISTRY:-http://127.0.0.1:8123/npm/}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

mkdir -p "$WS/.dsh/skills"

# 1. The project layer patch (one YAML list; `[]` is the empty placeholder —
#    replace it when adding the first promoted-plugin row).
[ -f "$WS/.dsh/cordis.patch.yml" ] || cp "$REPO/presets/project.patch.yml" "$WS/.dsh/cordis.patch.yml"

# 2. Promoted-plugin dependencies live here.
[ -f "$WS/.dsh/package.json" ] || cp "$REPO/presets/project.package.json" "$WS/.dsh/package.json"

# 3. pnpm resolves the local market registry from this .npmrc.
[ -f "$WS/.dsh/.npmrc" ] || printf 'registry=%s\n' "$REGISTRY" > "$WS/.dsh/.npmrc"

# 4. The layer contract: a managed block in the project's AGENTS.md — dsh
#    loads AGENTS.md through its standard workspace-instruction chain
#    (nested .dsh/AGENTS.md is NOT a valid candidate).
BEGIN="<!-- freehand-dsh:begin (managed by freehand-dsh init; edit freely) -->"
END="<!-- freehand-dsh:end -->"
if [ -f "$WS/AGENTS.md" ] && ! grep -qF "$BEGIN" "$WS/AGENTS.md"; then
  { echo; echo "$BEGIN"; cat "$REPO/presets/AGENTS.md"; echo "$END"; } >> "$WS/AGENTS.md"
elif [ ! -f "$WS/AGENTS.md" ]; then
  { echo "$BEGIN"; cat "$REPO/presets/AGENTS.md"; echo "$END"; } > "$WS/AGENTS.md"
fi

# 5. Runtime state and promoted node_modules stay out of git.
if [ ! -f "$WS/.gitignore" ] || ! grep -qF ".dsh/state/" "$WS/.gitignore" 2>/dev/null; then
  printf '%s\n' ".dsh/state/" ".dsh/node_modules/" >> "$WS/.gitignore"
fi

echo "project layer ready: $WS/.dsh (contract block in $WS/AGENTS.md)"

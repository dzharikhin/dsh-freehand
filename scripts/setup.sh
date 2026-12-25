#!/usr/bin/env bash
# freehand-dsh machine setup — mirrors the "Manual setup" section of README.md
# step by step. Idempotent: re-running refreshes the profile patches and the
# plugins symlink; your edits to the SEED profile patch survive
# (FREEHAND_DSH_KEEP_PATCH=1 to skip rewriting it).
#
# Environment:
#   DSH_HOME                  dsh home (default ~/.dsh)
#   FREEHAND_DSH_REPO         this repository (default: the script's parent dir)
#   FREEHAND_DSH_PNPM         pnpm binary (default: `command -v pnpm`)
#   FREEHAND_DSH_MARKET_INDEX market index URL (default http://127.0.0.1:8123/index.json)
set -euo pipefail

DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PNPM="${FREEHAND_DSH_PNPM:-$(command -v pnpm || true)}"
MARKET_INDEX="${FREEHAND_DSH_MARKET_INDEX:-http://127.0.0.1:8123/index.json}"

command -v dsh >/dev/null || {
  echo "ERROR: dsh is not on PATH — install it first (npm i -g @deepseek-ai/dsh)" >&2
  exit 1
}
[ -n "$PNPM" ] || echo "WARN: pnpm not found; edit the seed profile patch's pnpmCommand later" >&2

render() { sed -e "s|{{PNPM_BIN}}|$PNPM|g" -e "s|{{MARKET_INDEX_URL}}|$MARKET_INDEX|g" "$1"; }

# ── Step 1: two dsh profiles (seeded from the shipped 'acp' template) ────────
for PROFILE in freehand-dsh-root freehand-dsh; do
  if [ ! -d "$DSH_HOME/profiles/$PROFILE" ]; then
    dsh --profile "$PROFILE" --from-default-profile acp --dump-config >/dev/null
    echo "created profile: $DSH_HOME/profiles/$PROFILE"
  fi
done

# ── Step 2: plugins symlink in each profile dir → this repository ────────────
for PROFILE in freehand-dsh-root freehand-dsh; do
  ln -sfn "$REPO/plugins" "$DSH_HOME/profiles/$PROFILE/plugins"
done

# ── Step 3: profile patches (root = router, seed = the FreeHand default) ────
render "$REPO/presets/profiles/freehand-dsh-root.patch.yml" \
  > "$DSH_HOME/profiles/freehand-dsh-root/cordis.patch.yml"
if [ "${FREEHAND_DSH_KEEP_PATCH:-0}" = "1" ] \
   && [ -f "$DSH_HOME/profiles/freehand-dsh/cordis.patch.yml" ]; then
  echo "keeping existing seed patch (FREEHAND_DSH_KEEP_PATCH=1)"
else
  render "$REPO/presets/profiles/freehand-dsh.patch.yml" \
    > "$DSH_HOME/profiles/freehand-dsh/cordis.patch.yml"
fi

# ── Done: launch is plain dsh ────────────────────────────────────────────────
echo
echo "Setup complete. Launch the session router with plain dsh:"
echo "  dsh --profile freehand-dsh-root"
echo "(point AgentDock at that command; the control socket for the CLI is at"
echo " \${XDG_RUNTIME_DIR:-/tmp}/freehand-dsh.sock)"
echo "Per-project scaffold: scripts/project-init.sh <project-dir>"

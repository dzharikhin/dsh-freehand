#!/usr/bin/env bash
# dsh-freehand machine setup — mirrors the "Manual setup" section of README.md
# step by step. Idempotent: re-running refreshes the profile patches and the
# plugins symlink; your edits to the SEED profile patch survive
# (FREEHAND_DSH_KEEP_PATCH=1 to skip rewriting it).
#
# Environment:
#   DSH_HOME                       dsh home (default ~/.dsh)
#   FREEHAND_DSH_REPO              this repository (default: the script's parent dir)
#   FREEHAND_DSH_LOCAL_MARKET_INDEX  optional second index (e.g. a local market)
set -euo pipefail

DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_INDEX="${FREEHAND_DSH_LOCAL_MARKET_INDEX:-}"

command -v dsh >/dev/null || {
  echo "ERROR: dsh is not on PATH — install it first (npm i -g @deepseek-ai/dsh)" >&2
  exit 1
}
command -v pnpm >/dev/null || echo "WARN: pnpm not on PATH; plugin installs need it" >&2

# ── Step 1: two dsh profiles (seeded from the shipped 'acp' template) ────────
for PROFILE in dsh-freehand-root dsh-freehand; do
  if [ ! -d "$DSH_HOME/profiles/$PROFILE" ]; then
    dsh --profile "$PROFILE" --from-default-profile acp --dump-config >/dev/null
    echo "created profile: $DSH_HOME/profiles/$PROFILE"
  fi
done

# ── Step 2: plugins symlink in each profile dir → this repository ────────────
for PROFILE in dsh-freehand-root dsh-freehand; do
  ln -sfn "$REPO/plugins" "$DSH_HOME/profiles/$PROFILE/plugins"
done

# ── Step 3: profile patches (root = router, seed = the FreeHand default) ────
cp "$REPO/presets/profiles/dsh-freehand-root.patch.yml" \
  "$DSH_HOME/profiles/dsh-freehand-root/cordis.patch.yml"
if [ "${FREEHAND_DSH_KEEP_PATCH:-0}" = "1" ] \
   && [ -f "$DSH_HOME/profiles/dsh-freehand/cordis.patch.yml" ]; then
  echo "keeping existing seed patch (FREEHAND_DSH_KEEP_PATCH=1)"
else
  cp "$REPO/presets/profiles/dsh-freehand.patch.yml" \
    "$DSH_HOME/profiles/dsh-freehand/cordis.patch.yml"
fi

# ── Step 4 (optional): a second, local market index ──────────────────────────
if [ -n "$LOCAL_INDEX" ]; then
  sed -i "/dsh-market-index\/main\/index.json/a\\          - $LOCAL_INDEX" \
    "$DSH_HOME/profiles/dsh-freehand/cordis.patch.yml"
  echo "added local market index: $LOCAL_INDEX"
fi

# ── Done: launch is plain dsh ────────────────────────────────────────────────
echo
echo "Setup complete. Launch the session router with plain dsh:"
echo "  dsh --profile dsh-freehand-root"
echo "(point AgentDock at that command; the control socket for the CLI is at"
echo " \${XDG_RUNTIME_DIR:-/tmp}/dsh-freehand.sock)"
echo "Providers and the default model live in ~/.dsh/cordis.patch.yml (see README step 3)."
echo "Per-project scaffold: scripts/project-init.sh <project-dir>"

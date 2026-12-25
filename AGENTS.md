# AGENTS.md — dsh-freehand

Toolkit for running dsh (DeepSeek Harness) in isolated, extensible sessions.
Sessions run as **plain dsh** — the toolkit is configuration: two dsh
profiles, a plugins symlink, per-project scaffolds, and two dsh plugins.

## Setup & Commands

Setup is **shell scripts that mirror README.md** step by step:

```sh
scripts/setup.sh                    # machine: two dsh profiles + plugins symlinks + patches
scripts/project-init.sh <dir>       # per project: .dsh/ scaffold + AGENTS.md contract block
dsh --profile dsh-freehand-root     # THE launch command (AgentDock agent command; no wrapper)

python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # stdlib-only runtime, pytest in dev
.venv/bin/dsh-freehand doctor                                # verify the setup (--vendor: install pinned node+dsh)
.venv/bin/dsh-freehand market serve|publish                  # local plugin market (index + npm registry)
.venv/bin/dsh-freehand status|sessions|new|send|close|logs   # CLI control plane (unix socket)
.venv/bin/pytest tests/ -v                                   # integration tests (need ZAI_TOKEN)
```

State for tests lives under `FREEHAND_DSH_STATE` (default
`~/.local/state/dsh-freehand/`): `vendor/` (node, dshroot),
`home/` (test root DSH_HOME + router registry), `market/`. Every path goes
through `src/freehand_dsh/paths.py` — env overrides first, never hardcode.

## Architecture

```
ACP client (AgentDock) / dsh-freehand CLI (unix socket)
        ▼
root dsh: dsh --profile dsh-freehand-root
  (profile patch: acp off, plugins/acp-sandbox in — the ACP router + control socket)
        │ session/new → spawn child
        ▼
child dsh: --profile sess-XXXX --from-default-profile acp \
             --patch ~/.dsh/profiles/dsh-freehand/cordis.patch.yml \   ← seed (global default)
             --patch <ws>/.dsh/cordis.patch.yml                        ← project (wins)
  env DSH_HOME=<ws>/.dsh/state   DSH_PERMISSION_MODE=danger-full-access
```

Layer order per child (later wins, per dsh CLI reference):
bundles → profile patch (empty) → home (absent; state dir) → seed patch →
user home patch (`~/.dsh/cordis.patch.yml`, passed by the router when it
exists) → project patch. Layers:

- **Seed profile** (`~/.dsh/profiles/dsh-freehand/cordis.patch.yml`, written
  by `scripts/setup.sh` from `presets/profiles/dsh-freehand.patch.yml`): the
  global default for all new sessions. Read-only-friendly: config, not
  state. `plugins` beside it is a symlink into this repository. Contains NO
  provider/model rows — those belong to the user's `~/.dsh`; the seed's
  market indexes default to the public community index
  (wangyutansheng/dsh-market-index, format-1, refreshed daily).
- **User home layer** (`~/.dsh/cordis.patch.yml`): providers, default model,
  any machine-local preferences. Passed by the router after the seed patch —
  user configuration wins over the preset.
- **Project config** (`<ws>/.dsh/`): `cordis.patch.yml`, `package.json`,
  `skills/`, and `state/` (child DSH_HOME, gitignored). The layer
  contract is a managed block in the project's `AGENTS.md` (appended by
  `scripts/project-init.sh`, only-if-missing) — nested `.dsh/AGENTS.md` is
  NOT a valid dsh instruction candidate.
- **Session layer**: `plugin_manager` installs into the session's own profile
  under `state/profiles/sess-*` — invisible to other sessions (process boundary).
- Project-layer plugin rows must use **file-relative module paths**; bare
  module names resolve only from session profiles. Plugin code that imports
  `@deepseek-ai/*` does not resolve from the project layer either — plugins
  for the local market must be dependency-free (see examples/dsh-proto-dice).
- The user's own `~/.dsh/cordis.patch.yml` (dsh home layer) still applies to
  children above the seed patch — machine-local preferences legitimately
  override the preset.

## Plugins (in `plugins/`, dsh plugin shape: export name/inject/apply)

- `acp-sandbox` — the ACP router + control socket (both front-ends share the
  core operations in index.js).
- `meter` — the FreeHand meter line before every model step
  (`agent/pre-step`); zod is resolved dynamically from the running dsh
  install; injected lines are request-scoped and logged to child stderr.
- `compact` — the model-facing compaction tool over `ctx.compaction`.

No third-party imports in plugins: they load from outside any node_modules
tree; clean up with `ctx.effect(() => dispose, ...)`.

## Code conventions

- Python: stdlib only at runtime; `Path` for paths; Google-style docstrings;
  errors to stderr + exit code 1 (argparse CLI, no framework).
- Tests = the experiments: real dsh processes, real LLM turns (zai/glm-5.3
  via `ZAI_TOKEN`); `pytest.skip` without the token. The stand builds itself
  with `scripts/setup.sh` + `scripts/project-init.sh` — tests verify the
  documented setup path. Ground truth where possible: the durable session
  store (zstd frames, see conftest `session_store_text`), child stderr logs,
  `--dump-config` composition — not just the model's answers (they
  improvise; LLM-dependent tests can flake, rerun before diagnosing).
- Version pins (node, dsh, plugin packages, pnpm) live in
  `src/freehand_dsh/vendor.py` — bump them together: @deepseek-ai packages
  are released in lockstep.
- Market versions are immutable (`market.publish` enforces it): npm clients
  cache by name@version; bump the package version instead of republishing.

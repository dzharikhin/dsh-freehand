# AGENTS.md — freehand-dsh

Toolkit for running dsh (DeepSeek Harness) in isolated, extensible sessions.

## Setup & Commands

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # stdlib-only runtime, pytest in dev
.venv/bin/freehand-dsh doctor                                # vendor node+dsh+pnpm into the state dir, report
.venv/bin/freehand-dsh init                                  # render HOME config + scaffold .dsh/ + AGENTS.md contract block
.venv/bin/freehand-dsh root                                  # exec root dsh: ACP on stdio + control socket
.venv/bin/freehand-dsh market serve [--port 8123]            # local plugin market (index + npm registry)
.venv/bin/freehand-dsh market publish examples/dsh-proto-dice
.venv/bin/freehand-dsh status|sessions|new|send|close|logs   # CLI control plane (unix socket)
.venv/bin/pytest tests/ -v                                   # integration tests (need ZAI_TOKEN, vendor, market)
```

State lives under `FREEHAND_DSH_STATE` (default `~/.local/state/freehand-dsh/`):
`vendor/` (node, dshroot), `home/` (root dsh DSH_HOME + router registry),
`market/`. Every path goes through `src/freehand_dsh/paths.py` — env overrides
first, never hardcode.

## Architecture

```
ACP client (AgentDock) / freehand-dsh CLI (unix socket)
        ▼
root dsh: dsh --profile freehand-dsh-root --patch presets/root-overlay.yml
  (stock acp row disabled; plugins/acp-sandbox is the ACP router + control socket)
        │ session/new → spawn child
        ▼
child dsh: --profile sess-XXXX --patch <HOME> --patch <ws>/.dsh/cordis.patch.yml
  env DSH_HOME=<ws>/.dsh/state   DSH_PERMISSION_MODE=danger-full-access
```

Layer order per child (later wins, per dsh CLI reference):
bundles → profile patch (empty) → home (absent; state dir) → HOME patch →
project patch. Layers:

- **HOME config** (`~/.dsh/freehand-dsh/patch.yml`): global default for all
  new sessions; rendered by `init` from `presets/home.patch.yml`
  ({{PNPM_BIN}}, {{MARKET_INDEX_URL}}, {{METER_PLUGIN}}, {{COMPACT_PLUGIN}}
  placeholders). Read-only-friendly: config, not state.
- **Project config** (`<ws>/.dsh/`): `cordis.patch.yml`, `package.json`,
  `.npmrc`, `skills/`, and `state/` (child DSH_HOME, gitignored). The layer
  contract is a managed block in the project's `AGENTS.md` (init appends
  only-if-missing) — nested `.dsh/AGENTS.md` is NOT a valid dsh instruction
  candidate.
- **Session layer**: `plugin_manager` installs into the session's own profile
  under `state/profiles/sess-*` — invisible to other sessions (process boundary).
- Project-layer plugin rows must use **file-relative module paths**; bare
  module names resolve only from session profiles. Plugin code that imports
  `@deepseek-ai/*` does not resolve from the project layer either — plugins
  for the local market must be dependency-free (see examples/dsh-proto-dice).

## Plugins (in `plugins/`, dsh plugin shape: export name/inject/apply)

- `acp-sandbox` — the ACP router + control socket (both front-ends share the
  core operations in index.js).
- `meter` — the FreeHand meter line before every model step
  (`agent/pre-step`); zod is resolved dynamically from the running dsh
  install; injected lines are request-scoped and logged to child stderr.
- `compact` — the model-facing compaction tool over `ctx.compaction`.

## Code conventions

- Python: stdlib only at runtime; `Path` for paths; Google-style docstrings;
  errors to stderr + exit code 1 (argparse CLI, no framework).
- JS plugins: no third-party imports (they load from outside any
  node_modules tree); `ctx.effect(() => dispose, ...)` cleanup.
- Tests = the experiments: real dsh processes, real LLM turns (zai/glm-5.3
  via `ZAI_TOKEN`); `pytest.skip` without the token. Ground truth where
  possible: the durable session store (zstd frames, see conftest
  `session_store_text`), child stderr logs, `--dump-config` composition —
  not just the model's answers (they can improvise).
- Version pins (node, dsh, plugin packages, pnpm) live in
  `src/freehand_dsh/vendor.py` — bump them together: @deepseek-ai packages
  are released in lockstep.
- Market versions are immutable (`market.publish` enforces it): npm clients
  cache by name@version; bump the package version instead of republishing.

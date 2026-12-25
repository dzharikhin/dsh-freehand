# AGENTS.md — freehand-dsh

Toolkit for running dsh (DeepSeek Harness) in isolated, extensible sessions.

## Setup & Commands

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # stdlib-only runtime, pytest in dev
.venv/bin/freehand-dsh doctor                                # vendor node+dsh+pnpm into the state dir, report
.venv/bin/freehand-dsh init                                  # render HOME config + scaffold .dsh/ in cwd
.venv/bin/freehand-dsh root                                  # exec root dsh (ACP on stdio) — AgentDock agent command
.venv/bin/freehand-dsh market serve [--port 8123]            # local plugin market (index + npm registry)
.venv/bin/freehand-dsh market publish examples/dsh-proto-dice
.venv/bin/pytest tests/ -v                                   # integration tests (need ZAI_TOKEN, vendor, market)
```

State lives under `FREEHAND_DSH_STATE` (default `~/.local/state/freehand-dsh/`):
`vendor/` (node, dshroot), `home/` (root dsh DSH_HOME + router registry), `market/`.
Every path goes through `src/freehand_dsh/paths.py` — env overrides first, never hardcode.

## Architecture

```
ACP client (AgentDock / test driver)
        │ ACP v1 stdio — one connection
        ▼
root dsh: dsh --profile freehand-dsh-root --patch presets/root-overlay.yml
  (stock acp row disabled; plugins/acp-sandbox is the ACP router)
        │ session/new → spawn child
        ▼
child dsh: --profile sess-XXXX --patch <HOME> --patch <ws>/.dsh/cordis.patch.yml
  env DSH_HOME=<ws>/.dsh/state   (profiles + session store are project-local)
```

Layer order per child (later wins, per dsh CLI reference):
bundles → profile patch (empty) → home (absent; state dir) → HOME patch → project patch.

- **HOME config** (`~/.dsh/freehand-dsh/patch.yml`): global default for all new
  sessions; rendered by `init` from `presets/home.patch.yml` ({{PNPM_BIN}},
  {{MARKET_INDEX_URL}} placeholders). Read-only-friendly: config, not state.
- **Project config** (`<ws>/.dsh/`): `cordis.patch.yml`, `package.json`,
  `.npmrc`, `AGENTS.md` (the layer contract sessions see), `skills/`, and
  `state/` (child DSH_HOME, gitignored).
- **Session layer**: `plugin_manager` installs into the session's own profile
  under `state/profiles/sess-*` — invisible to other sessions (process boundary).

## Code conventions

- Python: stdlib only at runtime; `Path` for paths; Google-style docstrings;
  errors via `sys.stderr` + exit code 1 (argparse CLI, no framework).
- JS plugins (in `plugins/`): dsh plugin shape — `export const name`,
  `export function apply(ctx, config)`, `ctx.effect(() => dispose, ...)`.
- Tests = the experiments: real dsh processes, real LLM turns (zai/glm-5.3 via
  `ZAI_TOKEN`); `pytest.skip` when the token or vendor is missing. Verdict
  logic parses the run log (JSONL) recorded by `tests`' ACP client.
- Version pins (node, dsh, plugin packages, pnpm) live in
  `src/freehand_dsh/vendor.py` — bump them together: @deepseek-ai packages are
  released in lockstep.

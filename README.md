# freehand-dsh

Run [dsh](https://github.com/deepseek-ai/deepseek-harness) in isolated,
extensible sessions with a [FreeHand](https://github.com/microsoft/FreeHand)-style
default environment — by **configuring dsh**, not wrapping it: after setup
you launch plain `dsh --profile freehand-dsh-root`.

- Every session is its own dsh process with its own profile under the
  project's `.dsh/state/` — a plugin installed in one session is invisible
  to every other session.
- FreeHand by default: one bash tool (+ jobs), a runtime prompt as the
  complete system persona, a `[meter]` line before every step, a `compact`
  tool the model calls when *it* judges its context too heavy, no plan mode,
  no injected reminders, no auto-compaction, no approval prompts.
- Sessions extend themselves from plugin markets and promote what works
  into the project layer or the seed profile, following the short contract
  they receive in `AGENTS.md`.
- One root router, two front-ends: ACP v1 on stdio (AgentDock) and an HTTP
  JSON API on a unix socket (`freehand-dsh status|sessions|new|send|close|logs`).

## Requirements

- [dsh](https://github.com/deepseek-ai/deepseek-harness) on PATH (`npm i -g @deepseek-ai/dsh`)
- pnpm on PATH (plugin installs)
- a provider key in the environment (`ZAI_TOKEN` for the shipped zai route)

## Manual setup (machine)

Everything below is idempotent; `scripts/setup.sh` performs exactly these
steps.

1. **Two dsh profiles**, seeded from the shipped `acp` template:

   ```sh
   dsh --profile freehand-dsh-root --from-default-profile acp --dump-config >/dev/null
   dsh --profile freehand-dsh       --from-default-profile acp --dump-config >/dev/null
   ```

2. **A `plugins` symlink** in each profile directory, pointing into this
   repository (where the dsh plugins live):

   ```sh
   ln -sfn /path/to/freehand-dsh/plugins ~/.dsh/profiles/freehand-dsh-root/plugins
   ln -sfn /path/to/freehand-dsh/plugins ~/.dsh/profiles/freehand-dsh/plugins
   ```

3. **The root profile patch** at
   `~/.dsh/profiles/freehand-dsh-root/cordis.patch.yml` — this profile is the
   session router (its ACP bridge is `plugins/acp-sandbox`):

   ```yaml
   - id: acp
     disabled: true

   - insert:
       - id: acp-sandbox
         name: './plugins/acp-sandbox/index.js'
         inject: [acpAppStartup]
   ```

4. **The seed profile patch** at
   `~/.dsh/profiles/freehand-dsh/cordis.patch.yml` — the global default every
   session receives: provider route (`apiKeyEnv: ZAI_TOKEN` — the key stays
   in the environment), plugin tools on, plan mode / extra tools / reminders /
   auto-compaction off, the FreeHand persona `complete: true`, the meter and
   compact plugins (`./plugins/meter/index.js`, `./plugins/compact/index.js`),
   market indexes. Full content: [`presets/profiles/freehand-dsh.patch.yml`](presets/profiles/freehand-dsh.patch.yml).
   Sessions edit this file to change the default for all NEW sessions.

5. **Launch** — plain dsh, no wrapper:

   ```sh
   dsh --profile freehand-dsh-root
   ```

   Point AgentDock (or any ACP v1 client) at that command. The router also
   serves a control socket at `${XDG_RUNTIME_DIR:-/tmp}/freehand-dsh.sock`.

Or run the same steps as a script:

```sh
scripts/setup.sh     # env: DSH_HOME, FREEHAND_DSH_REPO, FREEHAND_DSH_PNPM, FREEHAND_DSH_MARKET_INDEX
```

## Manual setup (per project)

`scripts/project-init.sh <dir>` performs exactly these steps:

1. `.dsh/cordis.patch.yml` — the project layer: one YAML list; `[]` is the
   empty placeholder (replace it when promoting the first plugin).
2. `.dsh/package.json` — promoted-plugin dependencies (`pnpm add` here).
3. `.dsh/.npmrc` — `registry=http://127.0.0.1:8123/npm/` for the local market.
4. `AGENTS.md` — the layer contract appended as a managed block
   (`<!-- freehand-dsh:begin --> … <!-- freehand-dsh:end -->`): dsh loads
   `AGENTS.md` through its standard workspace-instruction chain, so every
   session sees the contract.
5. `.gitignore` — `.dsh/state/` and `.dsh/node_modules/` stay out of git.

## Using sessions

```sh
# through the CLI control plane
freehand-dsh new --cwd ~/IdeaProjects/my-app     # prints a session id
freehand-dsh send <sid> "fix the failing test"
freehand-dsh sessions                            # live + persisted (registry)
freehand-dsh logs <sid>                          # child stderr tail (meter lines included)
freehand-dsh status

# or raw (the socket is plain HTTP JSON)
curl --unix-socket ${XDG_RUNTIME_DIR:-/tmp}/freehand-dsh.sock http://localhost/status
```

## Architecture

```
ACP client (AgentDock)                     freehand-dsh CLI
        │ ACP v1 stdio                          │ HTTP over unix socket
        ▼                                       ▼
┌─ root dsh: dsh --profile freehand-dsh-root ──────────────┐
│ profile patch: acp off, acp-sandbox in —                  │
│ the plugin IS the ACP router + control socket             │
└──────────────┬────────────────────────────────────────────┘
               │ session/new → spawn child (one per session)
               ▼
┌─ session child ──────────────────────────────────────────┐
│ dsh --profile sess-XXXX --from-default-profile acp \      │
│     --patch ~/.dsh/profiles/freehand-dsh/cordis.patch.yml │
│     --patch <ws>/.dsh/cordis.patch.yml                    │
│ env: DSH_HOME=<ws>/.dsh/state                             │
│      DSH_PERMISSION_MODE=danger-full-access               │
└───────────────────────────────────────────────────────────┘
```

## Configuration layers

Later wins; every layer is plain files the sessions edit with bash.

| Layer | File | Applies to | Writable by sessions |
|---|---|---|---|
| Seed (global default) | `~/.dsh/profiles/freehand-dsh/cordis.patch.yml` | all new sessions, everywhere | if the file is writable (read-only ⇒ promotion lands in the project layer instead) |
| Project | `<ws>/.dsh/cordis.patch.yml`, `.dsh/package.json` | every session of the project (new at spawn; live ones via dsh's HMR) | always — it is the project tree |
| Session | profile under `<ws>/.dsh/state/profiles/` | only this session's process | always (plugin_manager installs here) |

- Runtime state (profiles, session store, logs) is project-local
  (`.dsh/state/`, gitignored) — the rest of your `~/.dsh` is untouched.
- Your own `~/.dsh/cordis.patch.yml` (the dsh home layer) still applies to
  children, above the seed patch — machine-local preferences override the
  preset; that is standard dsh layering.
- Credentials never enter config files: the seed's provider row uses
  `apiKeyEnv` and keys arrive through the environment.

## Plugin market

`plugin_market` / `plugin_manager` are dsh's own; the seed profile lists
index sources — community indexes (URLs) and/or the local market
(`freehand-dsh market serve` = format-1 `index.json` + a minimal npm
registry; `market publish <dir>` packs a plugin; versions are immutable).
Promotion into the project layer: `pnpm add` in `.dsh/` + an insert row with
a **file-relative module path** (bare module names resolve only from session
profiles; plugins importing `@deepseek-ai/*` do not resolve from the project
layer — local-market plugins must be dependency-free).

## Tests

`pytest tests/` — real dsh processes and real LLM turns (zai/glm-5.3 via
`ZAI_TOKEN`); skipped without the token. The stand runs `scripts/setup.sh`
and `scripts/project-init.sh` themselves, so the tests verify the documented
setup path. 17 tests: isolation, root router, preset composition, contract
visibility (durable store), tool surface, read-only profiles, live
promotion, control socket, meter, compact.

## Security

FreeHand has no sandbox and neither does this toolkit: process-per-session
is isolation of *configuration*, not a security boundary. Commands run as
you. Draw the boundary around the toolkit (container/VM) for untrusted code.

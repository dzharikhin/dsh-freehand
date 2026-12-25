# freehand-dsh

Run [dsh](https://github.com/deepseek-ai/deepseek-harness) in isolated,
extensible sessions with a [FreeHand](https://github.com/microsoft/FreeHand)-style
default environment.

- **Every session is its own dsh process** with its own profile under the
  project's `.dsh/state/` — a plugin installed in one session is invisible to
  every other session.
- **FreeHand by default**: one bash tool (+ jobs), a ~150-word runtime
  prompt as the complete system persona, a `[meter]` line before every step,
  a `compact` tool the model calls when *it* judges its context too heavy,
  no plan mode, no injected reminders, no auto-compaction, no approval
  prompts, no sandbox.
- **Sessions extend themselves** from plugin markets (`plugin_market` /
  `plugin_manager`) — and promote what works into the project layer or the
  HOME layer, following the short contract they receive in `AGENTS.md`.
- **One root router, two front-ends**: ACP v1 on stdio (AgentDock, editors)
  and an HTTP JSON API on a unix socket (`freehand-dsh status | sessions |
  new | send | close | logs`).

## Quick start

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/freehand-dsh doctor            # vendor node+dsh+pnpm (pinned), check the stand
.venv/bin/freehand-dsh init              # HOME config + .dsh/ scaffold + AGENTS.md contract
.venv/bin/freehand-dsh market serve &    # optional: local plugin market
.venv/bin/freehand-dsh root              # the root router (ACP on stdio + control socket)
```

Point AgentDock (or any ACP v1 client) at `freehand-dsh root` as the agent
command. Or drive sessions from the CLI:

```sh
freehand-dsh new --cwd ~/IdeaProjects/my-app     # prints a session id
freehand-dsh send <sid> "fix the failing test"   # one prompt, prints the reply
freehand-dsh sessions                           # live + persisted (registry)
freehand-dsh logs <sid>                          # child stderr tail (incl. meter lines)
curl --unix-socket ~/.local/state/freehand-dsh/sock http://localhost/status
```

## Architecture

```
ACP client (AgentDock)                     freehand-dsh CLI
        │ ACP v1 stdio                          │ HTTP over unix socket
        ▼                                       ▼
┌─ root dsh ───────────────────────────────────────────────┐
│ dsh --profile freehand-dsh-root --patch presets/root-     │
│ overlay.yml — the acp-sandbox plugin IS the ACP router    │
└──────────────┬────────────────────────────────────────────┘
               │ session/new → spawn child (one per session)
               ▼
┌─ session child ──────────────────────────────────────────┐
│ dsh --profile sess-XXXX --from-default-profile acp \      │
│     --patch ~/.dsh/freehand-dsh/patch.yml \   ← HOME      │
│     --patch <ws>/.dsh/cordis.patch.yml         ← PROJECT │
│ env: DSH_HOME=<ws>/.dsh/state  DSH_PERMISSION_MODE=...    │
│ tools: bash(+jobs) · plugin_market · plugin_manager ·     │
│        compact · [meter] line before every step           │
└───────────────────────────────────────────────────────────┘
```

## Configuration layers

Later wins; every layer is plain files the sessions edit with bash.

| Layer | File | Applies to | Writable by sessions |
|---|---|---|---|
| HOME (global default) | `~/.dsh/freehand-dsh/patch.yml` | all new sessions, everywhere | if the file is writable (read-only ⇒ promotion lands in the project layer instead) |
| Project | `<ws>/.dsh/cordis.patch.yml`, `.dsh/package.json` | every session of the project (new at spawn; live ones via dsh's HMR) | always — it is the project tree |
| Session | profile under `<ws>/.dsh/state/profiles/` | only this session's process | always (plugin_manager installs here) |

- Runtime state (profiles, session store, logs) is project-local
  (`.dsh/state/`, gitignored) — the user's own `~/.dsh` is never touched.
- Credentials never enter config files: the HOME layer's provider row uses
  `apiKeyEnv` (`ZAI_TOKEN`) and keys arrive through the environment.
- The **contract** sessions see is a managed block in the project's
  `AGENTS.md` (appended by `init`, only-if-missing): what each layer is,
  how to promote a plugin, where skills live.

## FreeHand conformance

| FreeHand decision | freehand-dsh |
|---|---|
| ~200-word runtime prompt, no rules | persona `complete: true` (presets/home.patch.yml) |
| One bash tool, model-set timeouts, detached jobs | `tool-bash` + `tool-jobs`; fs/web/todo/goal/subagent/team/workflow tools disabled |
| Meter after every turn: context, tokens (+cached), cost, elapsed | `plugins/meter` — turn/step, context pressure, session tokens, elapsed (cost pending a public dsh pricing API) |
| The model manages its own context | compaction `auto: false` + the `compact` tool (append-only logs cannot be hand-edited — the one honest adaptation) |
| No sandbox, no approval prompts | `DSH_PERMISSION_MODE=danger-full-access` for root and children |
| Skills as files the model reads itself | `tool-skill` off; skills in `.dsh/skills/` |
| No preset workflows/plan mode | `plan-mode` off; no injected reminders (`repeat-tool-reminder`, `tool-result-pruner` off) |

## Plugin market

`plugin_market` / `plugin_manager` are dsh's own; the HOME layer configures
index sources — community indexes (URLs) and/or the local market
(`freehand-dsh market serve` = format-1 `index.json` + a minimal npm
registry; `market publish <dir>` packs a plugin, versions are immutable).
Promotion into the project layer: `pnpm add` in `.dsh/` + an insert row with
a **file-relative module path** (bare module names resolve only from session
profiles).

## Tests

`pytest tests/` — real dsh processes and real LLM turns (zai/glm-5.3 via
`ZAI_TOKEN`); skipped without the token. 17 tests: isolation (market install
is process-private), root router (initialize/list/registry/resume), preset
composition (`--dump-config`), contract visibility (verified in the durable
session store), minimal tool surface, read-only HOME, live promotion,
control socket, meter, compact.

## Security

FreeHand has no sandbox and neither does this toolkit: process-per-session
is isolation of *configuration*, not a security boundary. Commands run as
you. Draw the boundary around the toolkit (container/VM) for untrusted code.

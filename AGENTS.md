# dsh-freehand — agent conventions

dsh-freehand turns plain `dsh` into isolated extensible sessions. The runtime
is configuration only: a clone of this repository IS the project's `.dsh/`
directory. Launch (from the project root):

```
dsh acp --patch .dsh/root.patch.yml
```

The shipped `acp` profile provides bundles `[dsh-base, dsh-acp-app]`;
`root.patch.yml` disables the stock bridge row and mounts
`plugins/acp-sandbox` (the session router + control socket). There is no
wrapper, no global setup, and nothing is written to `~/.dsh`.

## Layer chain

Per child (later wins):

1. bundles (shipped `acp` template: dsh-base, dsh-acp-app)
2. profile patch (`sess-XXXXXXXX`, empty — seeded by `--from-default-profile acp`
   under `DSH_HOME=<repo>/state`)
3. home layer — the user's `~/.dsh/cordis.patch.yml` (providers, model; the
   router passes it explicitly because children run with their own DSH_HOME)
4. this clone's `cordis.patch.yml` — the FreeHand preset + project rows
   (promotion appends insert rows; relative `name:` paths anchor beside the
   file: `./plugins/...`, `./node_modules/...`)

Plugin `name:` paths in any patch anchor beside that patch file
(`anchorInsertedPluginNames` in dsh-app-boot) — that is why no `plugins`
symlink exists anywhere.

The router resolves everything from `import.meta.url` (plugins/acp-sandbox →
repo root): child `DSH_HOME=<repo>/state`, logs `state/logs/`, registry
`state/sandbox-registry.json`, control socket
`${XDG_RUNTIME_DIR:-/tmp}/dsh-freehand-<hash8>.sock` with the pointer file
`state/root.sock`. The pilot child (`fh-pilot`) also lives under `state/`.

No session may dead-end in the router: `session/load` of a live session is
idempotent; a child that dies without `session/close` is dropped from the
live map (reload respawns it from the durable store); closing always wins,
killing an unresponsive child; prompt timeouts
(`FREEHAND_PROMPT_TIMEOUT_MS`, 30 min default; `FREEHAND_CALL_TIMEOUT_MS`
for routing calls) abandon the reply, never the session — late responses
are logged. The integration test for all of this lives on `dev`
(`tests/acp-sandbox.test.mjs`, stub children, no LLM).

## Repository layout (master = runtime only)

- `cordis.patch.yml` — FreeHand preset + project layer. Sessions never edit
  it: promotions go through `promoted.txt`.
- `promoted.txt` — the promotion list (one package name per line); the
  router validates it against `.dsh/node_modules` and generates
  `state/promoted.generated.patch.yml` (absolute file-URL rows, watched by
  every child via HMR). Sessions append names only — no YAML from models.
- `root.patch.yml` — mounts the router over the shipped `acp` profile.
- `plugins/` — `acp-sandbox` (router), `meter` ([meter] line), `compact`
  (idle compaction on `compact` tool). All dependency-free (node: builtins
  only; meter resolves zod from the running dsh installation via argv[1]).
- `package.json` — promotion target; `"type": "module"` (plugins are ESM).
- `README.md` — the Russian setup guide (the only user documentation).

## Tests (dev branch)

Tests live on the `dev` branch and run against a scratch stand:

```sh
git worktree add ../dsh-freehand-dev dev
cd ../dsh-freehand-dev
python3 -m venv .venv && .venv/bin/pip install pytest
.venv/bin/pytest tests/ -v
```

Requirements: `ZAI_TOKEN` in the environment (real LLM turns, zai/glm-5.3 —
structural checks are preferred over model-dependent ones; rerun before
diagnosing flakes), `git`, and network for the first vendor install
(`tests/vendor.py` pins node 24.24.0 + dsh 0.3.0-rc.4 + pnpm into
`$FH_TEST_STAND/vendor`, default `/tmp/opencode/fh-stand`).

One suite needs none of that: `tests/acp-sandbox.test.mjs` (wrapped by
`tests/test_acp_sandbox_deadlock.py`) exercises the router's deadlock
recovery with a stub dsh child — plain `node` (>= 18) on PATH, no stand,
no LLM:

```sh
node tests/acp-sandbox.test.mjs
```

The stand mirrors the README flow exactly: a fake `HOME`, `git clone` of this
repository into `<ws>/.dsh`, then the bare `dsh acp --patch .dsh/root.patch.yml`.
Ground truth comes from the durable session store (zstd frames,
`compression.zstd`), child stderr logs (meter/compact lines), the control
socket (CLI path), and `--dump-config` probes (composition).

## Conventions

- Runtime files only on master; test machinery belongs to `dev`.
- The preset rows in `cordis.patch.yml` are the toolkit's (updated by git
  pull) and are never edited by sessions; promotions live in `promoted.txt`
  and are compiled by the router.
- Plugin versions on a market are immutable; local-market plugins must be
  dependency-free (project-layer plugins load from the clone's node_modules).
- The persona text in `cordis.patch.yml` is the complete system prompt
  (`complete: true`): FreeHand's own wording plus the tooling-extension
  contract, nothing else.

# freehand-dsh

Run [dsh](https://github.com/deepseek-ai/deepseek-harness) in isolated,
extensible sessions with a [FreeHand](https://github.com/microsoft/FreeHand)-style
default environment.

- Every session is its own dsh process with its own profile — a plugin
  installed in one session is invisible to every other session.
- Every session can browse and install from plugin markets
  (`plugin_market` / `plugin_manager`).
- Sessions extend themselves, their project, or the global default:
  HOME config (`~/.dsh/freehand-dsh/patch.yml`) < project config
  (`<ws>/.dsh/`) < session installs. The contract is in `.dsh/AGENTS.md`.
- One root dsh process routes ACP: connect AgentDock (or any ACP v1 client)
  once, drive all sessions through it.

```
freehand-dsh doctor && freehand-dsh init
freehand-dsh market serve &
freehand-dsh root            # ACP on stdio — point your editor here
```

Status: **M0 (prototype transferred to the new architecture)** — see
`AGENTS.md` for the layout and `tests/` for the verification scenarios.

Security note: FreeHand has no sandbox and neither does this toolkit.
Process-per-session is isolation of *configuration*, not a security boundary.

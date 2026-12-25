# freehand-dsh: how this workspace's sessions are configured

MARKER: FHDSH-AGENTS-MD

You run inside a freehand-dsh session: an isolated dsh process. What you can
extend, and where it applies:

- HOME layer: the global default patch every session receives (the path is
  in the HOME config file this harness was launched with; ask the user or
  check $FREEHAND_DSH_HOME_CONFIG). Edit it with bash when a change should
  outlive this project; keep the provider row (keys come from the
  environment).
- Project layer (`.dsh/cordis.patch.yml` + `.dsh/package.json`): shared by
  every session of THIS project. Edit with bash: new sessions read the file
  at spawn, and running sessions pick the change up through dsh's live
  config reload. Promote a plugin:
  `cd .dsh && pnpm add <name>@<version>` (add `--registry <url>` with the
  registry from the market listing when it differs from .npmrc), then in
  `.dsh/cordis.patch.yml` REPLACE the `[]` placeholder with an insert row
  (the file must stay one YAML list — never append after `[]`):
  ```
  - insert:
      - id: tool-<id>
        name: './node_modules/<name>/lib/index.js'
  ```
  The `name` MUST be this file-relative path — a bare module name resolves
  only from session profiles, not from the project layer.
- Session layer: install plugins through `plugin_manager` — they live only in
  this session's process; no other session sees them.
- Never write credentials into these files; provider keys resolve from the
  environment.
- Skills are files: `.dsh/skills/<name>/SKILL.md` — list and read them
  yourself when a task matches.

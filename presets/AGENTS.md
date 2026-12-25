# freehand-dsh: how this workspace's sessions are configured

MARKER: FHDSH-AGENTS-MD

You run inside a freehand-dsh session: an isolated dsh process. What you can
extend, and where it applies:

- HOME layer (`{{HOME_CONFIG}}`): the global default for all NEW sessions
  everywhere. Edit it with bash when a change should outlive this project;
  keep the provider row (keys come from the environment).
- Project layer (`.dsh/cordis.patch.yml` + `.dsh/package.json`): the default
  for NEW sessions of THIS project. Edit with bash. Promote a plugin:
  `cd .dsh && pnpm add <name>@<version>`, then an insert row in
  `.dsh/cordis.patch.yml` naming the module.
- Session layer: install plugins through `plugin_manager` — they live only in
  this session's process; no other session sees them.
- Never write credentials into these files; provider keys resolve from the
  environment.
- Skills are files: `.dsh/skills/<name>/SKILL.md` — list and read them
  yourself when a task matches.

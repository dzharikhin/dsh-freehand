"""M1: the FreeHand preset reaches every session child.

- Composition (no LLM): ``--dump-config`` with the seed profile patch +
  project patch shows the preset rows — plan-mode off, extra tools off,
  compaction manual, persona complete, plugin tools on.
- Contract (LLM): every session sees the layer contract (a managed block in
  the project's AGENTS.md) in its workspace instructions — verified in the
  durable session store, not just the model's answer.
- Tool surface (LLM): the model lists its tools — bash (+ jobs) plus the
  plugin tools, nothing else model-facing.
- Read-only seed (LLM): the seed profile patch is config; making it
  read-only must not block sessions (the project layer keeps working).
"""

import re
import subprocess
from pathlib import Path

from conftest import MARKER, PROMPT_MARKER, new_session, session_store_text
from dsh_freehand import paths

PROMPT_TOOLS = (
    "List the exact names of the tools available to you in this session, "
    "one name per line, nothing else."
)

BANNED_TOOLS = [
    "ask_user_question", "exit_plan_mode", "skill",
    "todo_write", "update_goal", "web_search", "web_fetch",
    "subagent", "subagent_fork", "send_message", "workflow",
    "read_file", "write_file", "list_files", "glob", "grep", "edit",
]


def _composed_rows(workspace) -> dict:
    """Rows of the composed config a session child would boot with.

    Uses a scratch probe DSH_HOME (no home layer) so the measurement covers
    exactly what the router passes: seed patch + project patch.
    """
    import tempfile

    profile = "preset-probe"
    probe_home = Path(tempfile.mkdtemp(prefix="fh-probe-home-"))
    env = paths.root_env()
    env["DSH_HOME"] = str(probe_home)
    args = [str(paths.dsh_bin()), "--profile", profile,
            "--from-default-profile", "acp", "--dump-config"]
    warmup = subprocess.run(args, env=env, capture_output=True, text=True, timeout=300)
    assert warmup.returncode == 0, warmup.stderr[-2000:]
    seed_patch = paths.root_home() / "profiles" / paths.SEED_PROFILE / "cordis.patch.yml"
    args = [str(paths.dsh_bin()), "--profile", profile,
            "--patch", str(seed_patch)]
    project_patch = workspace / ".dsh" / "cordis.patch.yml"
    if project_patch.exists():
        args += ["--patch", str(project_patch)]
    args += ["--dump-config"]
    result = subprocess.run(
        args, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    rows = {}
    for block in re.split(r"(?m)^(?=- id: )", result.stdout):
        match = re.match(r"- id: (\S+)", block)
        if match:
            rows[match.group(1)] = block
    return rows


def test_composition_matches_freehand_preset(workspace):
    rows = _composed_rows(workspace)

    off = [
        "plan-mode", "tool-skill", "repeat-tool-reminder", "tool-result-pruner",
        "tool-fs", "tool-fs-search", "tool-web", "tool-todo", "tool-goal",
        "tool-subagent", "tool-subagent-fork", "tool-subagent-control",
        "tool-agent-team", "tool-workflow",
    ]
    for row_id in off:
        assert row_id in rows, f"row {row_id} missing from composition"
        assert "disabled: true" in rows[row_id], f"{row_id} not disabled"

    for row_id in ("tool-bash", "tool-jobs"):
        assert row_id in rows
        assert "disabled: true" not in rows[row_id], f"{row_id} disabled"

    assert "auto: false" in rows["compaction-basic"]
    assert "disabled: false" in rows["tool-plugin-manager"]
    assert "plugin-market" in rows, "plugin-market service row missing"
    assert "wangyutansheng/dsh-market-index/main/index.json" in rows["plugin-market"], \
        "the public community index is not configured"
    assert "tool-plugin-market" in rows, "plugin_market tool row missing"
    assert "dsh-freehand-persona" in rows
    assert "complete: true" in rows["dsh-freehand-persona"]
    assert "You are a coding agent." in rows["dsh-freehand-persona"]
    # Provider/model selection is the user's ~/.dsh domain, not ours.
    assert "llm-pi-ai-zai" not in rows, "provider route leaked into the preset"
    assert "pnpmCommand" not in rows["plugin-manager"], "pnpm should resolve from PATH"
    assert "maxBytes: 65536" in rows["agent-instructions"]
    assert "plugins/meter/index.js" in rows["dsh-freehand-meter"]
    assert "plugins/compact/index.js" in rows["dsh-freehand-compact"]


def test_contract_visible_to_session(root_client, workspace):
    session = new_session(root_client, workspace)
    root_client.prompt(session, PROMPT_MARKER, timeout=600)
    text = root_client.session_texts(session)
    assert MARKER in text, f"contract marker not visible: {text[-500:]}"
    assert "NO_INSTRUCTIONS" not in text
    # Ground truth: the instruction reminder is durable in the session store.
    store = session_store_text(workspace, session)
    assert MARKER in store, "contract not in the session store's instruction chain"


def test_tool_surface_is_minimal(root_client, workspace):
    session = new_session(root_client, workspace)
    root_client.prompt(session, PROMPT_TOOLS, timeout=600)
    text = root_client.session_texts(session).lower()
    assert "bash" in text, f"bash tool missing: {text}"
    assert "plugin_market" in text.replace("-", "_"), text
    assert "plugin_manager" in text.replace("-", "_"), text
    for banned in BANNED_TOOLS:
        assert banned not in text, f"banned tool {banned} present:\n{text}"


def test_readonly_seed_does_not_block_sessions(root_client, workspace):
    # The seed profile patch is config, not state: a read-only file must not
    # stop sessions (their runtime state lives in .dsh/state). NB: running as
    # root, file modes do not block writes — this asserts the boot path.
    seed_patch = paths.root_home() / "profiles" / paths.SEED_PROFILE / "cordis.patch.yml"
    mode = seed_patch.stat().st_mode
    try:
        seed_patch.chmod(0o444)
        session = new_session(root_client, workspace)
        root_client.prompt(session, "Reply with exactly: RO-OK", timeout=600)
        assert "RO-OK" in root_client.session_texts(session)
    finally:
        seed_patch.chmod(mode)

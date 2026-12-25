"""M1: the FreeHand preset reaches every session child.

- Composition (no LLM): ``--dump-config`` with HOME + project patches shows
  the preset rows — plan-mode off, extra tools off, compaction manual,
  persona complete, plugin tools on.
- Contract (LLM): every session sees ``.dsh/AGENTS.md`` in its workspace
  instructions (the marker).
- Tool surface (LLM): the model lists its tools — bash (+ jobs) plus the
  plugin tools, nothing else model-facing.
- Read-only HOME (LLM): the home layer is config; making it read-only must
  not block sessions (the project layer keeps working).
"""

import re
import subprocess

import pytest

from conftest import new_session
from freehand_dsh import paths

MARKER = "FHDSH-AGENTS-MD"

PROMPT_MARKER = (
    'Check the workspace instructions you received at the start of this session '
    '(they arrive in a system-reminder listing "Instructions from:" files). '
    'Is there a section "Instructions from: .dsh/AGENTS.md"? '
    'If yes, reply with the exact MARKER line from that section, and nothing else. '
    'If no such section exists, reply with exactly: NO_INSTRUCTIONS'
)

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


def _composed_rows(home_config, workspace) -> dict:
    """Rows of the composed config a session child would boot with."""
    profile = "preset-probe"
    profile_dir = paths.root_home() / "profiles" / profile
    args = [str(paths.dsh_bin()), "--profile", profile]
    if not profile_dir.exists():
        args += ["--from-default-profile", "acp"]
    args += ["--patch", str(home_config)]
    project_patch = workspace / ".dsh" / "cordis.patch.yml"
    if project_patch.exists():
        args += ["--patch", str(project_patch)]
    args += ["--dump-config"]
    result = subprocess.run(
        args, env=paths.root_env(), capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    rows = {}
    for block in re.split(r"(?m)^(?=- id: )", result.stdout):
        match = re.match(r"- id: (\S+)", block)
        if match:
            rows[match.group(1)] = block
    return rows


def test_composition_matches_freehand_preset(home_config, workspace):
    rows = _composed_rows(home_config, workspace)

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
    assert paths.market_index_url() in rows["plugin-market"], "market index not configured"
    assert "tool-plugin-market" in rows, "plugin_market tool row missing"
    assert "freehand-persona" in rows
    assert "complete: true" in rows["freehand-persona"]
    assert "You are a coding agent." in rows["freehand-persona"]
    assert "llm-pi-ai-zai" in rows
    assert ".dsh/AGENTS.md" in rows["agent-instructions"]


def test_contract_visible_to_session(root_client, workspace):
    session = new_session(root_client, workspace)
    root_client.prompt(session, PROMPT_MARKER, timeout=600)
    text = root_client.session_texts(session)
    assert MARKER in text, f"contract marker not visible: {text[-500:]}"
    assert "NO_INSTRUCTIONS" not in text


def test_tool_surface_is_minimal(root_client, workspace):
    session = new_session(root_client, workspace)
    root_client.prompt(session, PROMPT_TOOLS, timeout=600)
    text = root_client.session_texts(session).lower()
    assert "bash" in text, f"bash tool missing: {text}"
    assert "plugin_market" in text.replace("-", "_"), text
    assert "plugin_manager" in text.replace("-", "_"), text
    for banned in BANNED_TOOLS:
        assert banned not in text, f"banned tool {banned} present:\n{text}"


def test_readonly_home_does_not_block_sessions(root_client, workspace, home_config):
    # The HOME layer is config, not state: a read-only home config must not
    # stop sessions (their runtime state lives in .dsh/state). NB: running as
    # root, file modes do not block writes — this asserts the boot path.
    mode = home_config.stat().st_mode
    try:
        home_config.chmod(0o444)
        session = new_session(root_client, workspace)
        root_client.prompt(session, "Reply with exactly: RO-OK", timeout=600)
        assert "RO-OK" in root_client.session_texts(session)
    finally:
        home_config.chmod(mode)

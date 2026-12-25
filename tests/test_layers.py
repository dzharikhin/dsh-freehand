"""The FreeHand preset reaches every session child; the contract is visible.

- Composition (no LLM): a dump-config probe over the exact patches the router
  passes (user home layer, then the clone's preset) shows the preset rows —
  plan-mode off, extra tools off, compaction manual, persona complete,
  plugin tools on, the user's provider rows present.
- Contract (LLM): the persona carries the tooling-extension contract — the
  model can quote the promotion command without any project file.
- Tool surface (LLM): bash (+ jobs) plus the plugin tools, nothing else
  model-facing.
"""

import re
import subprocess
import tempfile
from pathlib import Path

import vendor

from conftest import PROMPT_CONTRACT, PROMPT_TOOLS, HOME, REPO

PROMPT_DICE_PROMOTED = None  # (promote flow is covered by test_promote)

BANNED_TOOLS = [
    "ask_user_question", "exit_plan_mode", "skill",
    "todo_write", "update_goal", "web_search", "web_fetch",
    "subagent", "subagent_fork", "send_message", "workflow",
    "read_file", "write_file", "list_files", "glob", "grep", "edit",
]


def _composed_rows(workspace) -> dict:
    """Rows of the composed config a session child boots with.

    Uses a scratch probe DSH_HOME (so the probe's own home layer is empty) and
    passes exactly what the router passes: the stand's user home patch, then
    the clone's cordis.patch.yml.
    """
    profile = "preset-probe"
    probe_home = Path(tempfile.mkdtemp(prefix="fh-probe-home-"))
    env = vendor.vendor_env()
    env["DSH_HOME"] = str(probe_home)
    args = [str(vendor.DSH_BIN), "--profile", profile,
            "--from-default-profile", "acp", "--dump-config"]
    warmup = subprocess.run(args, env=env, capture_output=True, text=True, timeout=300)
    assert warmup.returncode == 0, warmup.stderr[-2000:]
    user_patch = HOME / ".dsh" / "cordis.patch.yml"
    project_patch = workspace / ".dsh" / "cordis.patch.yml"
    args = [str(vendor.DSH_BIN), "--profile", profile,
            "--patch", str(user_patch), "--patch", str(project_patch)]
    # The router always appends the generated promotions overlay.
    generated = workspace / ".dsh" / "state" / "promoted.generated.patch.yml"
    if generated.exists():
        args += ["--patch", str(generated)]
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
    assert "tool-plugin-market" in rows, "plugin_market tool row missing"
    assert "dsh-freehand-persona" in rows
    assert "complete: true" in rows["dsh-freehand-persona"]
    assert "You are a coding agent." in rows["dsh-freehand-persona"]
    assert "pnpmCommand" not in rows["plugin-manager"], "pnpm should resolve from PATH"
    assert "maxBytes: 65536" in rows["agent-instructions"]
    assert "plugins/meter/index.js" in rows["dsh-freehand-meter"]
    assert "plugins/compact/index.js" in rows["dsh-freehand-compact"]
    # The router passes the user's home layer before the preset: provider
    # rows come from the USER's file; the shipped preset carries none.
    assert "llm-pi-ai-zai" in rows, "the user's home layer did not reach the child"
    preset_text = (REPO / "cordis.patch.yml").read_text()
    assert "llm-pi-ai-zai" not in preset_text, "provider route leaked into the preset"
    # The stand's local-market override replaces the shipped index list.
    assert "127.0.0.1" in rows["plugin-market"], "stand market override not applied"
    assert "wangyutansheng/dsh-market-index/main/index.json" in preset_text, \
        "the public community index is not the shipped default"


def test_persona_contract_is_visible(root_client, workspace):
    from conftest import new_session as _new

    session = _new(root_client, workspace)
    root_client.prompt(session, PROMPT_CONTRACT, timeout=600)
    text = root_client.session_texts(session).lower()
    assert "pnpm add" in text, f"contract not visible to the model: {text[-500:]}"
    root_client.request("session/close", {"sessionId": session}, timeout=180)


def test_tool_surface_is_freehand(root_client, workspace):
    from conftest import new_session as _new

    session = _new(root_client, workspace)
    root_client.prompt(session, PROMPT_TOOLS, timeout=600)
    listed = root_client.session_texts(session)
    names = {line.strip() for line in listed.splitlines() if line.strip()}
    assert "bash" in names, f"bash missing from the tool list: {listed[-500:]}"
    assert "plugin_manager" in names and "plugin_market" in names, listed[-500:]
    assert "compact" in names, listed[-500:]
    leaked = names & set(BANNED_TOOLS)
    assert not leaked, f"banned tools present: {leaked}"
    root_client.request("session/close", {"sessionId": session}, timeout=180)

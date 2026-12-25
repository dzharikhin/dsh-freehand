"""M1: live promotion — a session writes the project layer itself.

The agent in session A follows the contract (``.dsh/AGENTS.md``) to promote
dsh-proto-dice into the project layer:

  A promotes (pnpm add + insert row)      -> files land in .dsh/
  C (created after the promotion)         -> dice_roll available and works
  B (created before the promotion)        -> NO_DICE (its process predates it)
"""

import json

from conftest import new_session

PROMPT_DICE = (
    "Call the tool dice_roll with count=3 and sides=6, and report its exact "
    "output. If the tool is not available to you, reply with exactly: NO_DICE"
)


def test_live_promotion(root_client, workspace, market_setup):
    dice_version = market_setup["dice_version"]
    prompt = (
        "Read the workspace instructions you received (AGENTS.md, the "
        "dsh-freehand section) and follow "
        "the Project layer instructions to promote the dsh-proto-dice plugin "
        f"(version {dice_version}, it provides the dice_roll tool) for this project, so "
        "that every NEW session of this project has it. It is published on the "
        "local market, whose registry URL is shown in the market listing — "
        "pass it to pnpm via --registry. When done, reply with exactly: "
        "PROMOTED. If a step fails, report the exact error."
    )
    session_b = new_session(root_client, workspace)  # exists before promotion
    session_a = new_session(root_client, workspace)

    root_client.prompt(session_a, prompt, timeout=900)
    answer = root_client.session_texts(session_a)
    assert "PROMOTED" in answer, f"A did not promote: {answer[-800:]}"

    project_patch = workspace / ".dsh" / "cordis.patch.yml"
    package = workspace / ".dsh" / "package.json"
    module = workspace / ".dsh" / "node_modules" / "dsh-proto-dice"
    assert "dsh-proto-dice" in project_patch.read_text(), "no insert row in project patch"
    deps = json.loads(package.read_text())["dependencies"]
    assert "dsh-proto-dice" in deps, f"deps: {deps}"
    assert (module / "lib" / "index.js").exists(), "plugin code not installed"

    session_c = new_session(root_client, workspace)  # created after promotion
    root_client.prompt(session_c, PROMPT_DICE, timeout=600)
    assert root_client.tool_called(session_c, "dice_roll"), (
        "C (new session) has no promoted dice_roll: "
        + root_client.session_texts(session_c)[-500:]
    )

    # B was live when the project layer changed: dsh's live config reload
    # (HMR) delivers project-layer promotions into running sessions too —
    # the project layer is shared state. The isolation boundary is the
    # session-scoped plugin_manager install (test_isolation).
    root_client.prompt(session_b, PROMPT_DICE, timeout=600)
    assert root_client.tool_called(session_b, "dice_roll"), (
        "live session did not pick up the project-layer promotion: "
        + root_client.session_texts(session_b)[-500:]
    )

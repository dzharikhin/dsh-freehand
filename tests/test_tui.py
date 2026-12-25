"""TUI mode (optional terminal surface): FreeHand as an agent preset.

dsh-tui requires a real TTY, so the interactive surface cannot be driven
here. The suite verifies the documented machine setup and the composition:
the one-time native install ('dsh plugin --profile dsh-freehand-tui add
@tomowang/dsh-tui') yields the bundles [dsh-base, dsh-tui], and the boot
composition over tui.patch.yml shows the freehand preset (registry default),
the project-local session store root, and no re-enabled host agent-plane
rows (dsh-tui moved them behind presets — doubling them would register
tools twice).
"""

import json
import subprocess

import pytest

import vendor

TUI_PROFILE = "dsh-freehand-tui"


@pytest.fixture(scope="session")
def tui_profile(home_layer):
    """One-time documented install (runs pnpm in the profile under HOME)."""
    env = vendor.vendor_env()
    env["HOME"] = str(home_layer)
    result = subprocess.run(
        [str(vendor.DSH_BIN), "plugin", "--profile", TUI_PROFILE,
         "add", "@tomowang/dsh-tui"],
        env=env, capture_output=True, text=True, timeout=900,
    )
    if result.returncode != 0:
        pytest.skip(f"tui bundle install failed (network?): {result.stderr[-300:]}")
    return home_layer / ".dsh" / "profiles" / TUI_PROFILE


def test_tui_profile_bundles(tui_profile):
    manifest = json.loads((tui_profile / "package.json").read_text())
    bundles = manifest["dsh"]["profile"]["bundles"]
    assert "@tomowang/dsh-tui" in bundles
    assert "@deepseek-ai/dsh-base" in bundles


def test_tui_composition(workspace, tui_profile, home_layer):
    """dump-config over the documented TUI launch (no TTY needed)."""
    env = vendor.vendor_env()
    env["HOME"] = str(home_layer)
    result = subprocess.run(
        [str(vendor.DSH_BIN), "--profile", TUI_PROFILE,
         "--patch", ".dsh/tui.patch.yml", "--dump-config"],
        env=env, cwd=str(workspace), capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    dump = result.stdout
    assert "@tomowang/dsh-tui" in dump, "the tui bundle layer is not applied"
    assert "preset-freehand" in dump, "the freehand agent preset is missing"
    assert "You are a coding agent" in dump, "the freehand persona is missing"
    assert "- id: agent-preset-registry" in dump
    assert "default: freehand" in dump, "freehand is not the default preset"
    assert "session-persistence-jsonl" in dump
    assert ".dsh/state/sessions" in dump, "the project-local store root is missing"
    assert "plugins/compact/index.js" in dump, "the freehand compact tool is missing"
    # The TUI bundle disables the host agent-plane rows; our patch must not
    # re-enable them (double tool registration).
    host_rows = dump.split("# == @deepseek-ai/dsh-base, patched by @tomowang/dsh-tui\n")[1]
    tool_fs = host_rows.split("- id: tool-fs\n", 1)[1].split("- id: ", 1)[0]
    assert "disabled: true" in tool_fs, "tool-fs host row was re-enabled"

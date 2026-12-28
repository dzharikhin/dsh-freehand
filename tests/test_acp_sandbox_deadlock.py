"""Deadlock-recovery contract of the acp-sandbox router (no LLM needed).

Wraps ``tests/acp-sandbox.test.mjs``: a self-contained node script that
copies the plugin and a stub dsh child into a temp sandbox and drives the
router over its ACP stdio front-end. Scenarios are the failure modes that
used to dead-end a session — idempotent session/load, dead children
dropped from the live map, forced close against a hung child, prompt
timeout with a logged late response, concurrent duplicate loads, pilot
respawn. See the script header for the full list.

Requires plain ``node`` (>= 18) on PATH — no vendored stand, no ZAI_TOKEN;
the stub child replaces dsh entirely. Skips when node is missing.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "acp-sandbox.test.mjs"


def test_acp_sandbox_no_deadlock() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node (>= 18) not on PATH")
    result = subprocess.run(
        [node, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(HERE.parent),
    )
    assert result.returncode == 0, (
        f"acp-sandbox deadlock suite failed:\n{result.stdout}\n{result.stderr}"
    )

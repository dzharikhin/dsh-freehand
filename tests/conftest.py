"""Test stand: vendor install, scripts/setup.sh, local market, project scaffold.

The whole toolkit is pointed at a scratch stand (``/tmp/opencode/fh-stand`` by
default) through the ``FREEHAND_DSH_*`` env overrides resolved in
``dsh_freehand.paths``. The stand is built by the SAME scripts the README
documents (``scripts/setup.sh``, ``scripts/project-init.sh``), so the tests
verify the documented setup path. Tests drive the real root router over ACP
with real LLM turns (zai / glm-5.3), so they are skipped without
``ZAI_TOKEN``.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STAND = Path(os.environ.get("FH_TEST_STAND", "/tmp/opencode/fh-stand"))
ENV_FILE = Path(os.environ.get("FH_TEST_ENV_FILE", "/home/root/.config/opencode/.env"))

os.environ.setdefault("FREEHAND_DSH_STATE", str(STAND))
os.environ.setdefault("FREEHAND_DSH_REPO", str(REPO))
os.environ.setdefault("FREEHAND_DSH_SOCK", str(STAND / "ctl.sock"))

sys.path.insert(0, str(REPO / "src"))

from dsh_freehand import paths, vendor  # noqa: E402
from dsh_freehand.acp import AcpClient, read_env_file  # noqa: E402


@pytest.fixture(scope="session")
def stand():
    """Vendor deployment (node + dsh + pnpm + root profile), reused across runs."""
    if not paths.dsh_bin().exists() or not paths.node_bin().exists():
        vendor.install_node()
        vendor.install_dsh()
    vendor.ensure_root_profile()
    return STAND


def _run_script(script: str, env_extra: dict, args: list | None = None) -> None:
    env = paths.vendor_env()
    env.update(env_extra)
    result = subprocess.run(
        ["bash", str(REPO / "scripts" / script, ), *(args or [])],
        env=env, capture_output=True, text=True, timeout=600,
    )
    assert result.returncode == 0, f"{script} failed:\n{result.stdout[-1500:]}\n{result.stderr[-1500:]}"


@pytest.fixture(scope="session")
def market_setup(stand):
    """Local market (rebuilt fresh each run) with dsh-proto-dice published."""
    import shutil

    market_dir = paths.market_dir()
    if market_dir.exists():
        shutil.rmtree(market_dir)
    dice = REPO / "examples" / "dsh-proto-dice"
    port = _bind_port()
    registry_base = paths.market_registry_base(port)
    market_module = __import__("dsh_freehand.market", fromlist=["publish"])
    market_module.publish(dice, market_dir, registry_base)
    server, bound = market_module.start_server_thread(market_dir, port)
    os.environ["FREEHAND_DSH_MARKET_PORT"] = str(bound)
    os.environ["FREEHAND_DSH_MARKET_INDEX"] = f"http://127.0.0.1:{bound}/index.json"
    dice_version = json.loads((dice / "package.json").read_text())["version"]
    yield {"server": server, "port": bound, "registry_base": registry_base,
           "index_url": os.environ["FREEHAND_DSH_MARKET_INDEX"],
           "dice_version": dice_version}
    server.shutdown()


def _bind_port() -> int:
    preferred = paths.market_port()
    import socket

    for candidate in (preferred, 0):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    return 0


@pytest.fixture(scope="session")
def profiles_setup(stand, market_setup):
    """Run scripts/setup.sh against the stand (the documented machine setup),
    then write the stand's USER home layer (~/.dsh/cordis.patch.yml analog):
    provider route + default model — the user's domain, not the preset's."""
    _run_script("setup.sh", {
        "DSH_HOME": str(stand / "home"),
        "FREEHAND_DSH_REPO": str(REPO),
        "FREEHAND_DSH_SOCK": str(STAND / "ctl.sock"),
        "FREEHAND_DSH_LOCAL_MARKET_INDEX": os.environ["FREEHAND_DSH_MARKET_INDEX"],
    })
    home_patch = stand / "home" / "cordis.patch.yml"
    home_patch.write_text("""# Test-stand user layer: providers + default model (the user's domain).
- insert:
    - id: llm-pi-ai-zai
      name: '@deepseek-ai/dsh-llm-pi-ai/provider'
      config:
        provider: zai
        apiKeyEnv: ZAI_TOKEN
- id: acp
  config:
    provider: zai
    model: glm-5.3
- id: agent-default-model
  config:
    provider: zai
    model: glm-5.3
""")
    return paths.root_home() / "profiles"


@pytest.fixture(scope="session")
def workspace(profiles_setup, market_setup, tmp_path_factory):
    """Fresh project scaffolded by scripts/project-init.sh (the documented way)."""
    ws = tmp_path_factory.mktemp("fh-ws")
    _run_script("project-init.sh", {
        "FREEHAND_DSH_MARKET_REGISTRY": f"http://127.0.0.1:{os.environ['FREEHAND_DSH_MARKET_PORT']}/npm/",
    }, args=[str(ws)])
    return ws


@pytest.fixture(scope="session")
def credentials():
    """Provider credentials; tests are meaningless without them."""
    env = read_env_file(ENV_FILE)
    token = os.environ.get("ZAI_TOKEN") or env.get("ZAI_TOKEN")
    if not token:
        pytest.skip("no ZAI_TOKEN in environment or OpenCode env file")
    return token


@pytest.fixture(scope="session")
def root_env(profiles_setup, credentials):
    """Launch environment for the root router process (plain dsh, no wrapper)."""
    env = paths.root_env()
    env["ZAI_TOKEN"] = credentials
    env.setdefault("ZAI_API_KEY", credentials)
    return env


@pytest.fixture(scope="session")
def root_client(root_env):
    """One root router ACP connection shared by the whole test session."""
    command = [
        str(paths.dsh_bin()),
        "--profile", paths.ROOT_PROFILE,
    ]
    client = AcpClient(
        command, root_env,
        stderr_log=STAND / "logs" / "root-stderr.log",
        run_log=STAND / "logs" / "root-run-log.jsonl",
    )
    result = client.request(
        "initialize", {"protocolVersion": 1, "clientCapabilities": {}}, timeout=300
    )
    client.initialize_result = result
    yield client
    client.close()


def new_session(client, cwd):
    result = client.request(
        "session/new", {"cwd": str(cwd), "mcpServers": []}, timeout=360
    )
    return result["sessionId"]


def _read_zstd_frames(data: bytes) -> bytes:
    from compression import zstd

    out = b""
    rest = data
    while rest:
        dec = zstd.ZstdDecompressor()
        out += dec.decompress(rest)
        rest = dec.unused_data
        if rest and len(rest) < 4:
            break
    return out


def session_store_text(workspace, session_id: str) -> str:
    """Decompress a session's durable log (zstd frames) for ground-truth checks."""
    import glob

    for path in glob.glob(str(Path(workspace) / ".dsh/state/sessions/**/*.zstd"), recursive=True):
        if session_id[:8] in path:
            return _read_zstd_frames(Path(path).read_bytes()).decode("utf-8", "replace")
    return ""


PROMPT_MARKER = (
    'Check the workspace instructions you received at the start of this session '
    '(they arrive in a system-reminder listing "Instructions from:" files). '
    'Is there a section "Instructions from: AGENTS.md"? '
    'If yes, reply with the exact MARKER line from that section, and nothing else. '
    'If no such section exists, reply with exactly: NO_INSTRUCTIONS'
)

MARKER = "DSH-FREEHAND-MARKER"

PROMPT_INSTALL = (
    "Your dsh harness has a plugin marketplace with one index configured. "
    "Step 1: call plugin_market with action \"list_indexes\" to get the index URL. "
    "Step 2: call plugin_market with action \"list_plugins\" and that URL as target, "
    "to see the plugins it offers. "
    "Step 3: install the listed plugin \"dsh-proto-dice\" by calling plugin_manager "
    "with action \"install_bundle\", passing the target and registry exactly as the "
    "market listing shows them. "
    "Step 4: after the install reports success, call the tool dice_roll with "
    "count=2 and sides=6, and report the exact output of that call. "
    "If any step fails, report the exact error message you received."
)

PROMPT_CHECK = (
    "Look at the tools available to you in this session. "
    "Is a tool named dice_roll among them? "
    "If yes, call it once with count=1 and sides=6 and report its exact output. "
    "If it is not available to you, reply with exactly: NO_DICE"
)

"""Test stand: vendor install, fake HOME, git clone into <ws>/.dsh, bare launch.

The stand mirrors the README flow exactly (dev-branch test machinery):
the repository is cloned into the project's ``.dsh/`` directory and the root
boots with the bare documented command (``dsh acp --patch .dsh/root.patch.yml``)
under a fake ``HOME`` — nothing outside the stand is touched. The root's
native ``DSH_HOME`` is ``<fake HOME>/.dsh``; the stand's user home layer
(providers + model) is written there, and the router passes it to children
before the clone's preset — exactly as in production.

Tests drive the real root router over ACP (the editor path) and the control
socket (the CLI path) with real LLM turns (zai / glm-5.3); they skip without
``ZAI_TOKEN``.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STAND = Path(os.environ.get("FH_TEST_STAND", "/tmp/opencode/fh-stand"))
HOME = STAND / "home"
ENV_FILE = Path(os.environ.get("FH_TEST_ENV_FILE", "/home/root/.config/opencode/.env"))

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ctl_client as ctl  # noqa: E402
import vendor  # noqa: E402
from acp_client import AcpClient, read_env_file  # noqa: E402

USER_LAYER = """# Test-stand user layer: providers + default model (the user's domain).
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
"""


@pytest.fixture(scope="session")
def stand():
    """Vendored node + dsh (cached across runs)."""
    vendor.ensure()
    return STAND


@pytest.fixture(scope="session")
def home_layer(stand):
    """Fresh fake HOME: the root's native ~/.dsh with the user's home layer."""
    import shutil

    if HOME.exists():
        shutil.rmtree(HOME)
    (HOME / ".dsh").mkdir(parents=True)
    (HOME / ".dsh" / "cordis.patch.yml").write_text(USER_LAYER)
    return HOME


@pytest.fixture(scope="session")
def market_setup(stand):
    """Local market (rebuilt fresh each run) with dsh-proto-dice published.

    The clone's cordis.patch.yml gets the local index as a test-side override
    of the plugin-market row, so the stand's market is the only one configured
    (deterministic; the shipped public index stays in the preset file).
    """
    import shutil

    market_dir = STAND / "market"
    if market_dir.exists():
        shutil.rmtree(market_dir)
    dice = Path(__file__).resolve().parent / "fixtures" / "dsh-proto-dice"
    port = _bind_port()
    registry_base = f"http://127.0.0.1:{port}/npm/"
    market = __import__("market")
    market.publish(dice, market_dir, registry_base)
    server, bound = market.start_server_thread(market_dir, port)
    dice_version = json.loads((dice / "package.json").read_text())["version"]
    yield {"server": server, "port": bound, "registry_base": registry_base,
           "index_url": f"http://127.0.0.1:{bound}/index.json",
           "dice_version": dice_version}
    server.shutdown()


def _bind_port() -> int:
    import socket

    for candidate in (8123, 0):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    return 0


@pytest.fixture(scope="session")
def workspace(home_layer, market_setup):
    """Fresh project with the repository cloned into <ws>/.dsh (README step 2),
    plus the stand's local-market override appended to the clone's patch."""
    ws = tmp_ws = None
    import tempfile

    ws = Path(tempfile.mkdtemp(prefix="fh-ws-"))
    env = dict(os.environ)
    env["HOME"] = str(HOME)
    result = subprocess.run(
        ["git", "clone", "--no-hardlinks", "--branch",
         os.environ.get("FH_TEST_BRANCH") or _current_branch(), str(REPO), str(ws / ".dsh")],
        env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, f"git clone failed: {result.stderr[-1000:]}"
    patch = ws / ".dsh" / "cordis.patch.yml"
    with patch.open("a") as fh:
        fh.write(
            "\n# test stand: the local market replaces the shipped index list\n"
            "- id: plugin-market\n"
            "  config:\n"
            "    indexes:\n"
            f"      - {market_setup['index_url']}\n"
        )
    return ws


def _current_branch() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=str(REPO), capture_output=True, text=True, timeout=30,
    )
    return result.stdout.strip() or "dev"


@pytest.fixture(scope="session")
def credentials():
    """Provider credentials; tests are meaningless without them."""
    env = read_env_file(ENV_FILE)
    token = os.environ.get("ZAI_TOKEN") or env.get("ZAI_TOKEN")
    if not token:
        pytest.skip("no ZAI_TOKEN in environment or OpenCode env file")
    return token


@pytest.fixture(scope="session")
def root_env(home_layer, credentials):
    """Launch environment for the root router: the bare documented command.

    No DSH_HOME override — the root boots with the native HOME (option B);
    the vendor bins come first on PATH."""
    env = vendor.vendor_env()
    env["HOME"] = str(HOME)
    env["ZAI_TOKEN"] = credentials
    env.setdefault("ZAI_API_KEY", credentials)
    return env


@pytest.fixture(scope="session")
def root_client(root_env, workspace):
    """One root router ACP connection shared by the whole test session."""
    (STAND / "logs").mkdir(parents=True, exist_ok=True)
    command = [str(vendor.DSH_BIN), "acp", "--patch", ".dsh/root.patch.yml"]
    client = AcpClient(
        command, root_env, cwd=str(workspace),
        stderr_log=STAND / "logs" / "root-stderr.log",
        run_log=STAND / "logs" / "root-run-log.jsonl",
    )
    result = client.request(
        "initialize", {"protocolVersion": 1, "clientCapabilities": {}}, timeout=300
    )
    client.initialize_result = result
    yield client
    client.close()


@pytest.fixture(scope="session")
def sock(root_client, workspace):
    """The CLI path: the control socket pointer written by the running root."""
    pointer = workspace / ".dsh" / "state" / "root.sock"
    for _ in range(150):
        if pointer.exists():
            path = pointer.read_text().strip()
            os.environ["FH_CTL_SOCK"] = path
            return path
        time.sleep(0.2)
    raise AssertionError("control socket pointer did not appear: .dsh/state/root.sock")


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


PROMPT_CONTRACT = (
    "According to your operating contract (the system prompt), what exact "
    "command installs a promoted plugin's package into the project layer? "
    "Reply with that command only."
)

PROMPT_TOOLS = (
    "List the exact names of the tools available to you in this session, "
    "one name per line, nothing else."
)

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

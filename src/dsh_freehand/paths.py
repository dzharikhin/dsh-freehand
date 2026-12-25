"""Path and URL resolution for dsh-freehand.

Every location is derived here, environment override first. Tests point the
whole toolkit at a scratch stand by setting ``FREEHAND_DSH_STATE``.
"""

import os
from pathlib import Path

TOOLKIT_NAME = "dsh-freehand"

ROOT_PROFILE = "dsh-freehand-root"
SEED_PROFILE = "dsh-freehand"

# The public community market index (regenerated daily from the
# awesome-dsh-plugin catalog) — the default `indexes` entry of the seed.
PUBLIC_MARKET_INDEX = (
    "https://raw.githubusercontent.com/wangyutansheng/dsh-market-index/main/index.json"
)


def repo_root() -> Path:
    """Directory of the toolkit installation (presets/, plugins/)."""
    env = os.environ.get("FREEHAND_DSH_REPO")
    if env:
        return Path(env).resolve()
    # src/dsh_freehand/paths.py -> repo root (editable install layout)
    return Path(__file__).resolve().parents[2]


def state_dir() -> Path:
    """Toolkit runtime state (vendor, test root home, market, sockets)."""
    env = os.environ.get("FREEHAND_DSH_STATE")
    if env:
        return Path(env).resolve()
    xdg = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(xdg) / "dsh-freehand"


def root_home() -> Path:
    """DSH_HOME of the root router process (registry, pilot, root profile).

    In production the root runs with the user's default dsh home (no env
    needed); the tests point this at the scratch stand.
    """
    return state_dir() / "home"


def vendor_dir() -> Path:
    return state_dir() / "vendor"


def node_dir() -> Path:
    return vendor_dir() / "node"


def node_bin() -> Path:
    return node_dir() / "bin" / "node"


def npm_bin() -> Path:
    return node_dir() / "bin" / "npm"


def dshroot_dir() -> Path:
    return vendor_dir() / "dshroot"


def dsh_bin() -> Path:
    return dshroot_dir() / "node_modules" / ".bin" / "dsh"


def pnpm_bin() -> Path:
    return dshroot_dir() / "node_modules" / ".bin" / "pnpm"


def market_dir() -> Path:
    return state_dir() / "market"


def market_port() -> int:
    return int(os.environ.get("FREEHAND_DSH_MARKET_PORT", "8123"))




def market_registry_base(port: int | None = None) -> str:
    return f"http://127.0.0.1:{port if port is not None else market_port()}/npm/"


def presets_dir() -> Path:
    return repo_root() / "presets"


def seed_profile_patch_preset() -> Path:
    """Preset template for the seed profile's patch (the global default)."""
    return presets_dir() / "profiles" / f"{SEED_PROFILE}.patch.yml"


def root_profile_patch_preset() -> Path:
    """Preset template for the root router profile's patch."""
    return presets_dir() / "profiles" / f"{ROOT_PROFILE}.patch.yml"


def root_registry_path() -> Path:
    return root_home() / "sandbox-registry.json"


def sock_path() -> Path:
    """Control socket of the root router (default needs no env at all)."""
    env = os.environ.get("FREEHAND_DSH_SOCK")
    if env:
        return Path(env)
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime) / "dsh-freehand.sock"


def vendor_env() -> dict:
    """Environment fragment putting vendored node/dsh/pnpm on PATH."""
    prefix = [str(node_dir() / "bin"), str(dshroot_dir() / "node_modules" / ".bin")]
    env = dict(os.environ)
    env["PATH"] = ":".join(prefix + [env.get("PATH", "")])
    return env


def root_env() -> dict:
    """Environment for launching the root router in the TEST stand."""
    env = vendor_env()
    env["DSH_HOME"] = str(root_home())
    # FreeHand: no sandbox, no approval prompts for the root and its pilot.
    env["DSH_PERMISSION_MODE"] = "danger-full-access"
    env["FREEHAND_DSH_SOCK"] = str(sock_path())
    return env

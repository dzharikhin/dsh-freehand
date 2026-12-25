"""Path and URL resolution for freehand-dsh.

Every location is derived here, environment override first. Tests point the
whole toolkit at a scratch stand by setting ``FREEHAND_DSH_STATE`` and
``FREEHAND_DSH_HOME_CONFIG``.
"""

import os
from pathlib import Path

TOOLKIT_NAME = "freehand-dsh"


def repo_root() -> Path:
    """Directory of the toolkit installation (presets/, plugins/)."""
    env = os.environ.get("FREEHAND_DSH_REPO")
    if env:
        return Path(env).resolve()
    # src/freehand_dsh/paths.py -> repo root (editable install layout)
    return Path(__file__).resolve().parents[2]


def state_dir() -> Path:
    """Runtime state root (vendor, root home, market). Config-free, writable."""
    env = os.environ.get("FREEHAND_DSH_STATE")
    if env:
        return Path(env).resolve()
    xdg = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(xdg) / "freehand-dsh"


def home_config_path() -> Path:
    """HOME layer: the global default patch every session child receives."""
    env = os.environ.get("FREEHAND_DSH_HOME_CONFIG")
    if env:
        return Path(env).resolve()
    return Path.home() / ".dsh" / "freehand-dsh" / "patch.yml"


def root_home() -> Path:
    """DSH_HOME of the root router process (registry, pilot, root profile)."""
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


def market_index_url() -> str:
    env = os.environ.get("FREEHAND_DSH_MARKET_INDEX")
    if env:
        return env
    return f"http://127.0.0.1:{market_port()}/index.json"


def market_registry_base(port: int | None = None) -> str:
    return f"http://127.0.0.1:{port if port is not None else market_port()}/npm/"


def presets_dir() -> Path:
    return repo_root() / "presets"


def root_overlay_path() -> Path:
    return presets_dir() / "root-overlay.yml"


def root_profile_name() -> str:
    return "freehand-dsh-root"


def root_registry_path() -> Path:
    return root_home() / "sandbox-registry.json"


def sock_path() -> Path:
    """Control socket of the root router (set into its env at launch)."""
    env = os.environ.get("FREEHAND_DSH_SOCK")
    if env:
        return Path(env)
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return Path(runtime) / "freehand-dsh.sock"


def vendor_env() -> dict:
    """Environment fragment putting vendored node/dsh/pnpm on PATH."""
    prefix = [str(node_dir() / "bin"), str(dshroot_dir() / "node_modules" / ".bin")]
    env = dict(os.environ)
    env["PATH"] = ":".join(prefix + [env.get("PATH", "")])
    return env


def root_env() -> dict:
    """Full environment for launching the root router process."""
    env = vendor_env()
    env["DSH_HOME"] = str(root_home())
    env["FREEHAND_DSH_HOME_CONFIG"] = str(home_config_path())
    # FreeHand: no sandbox, no approval prompts for the root and its pilot.
    env["DSH_PERMISSION_MODE"] = "danger-full-access"
    env["FREEHAND_DSH_SOCK"] = str(sock_path())
    return env

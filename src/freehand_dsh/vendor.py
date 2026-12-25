"""Vendor install: node, dsh, pnpm — downloaded and pinned into the state dir.

The toolkit's own stand is what ``doctor`` deploys; tests reuse it through
``FREEHAND_DSH_STATE``. @deepseek-ai packages are released in lockstep, so the
pins below move together.
"""

import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

from . import paths

NODE_VERSION = "24.24.0"
DSH_VERSION = "0.3.0-rc.4"
DSH_PLUGIN_MARKET_VERSION = "0.3.0-rc.4"
DSH_LLM_PI_AI_VERSION = "0.3.0-rc.4"
PNPM_VERSION = "10.34.10"

NODE_DIST = "https://nodejs.org/dist"

_TIMEOUT = 1800


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _node_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "x64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    raise RuntimeError(f"unsupported machine for node download: {machine}")


def install_node() -> Path:
    """Download and unpack the pinned node distribution (cached)."""
    node = paths.node_bin()
    if node.exists():
        return node
    paths.vendor_dir().mkdir(parents=True, exist_ok=True)
    arch = _node_arch()
    name = f"node-v{NODE_VERSION}-linux-{arch}"
    url = f"{NODE_DIST}/v{NODE_VERSION}/{name}.tar.xz"
    tarball = paths.vendor_dir() / f"{name}.tar.xz"
    _log(f"[vendor] downloading {url}")
    urllib.request.urlretrieve(url, tarball)
    extract_to = paths.vendor_dir() / ".node-extract"
    if extract_to.exists():
        shutil.rmtree(extract_to)
    extract_to.mkdir()
    with tarfile.open(tarball, "r:xz") as tar:
        tar.extractall(extract_to, filter="data")
    target = paths.node_dir()
    if target.exists():
        shutil.rmtree(target)
    shutil.move(str(extract_to / name), str(target))
    shutil.rmtree(extract_to)
    tarball.unlink(missing_ok=True)
    _log(f"[vendor] node {NODE_VERSION} at {target}")
    return node


def _dshroot_package_json() -> dict:
    return {
        "name": "freehand-dsh-vendor",
        "private": True,
        "description": "Pinned dsh installation for freehand-dsh.",
        "dependencies": {
            "@deepseek-ai/dsh": DSH_VERSION,
            "@deepseek-ai/dsh-plugin-market": DSH_PLUGIN_MARKET_VERSION,
            "@deepseek-ai/dsh-llm-pi-ai": DSH_LLM_PI_AI_VERSION,
            "pnpm": PNPM_VERSION,
        },
    }


def install_dsh() -> Path:
    """npm-install the pinned dsh + plugin packages into vendor/dshroot."""
    dsh = paths.dsh_bin()
    if dsh.exists():
        return dsh
    root = paths.dshroot_dir()
    root.mkdir(parents=True, exist_ok=True)
    package = root / "package.json"
    package.write_text(_dshroot_json_text())
    _log(f"[vendor] npm install into {root}")
    env = paths.vendor_env()
    result = subprocess.run(
        [str(paths.npm_bin()), "install", "--no-fund", "--no-audit", "--loglevel=error"],
        cwd=str(root), env=env, capture_output=True, text=True, timeout=_TIMEOUT,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "dsh vendor install failed:\n"
            f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
        )
    if not dsh.exists():
        raise RuntimeError(f"dsh binary missing after install: {dsh}")
    _log(f"[vendor] dsh {DSH_VERSION} at {dsh}")
    return dsh


def _dshroot_json_text() -> str:
    import json

    return json.dumps(_dshroot_package_json(), indent=2) + "\n"


def ensure_root_profile() -> None:
    """Create the root router profile under the root DSH_HOME if missing."""
    profile_dir = paths.root_home() / "profiles" / paths.root_profile_name()
    if profile_dir.exists():
        return
    paths.root_home().mkdir(parents=True, exist_ok=True)
    env = paths.root_env()
    result = subprocess.run(
        [
            str(paths.dsh_bin()),
            "--profile", paths.root_profile_name(),
            "--from-default-profile", "acp",
            "--dump-config",
        ],
        env=env, capture_output=True, text=True, timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"root profile creation failed: {result.stderr[-1000:]}"
        )


def ensure_vendor() -> None:
    """Idempotent full vendor deployment (node, dsh, root profile)."""
    install_node()
    install_dsh()
    ensure_root_profile()

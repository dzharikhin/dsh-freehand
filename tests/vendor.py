"""Vendor install for the test stand: pinned node, dsh, pnpm.

Dev-branch test machinery: downloads once into ``$FH_TEST_STAND/vendor`` and
is reused across runs. @deepseek-ai packages are released in lockstep, so the
pins below move together.
"""

import json
import os
import platform
import subprocess
import tarfile
import urllib.request
from pathlib import Path

STAND = Path(os.environ.get("FH_TEST_STAND", "/tmp/opencode/fh-stand"))
VENDOR_DIR = STAND / "vendor"
NODE_DIR = VENDOR_DIR / "node"
NODE_BIN = NODE_DIR / "bin" / "node"
NPM_BIN = NODE_DIR / "bin" / "npm"
DSHROOT_DIR = VENDOR_DIR / "dshroot"
DSH_BIN = DSHROOT_DIR / "node_modules" / ".bin" / "dsh"
PNPM_BIN = DSHROOT_DIR / "node_modules" / ".bin" / "pnpm"

NODE_VERSION = "24.24.0"
DSH_VERSION = "0.3.0-rc.4"
DSH_PLUGIN_MARKET_VERSION = "0.3.0-rc.4"
PNPM_VERSION = "10.34.10"

NODE_DIST = "https://nodejs.org/dist"
_TIMEOUT = 1800


def _log(message: str) -> None:
    import sys

    print(message, file=sys.stderr, flush=True)


def _node_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "x64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    raise RuntimeError(f"unsupported machine for node download: {machine}")


def vendor_env() -> dict:
    """Environment fragment putting vendored node/dsh/pnpm on PATH."""
    env = dict(os.environ)
    prefix = [str(NODE_DIR / "bin"), str(DSHROOT_DIR / "node_modules" / ".bin")]
    env["PATH"] = ":".join(prefix + [env.get("PATH", "")])
    return env


def install_node() -> Path:
    """Download and unpack the pinned node distribution (cached)."""
    if NODE_BIN.exists():
        return NODE_BIN
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    arch = _node_arch()
    name = f"node-v{NODE_VERSION}-linux-{arch}"
    url = f"{NODE_DIST}/v{NODE_VERSION}/{name}.tar.xz"
    tarball = VENDOR_DIR / f"{name}.tar.xz"
    _log(f"[vendor] downloading {url}")
    urllib.request.urlretrieve(url, tarball)
    extract_to = VENDOR_DIR / ".node-extract"
    import shutil

    if extract_to.exists():
        shutil.rmtree(extract_to)
    extract_to.mkdir()
    with tarfile.open(tarball, "r:xz") as tar:
        tar.extractall(extract_to, filter="data")
    target = NODE_DIR
    if target.exists():
        shutil.rmtree(target)
    shutil.move(str(extract_to / name), str(target))
    shutil.rmtree(extract_to)
    tarball.unlink(missing_ok=True)
    _log(f"[vendor] node {NODE_VERSION} at {target}")
    return NODE_BIN


def install_dsh() -> Path:
    """npm-install the pinned dsh + plugin packages into vendor/dshroot."""
    if DSH_BIN.exists():
        return DSH_BIN
    root = DSHROOT_DIR
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text(json.dumps({
        "name": "dsh-freehand-vendor",
        "private": True,
        "description": "Pinned dsh installation for the dsh-freehand test stand.",
        "dependencies": {
            "@deepseek-ai/dsh": DSH_VERSION,
            "@deepseek-ai/dsh-plugin-market": DSH_PLUGIN_MARKET_VERSION,
            "pnpm": PNPM_VERSION,
        },
    }, indent=2) + "\n")
    _log(f"[vendor] npm install into {root}")
    result = subprocess.run(
        [str(NPM_BIN), "install", "--no-fund", "--no-audit", "--loglevel=error"],
        cwd=str(root), env=vendor_env(), capture_output=True, text=True, timeout=_TIMEOUT,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "dsh vendor install failed:\n"
            f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
        )
    if not DSH_BIN.exists():
        raise RuntimeError(f"dsh binary missing after install: {DSH_BIN}")
    _log(f"[vendor] dsh {DSH_VERSION} at {DSH_BIN}")
    return DSH_BIN


def ensure() -> None:
    """Idempotent vendor deployment (node, dsh) — cached across runs."""
    install_node()
    install_dsh()

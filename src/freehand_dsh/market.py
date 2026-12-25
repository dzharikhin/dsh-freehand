"""Local plugin market: a static index.json plus a minimal npm registry.

Layout under the market directory::

    index.json                      format-1 dsh plugin index
    npm/<name>/meta.json            npm registry metadata (dist-tags, versions)
    npm/<name>/-/<name>-<v>.tgz     package tarballs (``package/`` layout)

``publish`` packs a plugin directory into a tarball, writes the registry
metadata, and regenerates the index. ``serve``/``start_server_thread`` serve
the directory over HTTP so dsh's ``plugin_market``/``plugin_manager`` can
browse and install from it.
"""

import base64
import hashlib
import http.server
import json
import threading
import time
from pathlib import Path


def _sha512_integrity(payload: bytes) -> str:
    digest = hashlib.sha512(payload).digest()
    return "sha512-" + base64.b64encode(digest).decode("ascii")


def _pack_tarball(pkg_dir: Path) -> bytes:
    """Pack the plugin directory as an npm tarball (top-level package/)."""
    import io
    import tarfile

    buf = io.BytesIO()
    pkg_dir = pkg_dir.resolve()
    files = sorted(
        p for p in pkg_dir.rglob("*")
        if p.is_file() and "node_modules" not in p.parts
    )
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in files:
            arcname = "package/" + str(path.relative_to(pkg_dir))
            tar.add(str(path), arcname=arcname)
    return buf.getvalue()


def publish(pkg_dir: Path, market_dir: Path, registry_base: str) -> dict:
    """Publish one plugin package into the local market. Returns the entry.

    Versions are immutable: republishing a version with different content
    raises (npm clients cache by name@version, so mutable tarballs corrupt
    installs silently). Bump the package version instead.
    """
    pkg_dir = Path(pkg_dir).resolve()
    manifest = json.loads((pkg_dir / "package.json").read_text())
    name = manifest["name"]
    version = manifest["version"]
    registry_dir = market_dir / "npm" / name
    tar_dir = registry_dir / "-"
    meta_path = registry_dir / "meta.json"
    if meta_path.exists():
        existing = json.loads(meta_path.read_text())
        old = existing.get("versions", {}).get(version)
        if old is not None:
            tarball = _pack_tarball(pkg_dir)
            if old["dist"].get("integrity") != _sha512_integrity(tarball):
                raise ValueError(
                    f"market version conflict: {name}@{version} already published with "
                    "different content — bump the package version"
                )
            return {"name": name, "version": version, "tarball": old["dist"]["tarball"]}
    registry_dir.mkdir(parents=True, exist_ok=True)
    tar_dir.mkdir(exist_ok=True)

    tarball = _pack_tarball(pkg_dir)
    tar_path = tar_dir / f"{name}-{version}.tgz"
    tar_path.write_bytes(tarball)
    tarball_url = f"{registry_base}{name}/-/{tar_path.name}"

    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {
        "name": name,
        "dist-tags": {},
        "versions": {},
    }
    meta["dist-tags"]["latest"] = version
    meta["versions"][version] = {
        "name": name,
        "version": version,
        "description": manifest.get("description", ""),
        "main": manifest.get("main", "lib/index.js"),
        "exports": manifest.get("exports", {}),
        "dsh": manifest.get("dsh", {}),
        "engines": manifest.get("engines", {}),
        "dist": {
            "tarball": tarball_url,
            "integrity": _sha512_integrity(tarball),
        },
        "_fh_publish_ts": int(time.time()),
    }
    meta_path.write_text(json.dumps(meta, indent=1))
    regenerate_index(market_dir, registry_base)
    return {"name": name, "version": version, "tarball": tarball_url}


def regenerate_index(market_dir: Path, registry_base: str) -> None:
    """Rebuild index.json (format 1) from the npm registry metadata."""
    plugins = []
    npm_root = market_dir / "npm"
    if npm_root.is_dir():
        for meta_path in sorted(npm_root.glob("*/meta.json")):
            meta = json.loads(meta_path.read_text())
            versions = []
            for version, body in meta["versions"].items():
                versions.append({
                    "version": version,
                    "publishTimestamp": body.get("_fh_publish_ts", 0),
                    "source": {"type": "npm", "registry": registry_base},
                })
            latest = meta["dist-tags"].get("latest", "")
            latest_body = meta["versions"].get(latest, {})
            plugins.append({
                "name": meta["name"],
                "title": meta["name"],
                "description": latest_body.get("description", ""),
                "author": "freehand-dsh local market",
                "versions": versions,
            })
    index = {
        "format": 1,
        "title": {"en": "freehand-dsh local market"},
        "plugins": plugins,
    }
    (market_dir / "index.json").write_text(json.dumps(index, indent=1))


class _Handler(http.server.BaseHTTPRequestHandler):
    market_dir: Path = None  # type: ignore[assignment]

    def log_message(self, fmt: str, *args) -> None:  # silence
        pass

    def do_GET(self) -> None:
        rel = self.path.split("?", 1)[0].split("#", 1)[0]
        if rel in ("/", "/index.json"):
            self._serve_file(self.market_dir / "index.json", "application/json")
            return
        if rel.startswith("/npm/"):
            parts = [p for p in rel[len("/npm/"):].split("/") if p]
            if len(parts) == 1:
                self._serve_file(
                    self.market_dir / "npm" / parts[0] / "meta.json",
                    "application/json",
                )
                return
            if len(parts) == 3 and parts[1] == "-":
                self._serve_file(
                    self.market_dir / "npm" / parts[0] / "-" / parts[2],
                    "application/octet-stream",
                )
                return
        self.send_error(404, "not found")

    def _serve_file(self, path: Path, content_type: str) -> None:
        try:
            payload = path.read_bytes()
        except FileNotFoundError:
            self.send_error(404, "not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


def _make_server(market_dir: Path, port: int) -> http.server.ThreadingHTTPServer:
    handler = type("BoundHandler", (_Handler,), {"market_dir": market_dir.resolve()})
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)


def start_server_thread(market_dir: Path, port: int = 0) -> tuple:
    """Start the market server in a daemon thread. Returns (server, port)."""
    server = _make_server(Path(market_dir), port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def serve(market_dir: Path, port: int) -> None:
    """Serve the market in the foreground (CLI ``market serve``)."""
    server = _make_server(Path(market_dir), port)
    print(f"freehand-dsh market on http://127.0.0.1:{port}/index.json", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()

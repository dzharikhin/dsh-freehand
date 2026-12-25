"""Control-plane client: HTTP over the root router's unix socket.

The same API is curl-able for debugging::

    curl --unix-socket ~/.local/state/freehand-dsh/sock http://localhost/status
"""

import http.client
import json
import socket
from pathlib import Path

from . import paths


class UnixHTTP(http.client.HTTPConnection):
    """HTTPConnection over a unix domain socket."""

    def __init__(self, sock_path: str, timeout: float = 600):
        super().__init__("localhost", timeout=timeout)
        self._sock_path = sock_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._sock_path)


def request(method: str, path: str, body=None, timeout: float = 600, sock=None) -> dict:
    """One JSON request to the root router's control socket."""
    sock_path = str(sock or paths.sock_path())
    if not Path(sock_path).exists():
        raise ConnectionError(
            f"no root router control socket at {sock_path} — "
            "start one with: freehand-dsh root"
        )
    conn = UnixHTTP(sock_path, timeout=timeout)
    try:
        payload = json.dumps(body) if body is not None else None
        headers = {"Content-Type": "application/json"} if payload else {}
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        text = response.read().decode("utf-8")
        try:
            result = json.loads(text) if text else {}
        except json.JSONDecodeError:
            raise RuntimeError(f"non-JSON reply from root: {text[:200]}")
        if response.status >= 400:
            raise RuntimeError(result.get("error", f"HTTP {response.status}"))
        return result
    finally:
        conn.close()


def status(timeout: float = 10, sock=None) -> dict:
    return request("GET", "/status", timeout=timeout, sock=sock)


def sessions(sock=None) -> list:
    return request("GET", "/sessions", timeout=30, sock=sock).get("sessions", [])


def new_session(cwd: str, sock=None) -> str:
    return request("POST", "/sessions/new", {"cwd": cwd}, timeout=360, sock=sock)["sessionId"]


def resume_session(session_id: str, cwd: str | None = None, sock=None) -> dict:
    body = {"sessionId": session_id}
    if cwd:
        body["cwd"] = cwd
    return request("POST", "/sessions/resume", body, timeout=360, sock=sock)


def send(session_id: str, text: str, timeout: float = 900, sock=None) -> dict:
    return request("POST", "/sessions/send", {"sessionId": session_id, "text": text},
                   timeout=timeout, sock=sock)


def close_session(session_id: str, sock=None) -> dict:
    return request("POST", "/sessions/close", {"sessionId": session_id},
                   timeout=120, sock=sock)


def logs(session_id: str, tail: int = 40, sock=None) -> dict:
    return request("GET", f"/sessions/logs?sessionId={session_id}&tail={tail}",
                   timeout=30, sock=sock)

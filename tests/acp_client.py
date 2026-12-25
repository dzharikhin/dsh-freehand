"""ACP v1 client used by tests and future CLI tooling.

Speaks the same stdio JSON-RPC protocol as the experiment drivers: spawns a
command, relays ``session/update`` notifications into a JSONL run log,
auto-answers ``session/request_permission`` with allow-once, and records every
assistant/tool event for verdict parsing.
"""

import json
import subprocess
import threading
from pathlib import Path


class AcpClient:
    """One ACP connection to a spawned agent process."""

    def __init__(self, command, env, stderr_log: Path, run_log: Path, echo: bool = True, cwd=None):
        self.echo = echo
        self.run_log_path = Path(run_log)
        self.run_log_path.parent.mkdir(parents=True, exist_ok=True)
        self.run_log_path.touch()
        self.stderr_log = open(stderr_log, "ab")
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.stderr_log, env=env, text=True, bufsize=1, cwd=str(cwd) if cwd else None,
        )
        self.next_id = 1
        self.pending = {}
        self.lock = threading.Lock()
        self.toolcalls = {}
        self.permissions = []
        threading.Thread(target=self._read_loop, daemon=True).start()

    # ----- plumbing -----

    def _send(self, obj) -> None:
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def log_event(self, kind: str, data) -> None:
        import time

        with open(self.run_log_path, "a") as fh:
            fh.write(json.dumps({"time": time.time(), "kind": kind, "data": data}) + "\n")

    def _print(self, text: str) -> None:
        if self.echo:
            print(text, flush=True)

    def _read_loop(self) -> None:
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "id" in msg and ("result" in msg or "error" in msg):
                with self.lock:
                    waiter = self.pending.pop(msg["id"], None)
                if waiter:
                    waiter["result"] = msg
                    waiter["event"].set()
            elif msg.get("method") == "session/update":
                self._handle_update(msg.get("params") or {})
            elif msg.get("method") == "session/request_permission":
                self._handle_permission(msg)
            else:
                self.log_event("other", msg)

    def _handle_update(self, params) -> None:
        update = params.get("update") or {}
        kind = update.get("sessionUpdate")
        if kind == "tool_call":
            call_id = update.get("toolCallId")
            self.toolcalls[call_id] = {
                "title": update.get("title"),
                "rawInput": update.get("rawInput"),
            }
            self._print(f"  [tool_call] {update.get('title')} "
                        f"rawInput={json.dumps(update.get('rawInput'))[:200]}")
        elif kind == "tool_call_update":
            content = ""
            for block in update.get("content") or []:
                if block.get("type") == "text":
                    content += block.get("text", "")
            self._print(f"  [tool_result {update.get('status')}] {content[:300]}")
        elif kind in ("assistant_message", "agent_message_chunk"):
            if kind == "assistant_message":
                text = "".join(
                    block.get("text", "")
                    for block in update.get("content") or []
                    if block.get("type") == "text"
                )
                self._print(f"  [assistant] {text[:600]}")
        elif kind == "config_option_update":
            self._print("  [config_option_update] options refreshed")
        self.log_event("update", {"session": params.get("sessionId", "?"), "update": update})

    def _handle_permission(self, msg) -> None:
        params = msg.get("params") or {}
        call = (params.get("toolCall") or {}).get("toolCallId")
        known = self.toolcalls.get(call, {})
        self.permissions.append({"toolCallId": call, "tool": known.get("title")})
        self._print(f"  [permission] allowing: {known.get('title', '?')} (call {call})")
        self.log_event("permission", {"toolCallId": call, "tool": known.get("title")})
        self._send({
            "jsonrpc": "2.0", "id": msg["id"],
            "result": {"outcome": {"outcome": "selected", "optionId": "allow-once"}},
        })

    # ----- API -----

    def request(self, method: str, params=None, timeout: int = 120):
        with self.lock:
            rid = self.next_id
            self.next_id += 1
            waiter = {"event": threading.Event(), "result": None}
            self.pending[rid] = waiter
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        if not waiter["event"].wait(timeout):
            raise TimeoutError(f"{method} timed out after {timeout}s")
        msg = waiter["result"]
        if msg and "error" in msg:
            raise RuntimeError(f"{method} failed: {json.dumps(msg['error'])[:500]}")
        return (msg or {}).get("result")

    def prompt(self, session_id: str, text: str, timeout: int = 900):
        return self.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": text}],
        }, timeout=timeout)

    def updates(self) -> list:
        """All recorded session/update events."""
        events = []
        for line in self.run_log_path.read_text().splitlines():
            entry = json.loads(line)
            if entry.get("kind") == "update":
                events.append(entry)
        return events

    def session_texts(self, session_id: str) -> str:
        """Concatenated assistant text of one session."""
        chunks = []
        for event in self.updates():
            if event["data"].get("session") != session_id:
                continue
            update = event["data"]["update"]
            if update.get("sessionUpdate") == "assistant_message":
                chunks.append("".join(
                    block.get("text", "")
                    for block in update.get("content") or []
                    if block.get("type") == "text"
                ))
            elif update.get("sessionUpdate") == "agent_message_chunk":
                content = update.get("content")
                if isinstance(content, dict) and content.get("type") == "text":
                    chunks.append(content.get("text", ""))
        return "\n".join(chunks)

    def tool_called(self, session_id: str, title: str) -> bool:
        for event in self.updates():
            if event["data"].get("session") != session_id:
                continue
            update = event["data"]["update"]
            if (update.get("sessionUpdate") == "tool_call"
                    and update.get("title") == title):
                return True
        return False

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        self.stderr_log.close()


def read_env_file(path: Path) -> dict:
    """Parse a KEY=VALUE .env file (no interpolation)."""
    values = {}
    try:
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return values

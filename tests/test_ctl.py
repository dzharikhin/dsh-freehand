"""The CLI path: the control socket drives the same root router as ACP.

Both front-ends operate one router: a session created through the socket
appears in the ACP listing, and a prompt sent from the CLI produces a real
model turn with tool activity.
"""

import ctl_client as ctl

from conftest import new_session


def test_status_reports_the_running_root(root_client, workspace, sock):
    info = ctl.status(sock=sock)
    assert info["liveSessions"] >= 0
    assert info["knownSessions"] >= 0
    assert info["repoRoot"] == str(workspace / ".dsh")
    assert info["projectRoot"] == str(workspace)
    assert info["sock"] == sock


def test_ctl_session_is_visible_to_acp(root_client, workspace, sock):
    session_id = ctl.new_session(sock=sock)
    listing = root_client.request("session/list", {}, timeout=60)
    listed = {s["sessionId"] for s in listing.get("sessions", [])}
    assert session_id in listed, "socket-created session missing from ACP listing"

    result = ctl.send(session_id, "Reply with exactly: CTL-OK", sock=sock)
    assert "CTL-OK" in result["reply"], f"reply: {result['reply'][-300:]}"
    assert result["toolCalls"] == [] or all(
        "bash" in (c.get("title") or "") for c in result["toolCalls"]
    )

    ctl.close_session(session_id, sock=sock)
    sessions = {s["sessionId"]: s for s in ctl.sessions(sock=sock)}
    assert sessions[session_id]["state"] == "closed"


def test_ctl_send_reports_tool_activity(root_client, workspace, sock):
    session_id = ctl.new_session(sock=sock)
    result = ctl.send(
        session_id,
        "Run `echo ctl-probe-$((6*7))` with bash and report its exact output.",
        sock=sock,
    )
    assert any("bash" in (c.get("title") or "") for c in result["toolCalls"]), (
        f"no bash call recorded: {result}"
    )
    assert "ctl-probe-42" in result["reply"], f"reply: {result['reply'][-300:]}"
    ctl.close_session(session_id, sock=sock)


def test_ctl_logs_tail(root_client, workspace, sock):
    session_id = new_session(root_client, workspace)
    root_client.prompt(session_id, "Reply with exactly: LOGS-OK", timeout=600)
    result = ctl.logs(session_id, tail=5, sock=sock)
    assert result["sessionId"] == session_id
    assert isinstance(result["lines"], list)
    root_client.request("session/close", {"sessionId": session_id}, timeout=180)

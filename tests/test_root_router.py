"""Root router behavior: relayed initialize, session lifecycle, persistence.

The root is spawned with the bare documented command (see conftest); the ACP
path is the editor path.
"""


def test_initialize_is_relayed_from_real_dsh(root_client):
    result = root_client.initialize_result
    assert result, "initialize was not issued during root_client startup"
    agent_info = result.get("agentInfo") or {}
    assert agent_info.get("name") == "deepseek-harness-acp"
    assert (result.get("agentCapabilities") or {}).get("sessionCapabilities")


def test_session_new_returns_config_options(root_client, workspace):
    result = root_client.request(
        "session/new", {"cwd": str(workspace), "mcpServers": []}, timeout=360
    )
    session_id = result["sessionId"]
    options = {o.get("id"): o for o in result.get("configOptions") or []}
    assert "model" in options, f"no model config option: {list(options)}"
    root_client.request("session/close", {"sessionId": session_id}, timeout=180)


def test_registry_persisted_on_disk(root_client, workspace):
    from conftest import new_session as _new

    session = _new(root_client, workspace)
    root_client.request("session/close", {"sessionId": session}, timeout=180)

    import json

    registry_path = workspace / ".dsh" / "state" / "sandbox-registry.json"
    registry = json.loads(registry_path.read_text())
    assert session in registry
    entry = registry[session]
    assert entry["cwd"] == str(workspace)
    assert entry["dshHome"] == str(workspace / ".dsh" / "state")


def test_resume_continues_the_session(root_client, workspace):
    from conftest import new_session as _new

    session = _new(root_client, workspace)
    root_client.prompt(session, "Reply with exactly: PINGED", timeout=600)
    assert "PINGED" in root_client.session_texts(session)

    root_client.request("session/close", {"sessionId": session}, timeout=180)
    root_client.request(
        "session/resume",
        {"sessionId": session, "cwd": str(workspace), "mcpServers": []},
        timeout=360,
    )
    root_client.prompt(session, "Reply with exactly: RESUMED", timeout=600)
    assert "RESUMED" in root_client.session_texts(session)

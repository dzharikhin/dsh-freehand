"""Isolation: a plugin installed in one session is invisible to others.

Scenario (the transferred prototype's verdict, on the clone-is-the-config
architecture):
  A installs dsh-proto-dice from the market and uses it  -> works
  B (created BEFORE the install) checks availability     -> NO_DICE
  C (created AFTER the install) checks availability      -> NO_DICE
  A closed -> still listed in the router registry.

Children run with DSH_HOME = <clone>/state: one session's plugin_manager
install lands in that session's own profile under state/profiles/sess-* and
cannot reach any other session.
"""

from conftest import PROMPT_CHECK, PROMPT_INSTALL, new_session


def test_session_isolation(root_client, workspace):
    session_a = new_session(root_client, workspace)
    session_b = new_session(root_client, workspace)
    assert session_a != session_b

    root_client.prompt(session_a, PROMPT_INSTALL, timeout=900)
    root_client.prompt(session_b, PROMPT_CHECK, timeout=600)

    session_c = new_session(root_client, workspace)
    root_client.prompt(session_c, PROMPT_CHECK, timeout=600)

    assert root_client.tool_called(session_a, "dice_roll"), (
        "A did not install/call dice_roll; answer: "
        + root_client.session_texts(session_a)[-800:]
    )
    for sid, name in ((session_b, "B"), (session_c, "C")):
        called = root_client.tool_called(sid, "dice_roll")
        text = root_client.session_texts(sid)
        assert not called, f"{name} (other session) called dice_roll — NOT isolated"
        assert "NO_DICE" in text, f"{name} did not answer NO_DICE: {text[-500:]}"


def test_closed_session_still_listed(root_client, workspace):
    session = new_session(root_client, workspace)
    root_client.request("session/close", {"sessionId": session}, timeout=180)
    listing = root_client.request("session/list", {}, timeout=60)
    listed = {s["sessionId"]: s for s in listing.get("sessions", [])}
    assert session in listed
    assert listed[session]["state"] == "closed"

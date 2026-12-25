"""The FreeHand micro-plugins — the meter line and the compact tool.

- The meter line reaches the model's context before each step (the model can
  quote it verbatim); the plugin logs every injected line to the child's
  stderr, observable through the control socket (the CLI path).
- The compact tool is on the session's tool surface and callable; with
  compaction auto:false nothing compacts until the model calls it.
"""

import re
import time

import ctl_client as ctl

from conftest import new_session

PROMPT_METER = (
    "A [meter] line is injected into your context before each model step. "
    "Quote your LATEST [meter] line verbatim, and nothing else. "
    "If you see no [meter] line, reply with exactly: NO_METER"
)

PROMPT_COMPACT = (
    "Call the compact tool now (it takes no arguments), then report its exact "
    "output. If the tool is not available to you, reply with exactly: NO_COMPACT"
)

METER_LINE = re.compile(
    r"\[meter\] turn (\d+) step (\d+)(?: · context \S+ tok)?"
    r"(?: · session in \S+ out \S+)? · elapsed \S+"
)


def test_meter_line_reaches_the_model(root_client, workspace, sock):
    session = new_session(root_client, workspace)
    root_client.prompt(session, PROMPT_METER, timeout=600)
    text = root_client.session_texts(session)
    assert "NO_METER" not in text
    assert METER_LINE.search(text), f"model quoted no well-formed meter line: {text[-400:]}"

    # Ground truth: the plugin logs every injected line to the child's
    # stderr (observable through the control socket / logs endpoint).
    lines = "\n".join(ctl.logs(session, tail=50, sock=sock).get("lines", []))
    injected = METER_LINE.findall(lines)
    assert injected, "no [meter] lines in the child log"
    turn1 = int(injected[-1][0])

    # The second turn's meter line must advance (turn counter).
    root_client.prompt(session, PROMPT_METER, timeout=600)
    text2 = root_client.session_texts(session)
    assert "NO_METER" not in text2 and METER_LINE.search(text2)
    lines2 = "\n".join(ctl.logs(session, tail=50, sock=sock).get("lines", []))
    injected2 = METER_LINE.findall(lines2)
    assert injected2 and int(injected2[-1][0]) > turn1, "meter turn did not advance"
    root_client.request("session/close", {"sessionId": session}, timeout=180)


def test_compact_tool_is_callable(root_client, workspace, sock):
    session = new_session(root_client, workspace)
    root_client.prompt(session, PROMPT_COMPACT, timeout=900)
    assert root_client.tool_called(session, "compact"), (
        "compact not called: " + root_client.session_texts(session)[-500:]
    )
    text = root_client.session_texts(session)
    assert "NO_COMPACT" not in text
    assert "cheduled" in text, f"reply does not mention scheduling: {text[-400:]}"

    # The compaction runs on the agent's transition to idle and reports to
    # the child's stderr. Give the summarization model call some time. The
    # OUTCOME is dsh's summarizer verdict — on a tiny session it can refuse
    # with "could not produce a smaller summary"; what the freehand compact
    # tool owns is the scheduling and the execution, not the verdict.
    outcome = ""
    for _ in range(30):
        time.sleep(2)
        outcome = "\n".join(ctl.logs(session, tail=30, sock=sock).get("lines", []))
        if "running compaction on idle agent" in outcome:
            break
    assert "running compaction on idle agent" in outcome, f"never scheduled: {outcome[-400:]}"
    for _ in range(30):
        time.sleep(2)
        outcome = "\n".join(ctl.logs(session, tail=30, sock=sock).get("lines", []))
        if "Compacted" in outcome or "compaction failed" in outcome:
            break
    assert "Compacted" in outcome or "compaction failed" in outcome, \
        f"compaction never reported an outcome: {outcome[-400:]}"
    root_client.request("session/close", {"sessionId": session}, timeout=180)

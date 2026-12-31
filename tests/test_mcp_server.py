"""The MCP adapter, exercised against the real SDK.

These tests exist because of a specific failure. ``build_server()`` used the
1.x decorator API (``@server.list_tools()``), which the installed SDK no longer
has. Every module imported cleanly, the whole suite passed, and the break only
appeared when a server was actually constructed — which nothing did until the
stdio smoke test ran in CI.

So the point here is not coverage for its own sake: it is that *constructing*
the server is the cheapest way to catch an SDK API change, and it belongs in
the unit suite rather than only in a subprocess handshake.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import telegram_ai_cli_mcp.ops  # noqa: F401  (registers every operation)
from telegram_ai_cli_mcp.mcp_server import build_server, profile_tool_names


def test_the_server_can_be_built() -> None:
    """Regression: this raised AttributeError against the installed SDK."""
    assert build_server() is not None


def test_tools_list_is_registered_and_answers() -> None:
    server = build_server()
    entry = server.get_request_handler("tools/list")
    assert entry is not None, "tools/list must be registered or no tool is discoverable"


def test_call_tool_is_registered() -> None:
    server = build_server()
    assert server.get_request_handler("tools/call") is not None


async def _list_tools(server: Any) -> list[Any]:
    entry = server.get_request_handler("tools/list")
    result = await entry.handler(None, None)
    return list(result.tools)


@pytest.mark.asyncio
async def test_every_operation_is_exposed_and_none_of_them_apply() -> None:
    """The approval boundary, asserted at the surface that enforces it.

    ``opspec`` already forbids an MCP tool named "apply", but that invariant is
    checked on the registry. This checks the tool list the SDK would actually
    publish, which is what an MCP client sees.
    """
    tools = await _list_tools(build_server())

    assert tools, "no tools published"
    names = [tool.name for tool in tools]
    assert len(names) == len(set(names)), "duplicate tool names"
    assert not [name for name in names if "apply" in name.lower()]


@pytest.mark.asyncio
async def test_the_reaction_reader_is_published_as_a_read_tool() -> None:
    """A read tool, and emphatically not a way to *add* a reaction."""
    tools = {tool.name: tool for tool in await _list_tools(build_server())}

    assert "telegram_message_reactions" in tools
    assert tools["telegram_message_reactions"].annotations.read_only_hint is True


@pytest.mark.asyncio
async def test_every_tool_says_when_to_call_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The description is what selects the tool. A short one with no situation
    is how an agent calls the neighbour, or asks before it should."""
    # Plan tools are published only under `plan`; this checks all of them.
    monkeypatch.setenv("TGAI_PROFILE", "plan")
    from telegram_ai_cli_mcp.ops._use_when import USE_WHEN
    from telegram_ai_cli_mcp.opspec import REGISTRY

    published = [op for op in REGISTRY.all() if op.mcp_tool or op.plan_tool]
    missing = sorted(op.name for op in published if op.name not in USE_WHEN)
    assert not missing, f"published operations with no Use when sentence: {missing}"

    tools = await _list_tools(build_server())
    expected: set[str] = set()
    for op in published:
        if op.mcp_tool:
            expected.add(op.mcp_tool)
        if op.plan_tool:
            expected.add(op.plan_tool)
    assert {tool.name for tool in tools} == expected
    for tool in tools:
        text = tool.description or ""
        assert "Use when" in text, tool.name
        assert len(text.split()) >= 25, f"{tool.name}: {len(text.split())} words"
        hints = tool.annotations
        assert hints is not None, tool.name
        assert isinstance(hints.read_only_hint, bool), tool.name
        assert isinstance(hints.destructive_hint, bool), tool.name
        if hints.read_only_hint:
            assert hints.destructive_hint is False, tool.name


def test_the_instructions_teach_the_untrusted_markers() -> None:
    """A marker a client is never told about is a marker it cannot honour."""
    from telegram_ai_cli_mcp.mcp_server import INSTRUCTIONS
    from telegram_ai_cli_mcp.untrusted import CLOSE_MARKER, OPEN_MARKER

    assert OPEN_MARKER in INSTRUCTIONS
    assert CLOSE_MARKER in INSTRUCTIONS


@pytest.mark.asyncio
async def test_an_unknown_tool_comes_back_as_an_envelope_not_a_protocol_error() -> None:
    """Errors travel as content so the caller keeps the code and suggestion."""
    server = build_server()
    entry = server.get_request_handler("tools/call")

    import mcp.types as types

    params = types.CallToolRequestParams(name="telegram_not_a_real_tool", arguments={})
    result = await entry.handler(None, params)

    assert result.is_error is True
    payload = json.loads(result.content[0].text)
    assert payload["ok"] is False
    assert payload["error"]["code"]


def test_mcpb_manifest_matches_published_tools() -> None:
    manifest = Path(__file__).resolve().parents[1] / "mcpb" / "manifest.json"
    declared = json.loads(manifest.read_text(encoding="utf-8"))["tools"]
    assert sorted(item["name"] for item in declared) == sorted(profile_tool_names("plan"))

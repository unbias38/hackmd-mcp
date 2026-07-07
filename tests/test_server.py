"""Unit tests for hackmd_mcp.server — all HTTP mocked with respx, no real API calls."""

import json

import httpx
import pytest
import respx

from hackmd_mcp import server
from hackmd_mcp.server import (
    _note_payload,
    _paginate_notes,
    _request,
    create_note,
    list_notes,
    update_note,
)

BASE = server.BASE_URL


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv("HACKMD_TOKEN", "test-token")


# ---------- _request error branches ----------


@respx.mock
async def test_request_401_actionable_hint():
    respx.get(f"{BASE}/me").mock(return_value=httpx.Response(401, text="unauthorized"))
    out = await _request("GET", "/me")
    assert out.startswith("Error 401")
    assert "HACKMD_TOKEN" in out  # actionable, not the raw body


@respx.mock
async def test_request_429_rate_limit_hint():
    respx.get(f"{BASE}/notes").mock(return_value=httpx.Response(429, text="slow down"))
    out = await _request("GET", "/notes")
    assert "rate limit" in out.lower()
    assert "5 minutes" in out


@respx.mock
async def test_request_unknown_4xx_truncates_body():
    respx.get(f"{BASE}/notes").mock(return_value=httpx.Response(418, text="x" * 1000))
    out = await _request("GET", "/notes")
    assert len(out) < 400  # body truncated to 300 chars + prefix


@respx.mock
async def test_request_204_success():
    respx.delete(f"{BASE}/notes/abc").mock(return_value=httpx.Response(204))
    assert await _request("DELETE", "/notes/abc") == "Success (no content)"


@respx.mock
async def test_request_timeout_is_actionable():
    respx.get(f"{BASE}/me").mock(side_effect=httpx.ReadTimeout("boom"))
    out = await _request("GET", "/me")
    assert out.startswith("Error:")
    assert "timed out" in out


@respx.mock
async def test_request_connect_error_is_actionable():
    respx.get(f"{BASE}/me").mock(side_effect=httpx.ConnectError("no route"))
    out = await _request("GET", "/me")
    assert out.startswith("Error:")
    assert "ConnectError" in out


async def test_missing_token_raises(monkeypatch):
    monkeypatch.delenv("HACKMD_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="HACKMD_TOKEN"):
        server._headers()


# ---------- pagination / slimming ----------


def _fake_notes(n):
    return [
        {
            "id": f"id{i}",
            "title": f"note {i}",
            "tags": [],
            "createdAt": i,
            "lastChangedAt": i,
            "publishLink": f"https://hackmd.io/x{i}",
            "readPermission": "owner",
            "writePermission": "owner",
            "lastChangeUser": {"name": "someone", "photo": "big-url", "biography": "..."},
            "content": "SHOULD NOT LEAK INTO LIST",
        }
        for i in range(n)
    ]


def test_paginate_slices_and_slims():
    out = json.loads(_paginate_notes(json.dumps(_fake_notes(50)), limit=20, offset=0))
    assert out["total"] == 50
    assert out["count"] == 20
    assert out["has_more"] is True
    assert out["next_offset"] == 20
    note = out["notes"][0]
    assert "lastChangeUser" not in note and "content" not in note
    assert note["id"] == "id0"


def test_paginate_last_page():
    out = json.loads(_paginate_notes(json.dumps(_fake_notes(25)), limit=20, offset=20))
    assert out["count"] == 5
    assert out["has_more"] is False
    assert out["next_offset"] is None


def test_paginate_passes_through_error_text():
    msg = "Error 401: bad token"
    assert _paginate_notes(msg, 20, 0) == msg


def test_paginate_tolerates_dict_wrapper():
    raw = json.dumps({"history": _fake_notes(3)})
    out = json.loads(_paginate_notes(raw, 20, 0))
    assert out["total"] == 3


# ---------- payload building ----------


def test_note_payload_omits_none():
    payload = _note_payload(title="t", content=None, tags=["a"])
    assert payload == {"title": "t", "tags": ["a"]}


@respx.mock
async def test_update_note_rejects_empty_payload():
    out = await update_note("abc")
    assert out.startswith("Error: no fields to update")


@respx.mock
async def test_update_note_sends_only_given_fields():
    route = respx.patch(f"{BASE}/notes/abc").mock(
        return_value=httpx.Response(202, text="Accepted")
    )
    out = await update_note("abc", title="new title", tags=["x", "y"])
    assert out == "Accepted"
    sent = json.loads(route.calls[0].request.content)
    assert sent == {"title": "new title", "tags": ["x", "y"]}


@respx.mock
async def test_create_note_defaults_private_and_omits_unset():
    route = respx.post(f"{BASE}/notes").mock(
        return_value=httpx.Response(201, json={"id": "new"})
    )
    await create_note(content="# hi")
    sent = json.loads(route.calls[0].request.content)
    assert sent["readPermission"] == "owner"
    assert sent["writePermission"] == "owner"
    assert "commentPermission" not in sent  # account default, not forced
    assert "title" not in sent


@respx.mock
async def test_list_notes_paginates():
    respx.get(f"{BASE}/notes").mock(
        return_value=httpx.Response(200, json=_fake_notes(30))
    )
    out = json.loads(await list_notes(limit=10, offset=10))
    assert out["count"] == 10
    assert out["offset"] == 10
    assert out["has_more"] is True


# ---------- tool registration ----------


async def test_all_tools_prefixed_and_annotated():
    tools = await server.mcp.list_tools()
    assert len(tools) == 15
    for t in tools:
        assert t.name.startswith("hackmd_"), t.name
        assert t.annotations is not None, t.name
    destructive = {t.name for t in tools if t.annotations.destructiveHint}
    assert destructive == {
        "hackmd_update_note",
        "hackmd_delete_note",
        "hackmd_update_team_note",
        "hackmd_delete_team_note",
    }

"""HackMD MCP Server — 讓 Claude 可以操作 HackMD 筆記。"""

import os
import json
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("hackmd")

BASE_URL = "https://api.hackmd.io/v1"


def _headers() -> dict:
    token = os.environ.get("HACKMD_TOKEN")
    if not token:
        raise RuntimeError(
            "HACKMD_TOKEN environment variable not set. "
            "Set it in your Claude Code MCP config."
        )
    return {"Authorization": f"Bearer {token}"}


async def _request(method: str, path: str, **kwargs) -> str:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.request(
            method, f"{BASE_URL}{path}", headers=_headers(), **kwargs
        )
        if r.status_code >= 400:
            return f"Error {r.status_code}: {r.text}"
        if r.status_code == 204 or not r.text:
            return "Success (no content)"
        return r.text


# ========== User / Profile ==========

@mcp.tool()
async def get_me() -> str:
    """Get the current user's HackMD profile (name, email, userPath, teams, etc.)."""
    return await _request("GET", "/me")


@mcp.tool()
async def get_history() -> str:
    """Get the current user's recently viewed notes history."""
    return await _request("GET", "/history")


# ========== Personal Notes ==========

@mcp.tool()
async def list_notes() -> str:
    """List all notes owned by the current user."""
    return await _request("GET", "/notes")


@mcp.tool()
async def get_note(note_id: str) -> str:
    """Get a single note by ID (returns full content).

    Args:
        note_id: The note's ID (e.g. 'r1ANCbajbg' or the full UUID form).
    """
    return await _request("GET", f"/notes/{note_id}")


@mcp.tool()
async def create_note(
    title: str = "",
    content: str = "",
    read_permission: str = "owner",
    write_permission: str = "owner",
    comment_permission: str = "signed_in_users",
) -> str:
    """Create a new note for the current user.

    Args:
        title: Note title.
        content: Markdown content.
        read_permission: 'owner' | 'signed_in' | 'guest'
        write_permission: 'owner' | 'signed_in' | 'guest'
        comment_permission: 'disabled' | 'forbidden' | 'owners' | 'signed_in_users' | 'everyone'
    """
    payload = {
        "title": title,
        "content": content,
        "readPermission": read_permission,
        "writePermission": write_permission,
        "commentPermission": comment_permission,
    }
    return await _request("POST", "/notes", json=payload)


@mcp.tool()
async def update_note(
    note_id: str,
    content: str | None = None,
    read_permission: str | None = None,
    write_permission: str | None = None,
    permalink: str | None = None,
) -> str:
    """Update a note's content or permissions. Only provide fields you want to change.

    Args:
        note_id: The note's ID.
        content: New markdown content (optional).
        read_permission: 'owner' | 'signed_in' | 'guest' (optional).
        write_permission: 'owner' | 'signed_in' | 'guest' (optional).
        permalink: Custom permalink slug (optional).
    """
    payload = {}
    if content is not None:
        payload["content"] = content
    if read_permission is not None:
        payload["readPermission"] = read_permission
    if write_permission is not None:
        payload["writePermission"] = write_permission
    if permalink is not None:
        payload["permalink"] = permalink
    return await _request("PATCH", f"/notes/{note_id}", json=payload)


@mcp.tool()
async def delete_note(note_id: str) -> str:
    """Delete a note permanently.

    Args:
        note_id: The note's ID.
    """
    return await _request("DELETE", f"/notes/{note_id}")


# ========== Teams ==========

@mcp.tool()
async def list_teams() -> str:
    """List all teams the current user belongs to."""
    return await _request("GET", "/teams")


@mcp.tool()
async def list_team_notes(team_path: str) -> str:
    """List all notes in a team.

    Args:
        team_path: The team's path (e.g. 'my-team').
    """
    return await _request("GET", f"/teams/{team_path}/notes")


@mcp.tool()
async def get_team_note(team_path: str, note_id: str) -> str:
    """Get a single team note by ID.

    Args:
        team_path: The team's path.
        note_id: The note's ID.
    """
    return await _request("GET", f"/teams/{team_path}/notes/{note_id}")


@mcp.tool()
async def create_team_note(
    team_path: str,
    title: str = "",
    content: str = "",
    read_permission: str = "owner",
    write_permission: str = "owner",
    comment_permission: str = "signed_in_users",
) -> str:
    """Create a new note in a team.

    Args:
        team_path: The team's path.
        title: Note title.
        content: Markdown content.
        read_permission: 'owner' | 'signed_in' | 'guest'
        write_permission: 'owner' | 'signed_in' | 'guest'
        comment_permission: 'disabled' | 'forbidden' | 'owners' | 'signed_in_users' | 'everyone'
    """
    payload = {
        "title": title,
        "content": content,
        "readPermission": read_permission,
        "writePermission": write_permission,
        "commentPermission": comment_permission,
    }
    return await _request("POST", f"/teams/{team_path}/notes", json=payload)


@mcp.tool()
async def update_team_note(
    team_path: str,
    note_id: str,
    content: str | None = None,
    read_permission: str | None = None,
    write_permission: str | None = None,
    permalink: str | None = None,
) -> str:
    """Update a team note. Only provide fields you want to change.

    Args:
        team_path: The team's path.
        note_id: The note's ID.
        content: New markdown content (optional).
        read_permission: 'owner' | 'signed_in' | 'guest' (optional).
        write_permission: 'owner' | 'signed_in' | 'guest' (optional).
        permalink: Custom permalink slug (optional).
    """
    payload = {}
    if content is not None:
        payload["content"] = content
    if read_permission is not None:
        payload["readPermission"] = read_permission
    if write_permission is not None:
        payload["writePermission"] = write_permission
    if permalink is not None:
        payload["permalink"] = permalink
    return await _request("PATCH", f"/teams/{team_path}/notes/{note_id}", json=payload)


@mcp.tool()
async def delete_team_note(team_path: str, note_id: str) -> str:
    """Delete a team note permanently.

    Args:
        team_path: The team's path.
        note_id: The note's ID.
    """
    return await _request("DELETE", f"/teams/{team_path}/notes/{note_id}")


def main():
    """Entry point for the MCP server."""
    mcp.run()


if __name__ == "__main__":
    main()

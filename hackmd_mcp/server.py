"""HackMD MCP Server — 讓 Claude 可以操作 HackMD 筆記。"""

import json
import os
import sys
from typing import Annotated, Literal

import httpx
from pydantic import Field
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("hackmd_mcp")

BASE_URL = "https://api.hackmd.io/v1"

ReadWritePerm = Literal["owner", "signed_in", "guest"]
CommentPerm = Literal["disabled", "forbidden", "owners", "signed_in_users", "everyone"]

# Fields kept when listing notes — the raw API objects carry 15+ fields per
# note (including the last editor's photo/biography), which floods the LLM
# context for zero value. Full objects are still available via get_note.
NOTE_LIST_FIELDS = (
    "id",
    "title",
    "tags",
    "createdAt",
    "lastChangedAt",
    "publishLink",
    "readPermission",
    "writePermission",
    "teamPath",
)

_ERROR_HINTS = {
    401: (
        "Invalid or missing HACKMD_TOKEN. Verify the token in your MCP config "
        "(hackmd.io -> Settings -> API), then restart your MCP client."
    ),
    403: (
        "Permission denied: this token's account cannot access this note or team. "
        "Check team_path with hackmd_list_teams, or note ownership."
    ),
    404: (
        "Not found: check note_id / team_path. Use hackmd_list_notes or "
        "hackmd_list_team_notes to find valid IDs."
    ),
    429: (
        "HackMD rate limit exceeded (100 requests per 5 minutes; monthly quota "
        "2,000 free / 20,000 Prime). Wait a few minutes and retry."
    ),
}

READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}
CREATE = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,  # calling twice creates two notes
    "openWorldHint": True,
}
OVERWRITE = {
    "readOnlyHint": False,
    "destructiveHint": True,  # content replaces the whole note, unversioned
    "idempotentHint": True,
    "openWorldHint": True,
}
RESTORE = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}


def _headers() -> dict:
    token = os.environ.get("HACKMD_TOKEN")
    if not token:
        raise RuntimeError(
            "HACKMD_TOKEN environment variable not set. "
            "Set it in your MCP config and restart the client."
        )
    return {"Authorization": f"Bearer {token}"}


async def _request(method: str, path: str, **kwargs) -> str:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.request(
                method, f"{BASE_URL}{path}", headers=_headers(), **kwargs
            )
    except httpx.TimeoutException:
        return (
            "Error: HackMD API request timed out after 30s. "
            "Retry, or check https://status.hackmd.io"
        )
    except httpx.HTTPError as e:
        return (
            f"Error: could not reach HackMD API ({type(e).__name__}). "
            "Check network connectivity."
        )
    if r.status_code >= 400:
        hint = _ERROR_HINTS.get(r.status_code)
        return f"Error {r.status_code}: {hint or r.text[:300]}"
    if r.status_code == 204 or not r.text:
        return "Success (no content)"
    return r.text


def _slim_note(note: dict) -> dict:
    return {k: note[k] for k in NOTE_LIST_FIELDS if k in note}


def _paginate_notes(raw: str, limit: int, offset: int) -> str:
    """Client-side pagination + field slimming for note-list responses.

    HackMD API v1 has no server-side pagination, so the full list is fetched
    and sliced here; only a slim projection of each note reaches the LLM.
    """
    try:
        items = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw  # upstream error message, pass through
    if isinstance(items, dict):  # tolerate {"history": [...]}-style wrappers
        for v in items.values():
            if isinstance(v, list):
                items = v
                break
        else:
            return raw
    if not isinstance(items, list):
        return raw
    page = items[offset : offset + limit]
    end = offset + len(page)
    return json.dumps(
        {
            "total": len(items),
            "count": len(page),
            "offset": offset,
            "has_more": end < len(items),
            "next_offset": end if end < len(items) else None,
            "notes": [_slim_note(n) for n in page],
        },
        ensure_ascii=False,
        indent=2,
    )


def _note_payload(
    title=None,
    content=None,
    read_permission=None,
    write_permission=None,
    comment_permission=None,
    permalink=None,
    tags=None,
    description=None,
) -> dict:
    """Build a note payload containing only the fields that were provided."""
    fields = {
        "title": title,
        "content": content,
        "readPermission": read_permission,
        "writePermission": write_permission,
        "commentPermission": comment_permission,
        "permalink": permalink,
        "tags": tags,
        "description": description,
    }
    return {k: v for k, v in fields.items() if v is not None}


# ========== User / Profile ==========


@mcp.tool(name="hackmd_get_me", annotations={"title": "Get HackMD Profile", **READ_ONLY})
async def get_me() -> str:
    """Get the current user's HackMD profile.

    Returns: JSON with id, name, email, userPath, teams, photo.
    """
    return await _request("GET", "/me")


@mcp.tool(name="hackmd_get_history", annotations={"title": "Get Browse History", **READ_ONLY})
async def get_history(
    limit: Annotated[int, Field(ge=1, le=100, description="Max history items per page")] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of items to skip")] = 0,
) -> str:
    """Get the current user's recently viewed notes, paginated.

    Returns: JSON {total, count, offset, has_more, next_offset, notes: [...]}
    with slim note objects (id, title, tags, timestamps, permissions).
    Note content is NOT included — call hackmd_get_note for the markdown.
    """
    return _paginate_notes(await _request("GET", "/history"), limit, offset)


# ========== Personal Notes ==========


@mcp.tool(name="hackmd_list_notes", annotations={"title": "List My Notes", **READ_ONLY})
async def list_notes(
    limit: Annotated[int, Field(ge=1, le=100, description="Max notes per page")] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of notes to skip")] = 0,
) -> str:
    """List notes owned by the current user, paginated.

    Returns: JSON {total, count, offset, has_more, next_offset, notes: [...]}
    with slim note objects (id, title, tags, createdAt, lastChangedAt,
    publishLink, readPermission, writePermission).
    Note content is NOT included — call hackmd_get_note for the markdown.
    """
    return _paginate_notes(await _request("GET", "/notes"), limit, offset)


@mcp.tool(name="hackmd_get_note", annotations={"title": "Read Note", **READ_ONLY})
async def get_note(note_id: str) -> str:
    """Get a single note by ID, including its full markdown content.

    Args:
        note_id: The note's ID (e.g. 'r1ANCbajbg' or the full UUID form).

    Returns: JSON of the note; 'content' holds the markdown,
    'publishLink' is the shareable URL.
    """
    return await _request("GET", f"/notes/{note_id}")


@mcp.tool(name="hackmd_create_note", annotations={"title": "Create Note", **CREATE})
async def create_note(
    title: Annotated[
        str | None,
        Field(
            description=(
                "Note title. Precedence note: a YAML 'title:' or a leading H1 "
                "inside content OVERRIDES this parameter."
            )
        ),
    ] = None,
    content: Annotated[str | None, Field(description="Full markdown body")] = None,
    read_permission: Annotated[
        ReadWritePerm | None, Field(description="Who can read the note")
    ] = "owner",
    write_permission: Annotated[
        ReadWritePerm | None, Field(description="Who can edit the note")
    ] = "owner",
    comment_permission: Annotated[
        CommentPerm | None,
        Field(description="Who can comment; omitted = account default"),
    ] = None,
    permalink: Annotated[str | None, Field(description="Custom permalink slug")] = None,
    tags: Annotated[list[str] | None, Field(description="Note tags")] = None,
    description: Annotated[str | None, Field(description="Note description")] = None,
) -> str:
    """Create a new note for the current user.

    Only the fields you provide are sent; HackMD fills in account defaults.

    Returns: JSON of the created note (201); 'id' for later calls,
    'publishLink' is the shareable URL.
    """
    payload = _note_payload(
        title, content, read_permission, write_permission,
        comment_permission, permalink, tags, description,
    )
    return await _request("POST", "/notes", json=payload)


@mcp.tool(name="hackmd_update_note", annotations={"title": "Update Note (overwrite)", **OVERWRITE})
async def update_note(
    note_id: str,
    content: Annotated[
        str | None,
        Field(
            description=(
                "New markdown content. REPLACES the entire note body; there is "
                "no version-conflict protection, so concurrent edits are lost. "
                "Read the note first if unsure."
            )
        ),
    ] = None,
    title: Annotated[str | None, Field(description="New title")] = None,
    tags: Annotated[list[str] | None, Field(description="New tag list (replaces old tags)")] = None,
    description: Annotated[str | None, Field(description="New note description")] = None,
    read_permission: Annotated[ReadWritePerm | None, Field(description="Who can read")] = None,
    write_permission: Annotated[ReadWritePerm | None, Field(description="Who can edit")] = None,
    permalink: Annotated[str | None, Field(description="Custom permalink slug")] = None,
) -> str:
    """Update a note. Only provide the fields you want to change.

    Comment permission cannot be changed via the API (create-time only).

    Returns: 'Accepted' on success (HTTP 202; the API returns no body).
    """
    payload = _note_payload(
        title, content, read_permission, write_permission,
        None, permalink, tags, description,
    )
    if not payload:
        return "Error: no fields to update — provide at least one of content/title/tags/description/permissions/permalink."
    return await _request("PATCH", f"/notes/{note_id}", json=payload)


@mcp.tool(name="hackmd_delete_note", annotations={"title": "Delete Note", **OVERWRITE})
async def delete_note(note_id: str) -> str:
    """Delete a note. It moves to the trash and can be recovered with
    hackmd_restore_note.

    Returns: 'Success (no content)' on success (HTTP 204).
    """
    return await _request("DELETE", f"/notes/{note_id}")


# ========== Trash ==========


@mcp.tool(name="hackmd_list_trash", annotations={"title": "List Trashed Notes", **READ_ONLY})
async def list_trash(
    limit: Annotated[int, Field(ge=1, le=100, description="Max notes per page")] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of notes to skip")] = 0,
) -> str:
    """List the current user's trashed (deleted) notes, paginated.

    Returns: JSON {total, count, offset, has_more, next_offset, notes: [...]}
    with slim note objects.
    """
    return _paginate_notes(await _request("GET", "/trash"), limit, offset)


@mcp.tool(name="hackmd_restore_note", annotations={"title": "Restore Note from Trash", **RESTORE})
async def restore_note(note_id: str) -> str:
    """Restore a trashed note back to the user's notes.

    Args:
        note_id: ID of a note currently in the trash (see hackmd_list_trash).

    Returns: 'Accepted' or 'Success (no content)' on success.
    """
    return await _request("PUT", f"/trash/{note_id}/restore")


# ========== Teams ==========


@mcp.tool(name="hackmd_list_teams", annotations={"title": "List My Teams", **READ_ONLY})
async def list_teams() -> str:
    """List all teams the current user belongs to.

    Returns: JSON array of teams; 'path' is the team_path used by team tools.
    """
    return await _request("GET", "/teams")


@mcp.tool(name="hackmd_list_team_notes", annotations={"title": "List Team Notes", **READ_ONLY})
async def list_team_notes(
    team_path: str,
    limit: Annotated[int, Field(ge=1, le=100, description="Max notes per page")] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of notes to skip")] = 0,
) -> str:
    """List notes in a team, paginated.

    Args:
        team_path: The team's path (see hackmd_list_teams).

    Returns: JSON {total, count, offset, has_more, next_offset, notes: [...]}
    with slim note objects. Content NOT included — call hackmd_get_team_note.
    """
    return _paginate_notes(
        await _request("GET", f"/teams/{team_path}/notes"), limit, offset
    )


@mcp.tool(name="hackmd_get_team_note", annotations={"title": "Read Team Note", **READ_ONLY})
async def get_team_note(team_path: str, note_id: str) -> str:
    """Get a single team note by ID, including its full markdown content.

    Returns: JSON of the note; 'content' holds the markdown.
    """
    return await _request("GET", f"/teams/{team_path}/notes/{note_id}")


@mcp.tool(name="hackmd_create_team_note", annotations={"title": "Create Team Note", **CREATE})
async def create_team_note(
    team_path: str,
    title: Annotated[
        str | None,
        Field(
            description=(
                "Note title. A YAML 'title:' or a leading H1 inside content "
                "OVERRIDES this parameter."
            )
        ),
    ] = None,
    content: Annotated[str | None, Field(description="Full markdown body")] = None,
    read_permission: Annotated[
        ReadWritePerm | None, Field(description="Who can read the note")
    ] = "owner",
    write_permission: Annotated[
        ReadWritePerm | None, Field(description="Who can edit the note")
    ] = "owner",
    comment_permission: Annotated[
        CommentPerm | None,
        Field(description="Who can comment; omitted = team default"),
    ] = None,
    permalink: Annotated[str | None, Field(description="Custom permalink slug")] = None,
    tags: Annotated[list[str] | None, Field(description="Note tags")] = None,
    description: Annotated[str | None, Field(description="Note description")] = None,
) -> str:
    """Create a new note in a team.

    Returns: JSON of the created note (201); 'publishLink' is the URL.
    """
    payload = _note_payload(
        title, content, read_permission, write_permission,
        comment_permission, permalink, tags, description,
    )
    return await _request("POST", f"/teams/{team_path}/notes", json=payload)


@mcp.tool(
    name="hackmd_update_team_note",
    annotations={"title": "Update Team Note (overwrite)", **OVERWRITE},
)
async def update_team_note(
    team_path: str,
    note_id: str,
    content: Annotated[
        str | None,
        Field(
            description=(
                "New markdown content. REPLACES the entire note body with no "
                "version-conflict protection — concurrent edits are lost."
            )
        ),
    ] = None,
    title: Annotated[str | None, Field(description="New title")] = None,
    tags: Annotated[list[str] | None, Field(description="New tag list (replaces old tags)")] = None,
    description: Annotated[str | None, Field(description="New note description")] = None,
    read_permission: Annotated[ReadWritePerm | None, Field(description="Who can read")] = None,
    write_permission: Annotated[ReadWritePerm | None, Field(description="Who can edit")] = None,
    permalink: Annotated[str | None, Field(description="Custom permalink slug")] = None,
) -> str:
    """Update a team note. Only provide the fields you want to change.

    Returns: 'Accepted' on success (HTTP 202).
    """
    payload = _note_payload(
        title, content, read_permission, write_permission,
        None, permalink, tags, description,
    )
    if not payload:
        return "Error: no fields to update — provide at least one of content/title/tags/description/permissions/permalink."
    return await _request("PATCH", f"/teams/{team_path}/notes/{note_id}", json=payload)


@mcp.tool(name="hackmd_delete_team_note", annotations={"title": "Delete Team Note", **OVERWRITE})
async def delete_team_note(team_path: str, note_id: str) -> str:
    """Delete a team note (moves to the team trash).

    Returns: 'Success (no content)' on success (HTTP 204).
    """
    return await _request("DELETE", f"/teams/{team_path}/notes/{note_id}")


def main():
    """Entry point for the MCP server."""
    if not os.environ.get("HACKMD_TOKEN"):
        print(
            "warning: HACKMD_TOKEN is not set; all tool calls will fail. "
            "Set it in your MCP config env.",
            file=sys.stderr,
        )
    mcp.run()


if __name__ == "__main__":
    main()

"""Tools that save attachments to disk."""

from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.gmail import auth, parsing
from multi_email_mcp.shared import saving
from multi_email_mcp.shared.models import SavedAttachment
from multi_email_mcp.shared.registry import reads


@reads
def download_attachment(
    message_id: str,
    filename: str = "",
    index: Annotated[int, Field(ge=-1)] = -1,
    save_dir: str = "",
    overwrite: bool = False,
) -> SavedAttachment:
    """Save one attachment of a message to disk and return its path.

    Pick the attachment by filename or by the index get_thread listed.
    save_dir defaults to ~/.cache/multi-email-mcp/<account>/attachments and
    must be that folder or another one this server is allowed to use. An
    existing file is kept unless overwrite is true.
    """
    gmail = auth.client()
    m = auth.call(
        gmail.users().messages().get(userId="me", id=message_id, format="full")
    )
    parts = parsing.attachments(m)
    if index >= 0:
        chosen = parts[index : index + 1]
    else:
        chosen = [p for p in parts if p["filename"] == filename]
    if len(chosen) != 1:
        names = [f"{i}: {p['filename']}" for i, p in enumerate(parts)]
        raise ToolError(f"Attachment not identified. This message has: {names}")
    part = chosen[0]
    data = auth.call(
        gmail.users()
        .messages()
        .attachments()
        .get(userId="me", messageId=message_id, id=part["body"]["attachmentId"])
    )["data"]
    raw = parsing.b64(data)
    path = saving.save(part["filename"], raw, save_dir, overwrite)
    return SavedAttachment(
        path=path, size=len(raw), mime_type=part.get("mimeType", "")
    )

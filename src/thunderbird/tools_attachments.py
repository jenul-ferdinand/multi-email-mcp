"""Tools that save attachments to disk."""

import base64
from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.shared import saving
from multi_email_mcp.shared.models import SavedAttachment
from multi_email_mcp.shared.registry import reads
from multi_email_mcp.thunderbird import link


@reads
def download_attachment(
    message_id: str,
    filename: str = "",
    index: Annotated[int, Field(ge=-1)] = -1,
    save_dir: str = "",
    overwrite: bool = False,
) -> SavedAttachment:
    """Save one attachment of a message to disk and return its path.

    Pick the attachment by filename or by the index get_message listed.
    save_dir defaults to ~/.cache/multi-email-mcp/<account>/attachments and
    must be that folder or another one this server is allowed to use. An
    existing file is kept unless overwrite is true.
    """
    m = link.call("message", id=message_id, format="metadata")
    parts = m.get("attachments", [])
    if index >= 0:
        chosen = parts[index : index + 1]
    else:
        chosen = [p for p in parts if p["filename"] == filename]
    if len(chosen) != 1:
        names = [f"{i}: {p['filename']}" for i, p in enumerate(parts)]
        raise ToolError(f"Attachment not identified. This message has: {names}")
    part = chosen[0]
    data = link.call("attachment", id=message_id, part=part["part"])
    raw = base64.b64decode(data["data"])
    path = saving.save(part["filename"], raw, save_dir, overwrite)
    return SavedAttachment(
        path=path, size=len(raw), mime_type=part.get("mime_type", "")
    )

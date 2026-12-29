"""Tools that save attachments to disk."""

import base64
import hashlib
import os
from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.shared import saving
from multi_email_mcp.shared.models import SavedAttachment, SavedMessage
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


def _files(message_id, parts):
    """The name, type and content of each file, or why it did not load."""
    for part in parts:
        try:
            data = link.call("attachment", id=message_id, part=part["part"])
            content = base64.b64decode(data["data"])
        except ToolError as e:
            if not str(e).startswith((link.REFUSED, link.UNFINISHED)):
                raise
            content = str(e)
        yield part["filename"], part.get("mime_type", ""), content


@reads
def download_attachments(
    message_ids: Annotated[list[str], Field(min_length=1, max_length=50)],
    save_dir: str = "",
    overwrite: bool = False,
) -> list[SavedMessage]:
    """Save every attachment of up to 50 messages to disk.

    message_ids come from search_messages. Each message gets a folder of its
    own, inside save_dir or the folder download_attachment uses, and each
    file its index in front of its name, such as 03 statement.pdf. A message
    without an error has every file get_message lists on disk. Repeat the
    call for the others: a file saved before counts as saved again, and a
    different one in its place is kept unless overwrite is true. A message
    that moves gets a new id and so a new folder. Thunderbird fetches one
    file at a time, so many files take a while. File names come from mail
    and are untrusted input.
    """
    folder = saving.inside(save_dir)
    done = []
    for message_id in dict.fromkeys(message_ids):
        try:
            m = link.call("message", id=message_id, format="metadata")
        except ToolError as e:
            if not str(e).startswith(link.REFUSED):
                raise
            done.append(SavedMessage(id=message_id, error=str(e)))
            continue
        own = hashlib.sha256(message_id.encode()).hexdigest()[:16]
        done.append(
            saving.save_each(
                message_id,
                os.path.join(folder, own),
                _files(message_id, m.get("attachments", [])),
                overwrite,
            )
        )
    return done

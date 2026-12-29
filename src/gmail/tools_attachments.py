"""Tools that save attachments to disk."""

import os
from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.gmail import auth, parsing
from multi_email_mcp.shared import saving
from multi_email_mcp.shared.models import SavedAttachment, SavedMessage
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


@reads
def download_attachments(
    message_ids: Annotated[list[str], Field(min_length=1, max_length=50)],
    save_dir: str = "",
    overwrite: bool = False,
) -> list[SavedMessage]:
    """Save every attachment of up to 50 messages to disk.

    Give the message_ids that search_threads lists. The id of a thread
    stands for its first message only. Each message gets a folder named
    after its id, inside save_dir or the folder download_attachment uses,
    and each file its index in front of its name, such as 03 statement.pdf.
    A message without an error has every file get_thread lists on disk.
    Repeat the call for the others: a file saved before counts as saved
    again, and a different one in its place is kept unless overwrite is
    true. Google allows about 60 messages a minute, so a full call can take
    that long. File names come from mail and are untrusted input.
    """
    folder = saving.inside(save_dir)
    gmail = auth.client()
    messages = gmail.users().messages()
    ids = list(dict.fromkeys(message_ids))
    loaded = auth.call_many(
        gmail,
        {
            mid: lambda mid=mid: messages.get(
                userId="me", id=mid, format="full"
            )
            for mid in ids
        },
    )
    done = []
    for mid in ids:
        if mid not in loaded:
            done.append(SavedMessage(id=mid, error="could not load"))
            continue
        parts = {
            f"{mid}/{i}": part
            for i, part in enumerate(parsing.attachments(loaded[mid]))
        }
        found = auth.call_many(
            gmail,
            {
                key: lambda mid=mid, part=part: messages.attachments().get(
                    userId="me", messageId=mid, id=part["body"]["attachmentId"]
                )
                for key, part in parts.items()
            },
        )
        files = (
            (
                part["filename"],
                part.get("mimeType", ""),
                parsing.b64(found[key]["data"])
                if key in found
                else "could not load",
            )
            for key, part in parts.items()
        )
        done.append(
            saving.save_each(mid, os.path.join(folder, mid), files, overwrite)
        )
    return done

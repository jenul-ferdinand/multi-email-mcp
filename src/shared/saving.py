"""Write downloaded attachments to disk, inside the allowed folders only."""

import os
import re

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config
from multi_email_mcp.shared.models import SavedAttachment, SavedMessage

LONGEST = 255
TAIL = 40


def _name(filename):
    """The name to save a file under, made from the one mail gave it.

    Its folders are dropped and its control characters replaced. File
    systems take 255 bytes at most, so a longer name loses its middle and
    keeps its extension.
    """
    name = os.path.basename(filename.replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "_", name) or "attachment"
    raw = name.encode("utf-8", "replace")
    if len(raw) > LONGEST:
        raw = raw[: LONGEST - TAIL] + raw[-TAIL:]
    return raw.decode("utf-8", "ignore")


def inside(save_dir, *names):
    """Resolve a path in save_dir, which must be in an allowed folder."""
    path = config.allowed(os.path.join(save_dir or config.ATTACHMENTS, *names))
    if path is None:
        folders = ", ".join(config.ATTACH_DIRS)
        raise ToolError(
            f"{save_dir} is outside the folders this server may save to: "
            f"{folders}"
        )
    return path


def save(filename, raw, save_dir="", overwrite=False):
    """Save raw under the base name of filename and return the path.

    The name comes from mail, so the result must lie inside
    config.ATTACH_DIRS. An existing file is kept unless overwrite, and one
    that holds raw already counts as saved.
    """
    path = inside(save_dir, _name(filename))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and not overwrite:
            if os.path.getsize(path) == len(raw):
                with open(path, "rb") as f:
                    if f.read() == raw:
                        return path
            raise ToolError(
                f"{path} already exists with other content. Pass "
                "overwrite=true or another save_dir."
            )
        with open(path, "wb") as f:
            f.write(raw)
    except OSError as e:
        raise ToolError(f"Could not save {path}: {e.strerror}") from e
    return path


def save_each(message_id, folder, files, overwrite=False):
    """Save the files of one message in a folder and say which failed.

    files gives the name, type and content of each in order, with a reason
    in place of a content that did not load. That order goes in front of the
    name, so files that share a name are all kept.
    """
    saved, failed = [], []
    for i, (filename, mime_type, content) in enumerate(files):
        name = f"{i:02d} {_name(filename)}"
        try:
            if isinstance(content, str):
                raise ToolError(content)
            path = save(name, content, folder, overwrite)
        except ToolError as e:
            failed.append(f"{name}: {e}")
            continue
        saved.append(
            SavedAttachment(path=path, size=len(content), mime_type=mime_type)
        )
    return SavedMessage(
        id=message_id, files=saved, error="; ".join(failed) or None
    )

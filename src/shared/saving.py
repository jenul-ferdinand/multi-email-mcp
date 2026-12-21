"""Write a downloaded attachment to disk, inside the allowed folders only."""

import os

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config


def save(filename, raw, save_dir="", overwrite=False):
    """Save raw under the base name of filename and return the path.

    The name comes from mail, so its folders are dropped, and the result must
    lie inside config.ATTACH_DIRS. An existing file is kept unless overwrite.
    """
    name = os.path.basename(filename.replace("\\", "/")) or "attachment"
    path = config.allowed(os.path.join(save_dir or config.ATTACHMENTS, name))
    if path is None:
        folders = ", ".join(config.ATTACH_DIRS)
        raise ToolError(
            f"{save_dir} is outside the folders this server may save to: "
            f"{folders}"
        )
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path) and not overwrite:
        raise ToolError(
            f"{path} already exists. Pass overwrite=true or another save_dir."
        )
    with open(path, "wb") as f:
        f.write(raw)
    return path

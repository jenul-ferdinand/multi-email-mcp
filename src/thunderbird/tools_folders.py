"""Tools that list, create and rename folders."""

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared.registry import changes, reads
from multi_email_mcp.thunderbird import link
from multi_email_mcp.thunderbird.models import Folder


def _folder(f):
    return Folder(
        path=f["path"],
        name=f["name"],
        role=", ".join(f.get("roles", [])),
        total=f.get("total", 0),
        unread=f.get("unread", 0),
    )


def _name(name):
    """A folder name that cannot be read as a path."""
    name = name.strip()
    if not name or "/" in name:
        raise ToolError("A folder name must not be empty or contain a slash.")
    return name


@reads
def list_folders() -> list[Folder]:
    """List every folder with its path, role and message counts.

    A message lives in one folder. path is what search_messages takes.
    """
    return [_folder(f) for f in link.call("folders")]


@changes
def create_folder(name: str, parent: str = "") -> Folder:
    """Create a folder, at the top level or inside parent.

    parent is a path from list_folders. This server cannot delete a
    folder, so an unwanted one has to be removed by hand.
    """
    made = link.call("create_folder", name=_name(name), parent=parent)
    return _folder(made)


@changes
def rename_folder(folder: str, name: str) -> Folder:
    """Rename a folder, keeping its messages and its place.

    folder is a path from list_folders and name the new last part of it.
    The built-in folders, such as the inbox and Trash, keep their names.
    This takes about a minute and a half, because the mail provider needs
    that long before the folder can be used under its new name.
    """
    renamed = link.call(
        "rename_folder", wait=300, folder=folder, name=_name(name)
    )
    return _folder(renamed)

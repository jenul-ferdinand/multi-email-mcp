"""Tools that write drafts. Nothing here sends mail."""

import base64
from email.message import EmailMessage

from multi_email_mcp import auth, parsing
from multi_email_mcp.models import (
    DraftRef,
)
from multi_email_mcp.registry import tool


@tool
def create_draft(
    to: str,
    subject: str,
    body: str,
    cc: str = "",
    bcc: str = "",
    reply_to_thread_id: str = "",
) -> DraftRef:
    """Create a draft for the user to review and send from Gmail.

    This server never sends mail. Give reply_to_thread_id to draft a reply
    inside an existing thread.
    """
    gmail = auth.client()
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc
    message = {}
    if reply_to_thread_id:
        t = auth.call(
            gmail.users()
            .threads()
            .get(
                userId="me",
                id=reply_to_thread_id,
                format="metadata",
                metadataHeaders=["Message-ID", "References"],
            )
        )
        h = parsing.headers(t["messages"][-1])
        if h.get("message-id"):
            msg["In-Reply-To"] = h["message-id"]
            msg["References"] = (
                h.get("references", "") + " " + h["message-id"]
            ).strip()
        message["threadId"] = reply_to_thread_id
    msg.set_content(body)
    message["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    d = auth.call(
        gmail.users().drafts().create(userId="me", body={"message": message})
    )
    return DraftRef(
        draft_id=d["id"],
        message_id=d["message"]["id"],
        thread_id=d["message"].get("threadId", ""),
    )

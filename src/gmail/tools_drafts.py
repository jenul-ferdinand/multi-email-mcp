"""Tools that write, read, change and delete drafts."""

from typing import Annotated, Literal

from pydantic import Field

from multi_email_mcp.gmail import auth, compose, parsing
from multi_email_mcp.gmail.models import (
    Deleted,
    Draft,
    DraftList,
    DraftRef,
    DraftSummary,
)
from multi_email_mcp.shared.registry import changes, permanent, reads


def _ref(d):
    thread_id = d["message"].get("threadId", "")
    return DraftRef(
        draft_id=d["id"],
        message_id=d["message"]["id"],
        thread_id=thread_id,
        view_url=auth.view_url(thread_id),
    )


def _body(thread_id):
    return {"message": {"threadId": thread_id}} if thread_id else {}


@changes
def create_draft(
    to: str,
    subject: str,
    body: str = "",
    cc: str = "",
    bcc: str = "",
    reply_to_thread_id: str = "",
    html_body: str = "",
    attachments: list[str] | None = None,
    inline_images: list[str] | None = None,
    include_signature: bool = False,
) -> DraftRef:
    """Create a draft for the user to review.

    Nothing is sent: the user sends it from Gmail, or send_message sends it
    by draft id. Give reply_to_thread_id to draft a reply inside an existing
    thread. body is plain text; html_body is an optional rich version of it.
    attachments and inline_images are file paths inside the folders this
    server may send from, and html_body shows an inline image where it has
    an img whose src is cid:image0, cid:image1 and so on. include_signature
    adds the account's Gmail signature.
    """
    gmail = auth.client()
    msg = compose.new(
        to,
        subject,
        body,
        cc,
        bcc,
        html_body=html_body,
        attachments=attachments,
        inline_images=inline_images,
        signature=auth.signature() if include_signature else "",
    )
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
        compose.thread_under(msg, parsing.headers(t["messages"][-1]))
    d = auth.call(
        gmail.users()
        .drafts()
        .create(
            userId="me",
            body=_body(reply_to_thread_id),
            media_body=compose.upload(msg),
        )
    )
    return _ref(d)


@reads
def get_draft(
    draft_id: str,
    max_chars_per_message: Annotated[int, Field(ge=1)] = 20000,
    format: Literal["text", "html", "metadata", "raw"] = "text",
) -> Draft:
    """Read one draft: recipients, subject, body and attachment list.

    format html adds the HTML source in html_body, metadata returns headers
    with no body, and raw returns the RFC 822 source in raw. metadata and raw
    do not look for files, so attachments is null; text lists them.
    """
    gmail = auth.client()
    d = auth.call(
        gmail.users()
        .drafts()
        .get(userId="me", id=draft_id, format=parsing.FORMATS[format])
    )
    return Draft(
        draft_id=d["id"],
        message=parsing.message(
            gmail, d["message"], max_chars_per_message, format
        ),
    )


@reads
def list_drafts(
    query: str = "",
    max_results: Annotated[int, Field(ge=1, le=50)] = 20,
    page_token: str = "",
) -> DraftList:
    """List drafts, newest first, with recipients and subject for each.

    query takes Gmail search syntax, such as to:someone or subject:rates.
    """
    gmail = auth.client()
    listing = auth.call(
        gmail.users()
        .drafts()
        .list(
            userId="me",
            q=query or None,
            maxResults=max_results,
            pageToken=page_token or None,
        )
    )
    ids = [d["id"] for d in listing.get("drafts", [])]
    drafts = gmail.users().drafts()
    loaded = auth.call_many(
        gmail,
        {
            did: lambda did=did: drafts.get(
                userId="me",
                id=did,
                format="metadata",
            )
            for did in ids
        },
    )
    out = []
    for did in ids:
        d = loaded.get(did)
        if not d:
            out.append(DraftSummary(draft_id=did, error="could not load"))
            continue
        m = d["message"]
        h = parsing.headers(m)
        out.append(
            DraftSummary(
                draft_id=did,
                view_url=auth.view_url(m.get("threadId", "")),
                message_id=m["id"],
                thread_id=m.get("threadId", ""),
                to=h.get("to", ""),
                subject=h.get("subject", ""),
                date=parsing.date(m),
                snippet=m.get("snippet", ""),
            )
        )
    return DraftList(drafts=out, next_page_token=listing.get("nextPageToken"))


@changes
def update_draft(
    draft_id: str,
    to: str = "",
    subject: str = "",
    body: str = "",
    cc: str = "",
    bcc: str = "",
    html_body: str = "",
    attachments: list[str] | None = None,
    inline_images: list[str] | None = None,
) -> DraftRef:
    """Change parts of a draft.

    A recipient or subject left empty keeps what the draft has. Leave body
    and html_body both empty to keep the text; give either one and it
    replaces both. The draft stays in its thread. Files on the draft are
    dropped unless attachments and inline_images name them again.
    """
    gmail = auth.client()
    d = auth.call(
        gmail.users().drafts().get(userId="me", id=draft_id, format="full")
    )
    old = d["message"]
    h = parsing.headers(old)
    if not (body or html_body):
        body, html_body = parsing.body(gmail, old), parsing.html(gmail, old)
    msg = compose.new(
        to or h.get("to", ""),
        subject or h.get("subject", ""),
        body,
        cc or h.get("cc", ""),
        bcc or h.get("bcc", ""),
        html_body=html_body,
        attachments=attachments,
        inline_images=inline_images,
    )
    for name in ("From", "In-Reply-To", "References"):
        if h.get(name.lower()):
            msg[name] = h[name.lower()]
    changed = auth.call(
        gmail.users()
        .drafts()
        .update(
            userId="me",
            id=draft_id,
            body=_body(old.get("threadId", "")),
            media_body=compose.upload(msg),
        )
    )
    return _ref(changed)


@permanent
def delete_draft(draft_id: str) -> Deleted:
    """Delete a draft for good. It does not go to Trash."""
    auth.call(auth.client().users().drafts().delete(userId="me", id=draft_id))
    return Deleted(id=draft_id)

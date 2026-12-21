"""Build outgoing mail as RFC 822 messages for the Gmail API."""

import html
import io
import mimetypes
import os
from email.message import EmailMessage

from googleapiclient.http import MediaIoBaseUpload
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config
from multi_email_mcp.shared.text import html_to_text

LIMIT = 25 * 1024 * 1024
RESUMABLE_FROM = 5 * 1024 * 1024
CHUNK = 1024 * 1024


def load(paths):
    """Read files that are about to leave the machine.

    A path outside config.ATTACH_DIRS is refused. Returns (filename,
    maintype, subtype, bytes) for each path.
    """
    files, total = [], 0
    for path in paths or ():
        real = config.allowed(path)
        if real is None:
            folders = ", ".join(config.ATTACH_DIRS)
            raise ToolError(
                f"{path} is outside the folders this server may send files "
                f"from: {folders}"
            )
        if not os.path.isfile(real):
            raise ToolError(f"{path} is not a file")
        total += os.path.getsize(real)
        if total > LIMIT:
            raise ToolError("The files total more than 25 MB, Gmail's limit.")
        with open(real, "rb") as f:
            data = f.read()
        kind = mimetypes.guess_type(real)[0] or "application/octet-stream"
        files.append((os.path.basename(real), *kind.split("/", 1), data))
    return files


def as_html(text):
    return "<div>" + html.escape(text).replace("\n", "<br>") + "</div>"


def new(
    to,
    subject,
    body="",
    cc="",
    bcc="",
    html_body="",
    attachments=(),
    inline_images=(),
    signature="",
):
    """Build a message.

    html_body becomes the rich alternative to body. inline_images are shown
    where html_body refers to cid:image0, cid:image1 and so on. signature is
    HTML placed under the body.
    """
    if inline_images and not html_body:
        raise ToolError("inline_images need an html_body that refers to them.")
    plain = body
    if signature:
        html_body = (html_body or as_html(body)) + "<br><br>" + signature
        if plain:
            plain += "\n\n" + html_to_text(signature)
    msg = EmailMessage()
    if to:
        msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc
    msg.set_content(plain or html_to_text(html_body))
    if html_body:
        msg.add_alternative(html_body, subtype="html")
        rich = msg.get_body(preferencelist=("html",))
        assert rich is not None
        for i, (name, maintype, subtype, data) in enumerate(
            load(inline_images)
        ):
            rich.add_related(
                data,
                maintype=maintype,
                subtype=subtype,
                cid=f"<image{i}>",
                filename=name,
            )
    for name, maintype, subtype, data in load(attachments):
        msg.add_attachment(
            data, maintype=maintype, subtype=subtype, filename=name
        )
    return msg


def thread_under(msg, headers):
    """Mark msg as a reply to the message whose lowercased headers are given."""
    if headers.get("message-id"):
        msg["In-Reply-To"] = headers["message-id"]
        msg["References"] = (
            headers.get("references", "") + " " + headers["message-id"]
        ).strip()


def prefixed(subject, prefix, also=()):
    """Put prefix on a subject unless it, or one of also, is there already."""
    if subject.lower().startswith((prefix.lower(), *also)):
        return subject
    return f"{prefix} {subject}".strip()


def forward(original, to, comment="", cc="", bcc="", **options):
    """Wrap a parsed message as a forward, carrying its attachments.

    The original is quoted as plain text, so its formatting and the images
    shown inside it are not carried. options are passed to new(): html_body,
    attachments, inline_images and signature apply to the note above the
    forwarded message.
    """
    part = original.get_body(preferencelist=("plain", "html"))
    text = part.get_content() if part else ""
    if part is not None and part.get_content_type() == "text/html":
        text = html_to_text(text)
    quoted = "\n".join(
        [
            "---------- Forwarded message ---------",
            f"From: {original.get('From', '')}",
            f"Date: {original.get('Date', '')}",
            f"Subject: {original.get('Subject', '')}",
            f"To: {original.get('To', '')}",
            "",
            text,
        ]
    )
    subject = prefixed(str(original.get("Subject", "")), "Fwd:", ("fw:",))
    signed = options.pop("signature", "")
    note = options.pop("html_body", "")
    if signed and comment:
        comment += "\n\n" + html_to_text(signed)
    if note or signed:
        rich = note or as_html(comment)
        if signed and note:
            rich += "<br><br>" + signed
        options["html_body"] = rich + "<br><br>" + as_html(quoted)
    body = f"{comment}\n\n{quoted}" if comment else quoted
    msg = new(to, subject, body, cc, bcc, **options)
    thread_under(
        msg,
        {
            "message-id": str(original.get("Message-ID", "")),
            "references": str(original.get("References", "")),
        },
    )
    for attachment in original.iter_attachments():
        if attachment.get_content_type() == "message/rfc822":
            msg.add_attachment(
                attachment.get_content(),
                filename=attachment.get_filename() or "forwarded.eml",
            )
            continue
        data = attachment.get_payload(decode=True)
        if data is None:
            continue
        msg.add_attachment(
            data,
            maintype=attachment.get_content_maintype(),
            subtype=attachment.get_content_subtype(),
            filename=attachment.get_filename() or "attachment",
        )
    return msg


def upload(msg):
    """Wrap a message for Gmail's upload endpoints, which take up to 35 MB.

    A large message goes up in 1 MB pieces, so a slow connection does not
    run into the timeout of a single request.
    """
    data = msg.as_bytes()
    return MediaIoBaseUpload(
        io.BytesIO(data),
        mimetype="message/rfc822",
        chunksize=CHUNK,
        resumable=len(data) > RESUMABLE_FROM,
    )

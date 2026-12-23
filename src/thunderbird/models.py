"""Shapes of what the Thunderbird tools return."""

from pydantic import BaseModel, ConfigDict, Field

from multi_email_mcp.shared.models import Attachment


class Folder(BaseModel):
    path: str = Field(description="What search_messages takes as folder")
    name: str
    role: str = Field(
        default="", description="inbox, sent, drafts, trash, junk or archives"
    )
    total: int
    unread: int


class MailboxProfile(BaseModel):
    email_address: str
    folder_count: int


class MailSummary(BaseModel):
    id: str
    folder: str
    subject: str = ""
    sender: str = ""
    to: str = ""
    cc: str = ""
    date: str = ""
    read: bool = False
    flagged: bool = False
    size: int = 0


class MailSearch(BaseModel):
    messages: list[MailSummary]
    total: int = Field(description="How many messages matched")
    capped: bool = Field(
        default=False,
        description="True when more matched than were counted: narrow it",
    )
    next_offset: int | None = Field(
        default=None, description="Pass as offset to get the next page"
    )


class Mail(MailSummary):
    body: str = ""
    truncated: bool = Field(
        default=False,
        description="True when body was cut at max_chars_per_message",
    )
    attachments: list[Attachment] = []
    html_body: str = Field(
        default="", description="HTML source, filled when format is html"
    )
    raw: str = Field(
        default="", description="RFC 822 source, filled when format is raw"
    )
    error: str | None = Field(
        default=None, description="Set when this message could not be loaded"
    )


class Moved(BaseModel):
    folder: str = Field(description="Where the messages are now")
    ids: list[str] = Field(description="Their new ids, in the order given")
    settled: bool = Field(
        default=True,
        description="False when Thunderbird does not show them there yet",
    )


class Filter(BaseModel):
    """Which messages to act on. Every field given must match."""

    model_config = ConfigDict(extra="forbid")

    folder: str = Field(default="", description="A path from list_folders")
    sender: str = ""
    recipient: str = ""
    subject: str = ""
    body: str = Field(default="", description="Case-sensitive")
    since: str = Field(default="", description="A date such as 2026-01-31")
    before: str = Field(default="", description="A date such as 2026-01-31")
    unread: bool | None = None
    flagged: bool | None = None
    has_attachment: bool | None = None


class Changed(BaseModel):
    count: int = Field(description="How many messages were changed")
    folder: str = Field(default="", description="Where they are now, if moved")
    settled: bool = Field(
        default=True,
        description="False when Thunderbird does not show them there yet",
    )

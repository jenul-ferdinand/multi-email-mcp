"""Shapes of what the tools return.

Returning these instead of plain dicts makes the MCP library publish an output
schema per tool, and a misspelt or missing field fails here, not at the agent.
Google's own API payloads are deliberately not modelled.
"""

from pydantic import BaseModel, Field


class Profile(BaseModel):
    email_address: str
    messages_total: int
    threads_total: int


class ThreadSummary(BaseModel):
    id: str
    view_url: str = Field(default="", description="Opens it in Gmail")
    subject: str = ""
    sender: str = Field(
        default="", description="From header of the latest message"
    )
    to: str = ""
    date: str = Field(
        default="", description="Local time of the latest message"
    )
    snippet: str = ""
    message_count: int = 0
    label_ids: list[str] = []
    error: str | None = Field(
        default=None, description="Set when this thread could not be loaded"
    )


class SearchResult(BaseModel):
    threads: list[ThreadSummary]
    result_size_estimate: int
    next_page_token: str | None = Field(
        default=None, description="Pass as page_token to get the next page"
    )


class Attachment(BaseModel):
    index: int = Field(description="Position to give download_attachment")
    filename: str
    mime_type: str
    size: int


class Message(BaseModel):
    id: str
    thread_id: str = ""
    view_url: str = Field(default="", description="Opens it in Gmail")
    sender: str
    to: str
    cc: str
    date: str
    subject: str
    label_ids: list[str]
    body: str
    truncated: bool = Field(
        default=False,
        description="True when body was cut at max_chars_per_message",
    )
    attachments: list[Attachment]
    html_body: str = Field(
        default="", description="HTML source, filled when format is html"
    )
    raw: str = Field(
        default="", description="RFC 822 source, filled when format is raw"
    )


class Thread(BaseModel):
    id: str
    view_url: str = Field(default="", description="Opens it in Gmail")
    messages: list[Message]
    error: str | None = Field(
        default=None, description="Set when this thread could not be loaded"
    )


class SavedAttachment(BaseModel):
    path: str
    size: int
    mime_type: str


class Label(BaseModel):
    id: str
    name: str
    type: str = Field(description="system or user")
    color: str = Field(default="", description="Background colour, as hex")


class ThreadLabels(BaseModel):
    id: str
    label_ids: list[str]


class TrashResult(BaseModel):
    id: str
    trashed: bool


class DraftRef(BaseModel):
    draft_id: str
    message_id: str
    thread_id: str
    view_url: str = Field(default="", description="Opens it in Gmail")


class MessageLabels(BaseModel):
    id: str
    thread_id: str
    label_ids: list[str]


class Deleted(BaseModel):
    id: str = Field(description="Id of what was deleted")


class Draft(BaseModel):
    draft_id: str
    message: Message


class DraftSummary(BaseModel):
    draft_id: str
    view_url: str = Field(default="", description="Opens it in Gmail")
    message_id: str = ""
    thread_id: str = ""
    to: str = ""
    subject: str = ""
    date: str = ""
    snippet: str = ""
    error: str | None = Field(
        default=None, description="Set when this draft could not be loaded"
    )


class DraftList(BaseModel):
    drafts: list[DraftSummary]
    next_page_token: str | None = Field(
        default=None, description="Pass as page_token to get the next page"
    )


class SentMessage(BaseModel):
    message_id: str
    thread_id: str
    to: str = Field(default="", description="Who it went to, if known")
    cc: str = ""
    view_url: str = Field(default="", description="Opens it in Gmail")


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

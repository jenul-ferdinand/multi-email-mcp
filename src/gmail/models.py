"""Shapes of what the Gmail tools return.

Returning these instead of plain dicts makes the MCP library publish an output
schema per tool, and a misspelt or missing field fails here, not at the agent.
Google's own API payloads are deliberately not modelled.
"""

from typing import Literal

from pydantic import BaseModel, Field

from multi_email_mcp.shared.models import Attachment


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
    message_ids: list[str] = Field(
        default=[], description="Its messages, oldest first"
    )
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


class Matching(BaseModel):
    messages: int = Field(description="How many messages the search matches")
    capped: bool = Field(
        default=False,
        description="True when more than 20,000 match and counting stopped",
    )


class SenderCount(BaseModel):
    sender: str = Field(description="From header of its newest match")
    messages: int


class SenderCounts(BaseModel):
    messages: int = Field(description="How many messages were looked at")
    senders: list[SenderCount]
    next_page_token: str | None = Field(
        default=None, description="Pass as page_token for older messages"
    )


class BulkSender(BaseModel):
    sender: str = Field(description="From header of its newest match")
    messages: int = Field(description="How many of the matches it sent")
    unsubscribe: Literal["one-click", "link", "mailto", "none"] = Field(
        description="What its newest match offers"
    )


class BulkSenders(BaseModel):
    senders: list[BulkSender]
    capped: bool = Field(
        default=False,
        description="True when some matches were left out: shorten the dates",
    )


class Unsubscribed(BaseModel):
    sender: str
    status: int | None = Field(
        default=None,
        description="HTTP status the sender's server answered, if it did",
    )
    error: str | None = Field(
        default=None,
        description="Why it was refused, failed or was not accepted",
    )


class Changed(BaseModel):
    messages: int = Field(description="How many messages were changed")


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
    attachments: list[Attachment] | None = Field(
        description="Null when format is metadata or raw: not looked for"
    )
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


class Label(BaseModel):
    id: str
    name: str
    type: str = Field(description="system or user")
    color: str = Field(default="", description="Background colour, as hex")


class Filter(BaseModel):
    id: str
    query: str = Field(description="Gmail search for the mail it acts on")
    add_label_ids: list[str] = []
    remove_label_ids: list[str] = []
    forward: str = Field(
        default="", description="Address it forwards mail to, if it does"
    )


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

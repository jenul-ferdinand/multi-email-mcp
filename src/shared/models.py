"""Shapes every provider returns the same way."""

from pydantic import BaseModel, Field


class Attachment(BaseModel):
    index: int = Field(description="Position to give download_attachment")
    filename: str
    mime_type: str
    size: int


class SavedAttachment(BaseModel):
    path: str
    size: int
    mime_type: str


class SavedMessage(BaseModel):
    id: str = Field(description="The message the files came with")
    files: list[SavedAttachment] = []
    error: str | None = Field(
        default=None,
        description="Set when the message or any file of it was not saved",
    )

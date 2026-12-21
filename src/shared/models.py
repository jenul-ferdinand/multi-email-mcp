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

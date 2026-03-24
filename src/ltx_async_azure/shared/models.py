from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, computed_field


class JobStatus(str, Enum):
    queued = "queued"
    rejected = "rejected"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class GenerationParams(BaseModel):
    seed: int | None = None
    duration_seconds: int = Field(default=5, ge=1, le=30)
    steps: int = Field(default=30, ge=1, le=100)
    guidance: float = Field(default=3.0, ge=0.0, le=20.0)


class TelegramChat(BaseModel):
    id: int


class TelegramPhotoSize(BaseModel):
    file_id: str
    file_unique_id: str | None = None
    file_size: int | None = None
    width: int | None = None
    height: int | None = None


class TelegramDocument(BaseModel):
    file_id: str
    file_unique_id: str | None = None
    file_name: str | None = None
    mime_type: str | None = None
    file_size: int | None = None


class TelegramMessage(BaseModel):
    message_id: int
    chat: TelegramChat
    caption: str | None = None
    text: str | None = None
    photo: list[TelegramPhotoSize] = Field(default_factory=list)
    document: TelegramDocument | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def command_text(self) -> str | None:
        return self.caption or self.text


class TelegramUpdate(BaseModel):
    update_id: int
    message: TelegramMessage | None = None
    edited_message: TelegramMessage | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def effective_message(self) -> TelegramMessage | None:
        return self.message or self.edited_message


class TelegramFileReference(BaseModel):
    file_id: str
    file_name: str
    content_type: str
    file_size: int | None = None


class ParsedGenerateRequest(BaseModel):
    update_id: int
    chat_id: int
    message_id: int
    prompt: str
    params: GenerationParams
    file_ref: TelegramFileReference


class JobManifest(BaseModel):
    job_id: str
    chat_id: int
    telegram_update_id: int
    input_blob: str
    workflow_template: str
    prompt: str
    params: GenerationParams
    status: JobStatus = JobStatus.queued
    attempt: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    result_blob: str | None = None
    result_url: str | None = None
    error: str | None = None


class QueueEnvelope(BaseModel):
    job_id: str
    manifest_blob: str


class ComfyPromptResponse(BaseModel):
    prompt_id: str


class ComfyHistoryOutput(BaseModel):
    filename: str
    subfolder: str = ""
    type: str = ""


class ComfyHistoryNodeOutput(BaseModel):
    images: list[ComfyHistoryOutput] = Field(default_factory=list)
    gifs: list[ComfyHistoryOutput] = Field(default_factory=list)


class ComfyHistoryRecord(BaseModel):
    status: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, ComfyHistoryNodeOutput] = Field(default_factory=dict)

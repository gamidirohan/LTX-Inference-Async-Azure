from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ltx_async_azure.shared.models import ComfyHistoryOutput, ComfyHistoryRecord, ComfyHistoryNodeOutput
from ltx_async_azure.shared.telegram import TelegramFileMetadata


class InMemoryBlobStore:
    def __init__(self) -> None:
        self.inputs: dict[str, bytes] = {}
        self.manifests: dict[str, Any] = {}
        self.results: dict[str, bytes] = {}

    async def upload_input(self, *, job_id: str, filename: str, content: bytes, content_type: str) -> str:
        blob_name = self.input_blob_name(job_id, filename)
        self.inputs[blob_name] = content
        return blob_name

    async def download_input(self, blob_name: str) -> bytes:
        return self.inputs[blob_name]

    async def write_manifest(self, manifest: Any) -> str:
        blob_name = self.manifest_blob_name(manifest.job_id)
        self.manifests[blob_name] = manifest.model_copy(deep=True)
        return blob_name

    async def read_manifest(self, blob_name: str) -> Any:
        return self.manifests[blob_name].model_copy(deep=True)

    async def upload_result(self, *, job_id: str, filename: str, content: bytes, content_type: str) -> str:
        blob_name = self.result_blob_name(job_id, filename)
        self.results[blob_name] = content
        return blob_name

    async def generate_download_url(self, blob_name: str, *, expiry_hours: int = 24) -> str:
        return f"https://example.invalid/{blob_name}"

    @staticmethod
    def input_blob_name(job_id: str, filename: str) -> str:
        return f"inputs/{job_id}/{filename}"

    @staticmethod
    def manifest_blob_name(job_id: str) -> str:
        return f"manifests/{job_id}.json"

    @staticmethod
    def result_blob_name(job_id: str, filename: str) -> str:
        return f"results/{job_id}/{filename}"


class InMemoryStateStore:
    def __init__(self) -> None:
        self.updates: dict[int, dict[str, Any]] = {}
        self.jobs: dict[str, Any] = {}

    async def register_update(self, update_id: int, chat_id: int) -> bool:
        if update_id in self.updates:
            return False
        self.updates[update_id] = {"chatId": chat_id, "status": "received"}
        return True

    async def mark_update(self, update_id: int, *, status: str, job_id: str | None = None, reason: str | None = None) -> None:
        self.updates.setdefault(update_id, {})
        self.updates[update_id]["status"] = status
        if job_id:
            self.updates[update_id]["jobId"] = job_id
        if reason:
            self.updates[update_id]["reason"] = reason

    async def upsert_job(self, manifest: Any) -> None:
        self.jobs[manifest.job_id] = manifest.model_copy(deep=True)


class FakeQueuePublisher:
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, envelope: Any) -> None:
        self.sent.append(envelope)


class FakeVmController:
    def __init__(self, start_response: str = "started") -> None:
        self.start_response = start_response
        self.start_calls = 0
        self.deallocate_calls = 0

    async def start_if_needed(self) -> str:
        self.start_calls += 1
        return self.start_response

    async def deallocate(self) -> str:
        self.deallocate_calls += 1
        return "deallocated"


class FakeTelegramBot:
    def __init__(self, *, file_bytes: bytes = b"image-bytes") -> None:
        self.file_bytes = file_bytes
        self.sent_texts: list[dict[str, Any]] = []
        self.sent_documents: list[dict[str, Any]] = []
        self.requested_files: list[str] = []

    async def get_file_metadata(self, file_id: str) -> TelegramFileMetadata:
        self.requested_files.append(file_id)
        return TelegramFileMetadata(file_path=f"photos/{file_id}.jpg", file_size=len(self.file_bytes))

    async def download_file(self, file_path: str) -> bytes:
        return self.file_bytes

    async def send_text(self, *, chat_id: int, text: str, reply_to_message_id: int | None = None) -> None:
        self.sent_texts.append(
            {"chat_id": chat_id, "text": text, "reply_to_message_id": reply_to_message_id}
        )

    async def send_document(
        self,
        *,
        chat_id: int,
        filename: str,
        content: bytes,
        caption: str | None = None,
        content_type: str = "video/mp4",
    ) -> None:
        self.sent_documents.append(
            {
                "chat_id": chat_id,
                "filename": filename,
                "content": content,
                "caption": caption,
                "content_type": content_type,
            }
        )


class FakeReceiver:
    def __init__(self) -> None:
        self.completed: list[Any] = []
        self.abandoned: list[Any] = []

    async def complete_message(self, message: Any) -> None:
        self.completed.append(message)

    async def abandon_message(self, message: Any) -> None:
        self.abandoned.append(message)


class FakeMessage:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.body = json.dumps(payload)
        self.delivery_count = 1


class FakeComfyClient:
    def __init__(self, output_path: Path, *, fail: bool = False) -> None:
        self.output_path = output_path
        self.fail = fail
        self.prompt_payloads: list[dict[str, Any]] = []

    async def queue_prompt(self, workflow: dict[str, Any]) -> str:
        if self.fail:
            raise RuntimeError("queue failed")
        self.prompt_payloads.append(workflow)
        return "prompt-123"

    async def wait_for_completion(self, prompt_id: str) -> ComfyHistoryRecord:
        if self.fail:
            raise RuntimeError("render failed")
        return ComfyHistoryRecord(
            outputs={
                "save": ComfyHistoryNodeOutput(
                    gifs=[ComfyHistoryOutput(filename=self.output_path.name)]
                )
            }
        )

    def resolve_output_path(self, history: ComfyHistoryRecord) -> Path:
        return self.output_path


def telegram_update_payload(
    *,
    chat_id: int = 123456789,
    update_id: int = 1,
    text: str = '/generate "A cinematic drone shot" --steps 28 --guidance 4.5',
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": 10,
            "chat": {"id": chat_id},
            "caption": text,
            "photo": [
                {"file_id": "small-photo", "file_unique_id": "small", "file_size": 100},
                {"file_id": "large-photo", "file_unique_id": "large", "file_size": 200}
            ],
        },
    }

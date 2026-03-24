from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Any

import httpx

from .models import (
    GenerationParams,
    ParsedGenerateRequest,
    TelegramDocument,
    TelegramFileReference,
    TelegramMessage,
    TelegramPhotoSize,
    TelegramUpdate,
)


class TelegramRequestError(RuntimeError):
    pass


@dataclass(slots=True)
class TelegramFileMetadata:
    file_path: str
    file_size: int | None = None


def parse_generate_request(
    update: TelegramUpdate,
    *,
    allowed_chat_id: int,
    max_input_bytes: int,
) -> ParsedGenerateRequest:
    message = update.effective_message
    if message is None:
        raise ValueError("Update does not contain a message.")
    if message.chat.id != allowed_chat_id:
        raise PermissionError(f"Chat {message.chat.id} is not allowed.")

    command_text = (message.command_text or "").strip()
    if not command_text:
        raise ValueError("Missing /generate caption.")

    prompt, params = _parse_command_text(command_text)
    file_ref = _extract_file_reference(message, max_input_bytes=max_input_bytes)
    return ParsedGenerateRequest(
        update_id=update.update_id,
        chat_id=message.chat.id,
        message_id=message.message_id,
        prompt=prompt,
        params=params,
        file_ref=file_ref,
    )


def _parse_command_text(text: str) -> tuple[str, GenerationParams]:
    tokens = shlex.split(text)
    if not tokens:
        raise ValueError("Empty command.")
    command = tokens[0].split("@", maxsplit=1)[0]
    if command != "/generate":
        raise ValueError("Only /generate is supported.")

    seed: int | None = None
    duration = 5
    steps = 30
    guidance = 3.0
    prompt_parts: list[str] = []

    idx = 1
    while idx < len(tokens):
        token = tokens[idx]
        if token == "--seed":
            seed = int(_expect_value(tokens, idx))
            idx += 2
        elif token == "--duration":
            duration = int(_expect_value(tokens, idx))
            idx += 2
        elif token == "--steps":
            steps = int(_expect_value(tokens, idx))
            idx += 2
        elif token == "--guidance":
            guidance = float(_expect_value(tokens, idx))
            idx += 2
        else:
            prompt_parts.append(token)
            idx += 1

    prompt = " ".join(prompt_parts).strip()
    if not prompt:
        raise ValueError("Prompt text is required after /generate.")
    params = GenerationParams(
        seed=seed,
        duration_seconds=duration,
        steps=steps,
        guidance=guidance,
    )
    return prompt, params


def _expect_value(tokens: list[str], idx: int) -> str:
    if idx + 1 >= len(tokens):
        raise ValueError(f"Missing value for {tokens[idx]}.")
    return tokens[idx + 1]


def _extract_file_reference(message: TelegramMessage, *, max_input_bytes: int) -> TelegramFileReference:
    if message.photo:
        photo = _largest_photo(message.photo)
        return TelegramFileReference(
            file_id=photo.file_id,
            file_name=f"{photo.file_unique_id or photo.file_id}.jpg",
            content_type="image/jpeg",
            file_size=photo.file_size,
        )

    document = message.document
    if document is None:
        raise ValueError("Attach a Telegram photo or image document.")
    _validate_image_document(document, max_input_bytes=max_input_bytes)
    return TelegramFileReference(
        file_id=document.file_id,
        file_name=document.file_name or f"{document.file_unique_id or document.file_id}.bin",
        content_type=document.mime_type or "application/octet-stream",
        file_size=document.file_size,
    )


def _largest_photo(photos: list[TelegramPhotoSize]) -> TelegramPhotoSize:
    return max(photos, key=lambda item: item.file_size or 0)


def _validate_image_document(document: TelegramDocument, *, max_input_bytes: int) -> None:
    if not (document.mime_type or "").startswith("image/"):
        raise ValueError("Only image documents are supported.")
    if document.file_size and document.file_size > max_input_bytes:
        raise ValueError(
            f"Image document is too large. Limit is {max_input_bytes // (1024 * 1024)} MB."
        )


class TelegramBotClient:
    def __init__(self, bot_token: str, base_url: str = "https://api.telegram.org") -> None:
        self._bot_token = bot_token
        self._base_url = base_url.rstrip("/")
        self._bot_api_root = f"{self._base_url}/bot{self._bot_token}"
        self._bot_file_root = f"{self._base_url}/file/bot{self._bot_token}"
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0))

    async def close(self) -> None:
        await self._client.aclose()

    async def send_text(
        self,
        *,
        chat_id: int,
        text: str,
        reply_to_message_id: int | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "chat_id": str(chat_id),
            "text": text,
        }
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = str(reply_to_message_id)
        await self._post_json("sendMessage", data=payload)

    async def send_document(
        self,
        *,
        chat_id: int,
        filename: str,
        content: bytes,
        caption: str | None = None,
        content_type: str = "video/mp4",
    ) -> None:
        data = {"chat_id": str(chat_id)}
        if caption:
            data["caption"] = caption
        files = {"document": (filename, content, content_type)}
        await self._post_json("sendDocument", data=data, files=files)

    async def get_file_metadata(self, file_id: str) -> TelegramFileMetadata:
        payload = await self._post_json("getFile", data={"file_id": file_id})
        result = payload["result"]
        return TelegramFileMetadata(
            file_path=result["file_path"],
            file_size=result.get("file_size"),
        )

    async def download_file(self, file_path: str) -> bytes:
        response = await self._client.get(f"{self._bot_file_root}/{file_path}")
        response.raise_for_status()
        return response.content

    async def _post_json(
        self,
        method: str,
        *,
        data: dict[str, Any] | None = None,
        files: Any = None,
    ) -> dict[str, Any]:
        response = await self._client.post(
            f"{self._bot_api_root}/{method}",
            data=data,
            files=files,
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok", False):
            raise TelegramRequestError(f"Telegram API error on {method}: {payload}")
        return payload

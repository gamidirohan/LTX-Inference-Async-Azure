from __future__ import annotations

import pytest

from ltx_async_azure.shared.models import TelegramUpdate
from ltx_async_azure.shared.telegram import parse_generate_request

from tests.fakes import telegram_update_payload


def test_parse_generate_request_from_photo_caption() -> None:
    update = TelegramUpdate.model_validate(telegram_update_payload())

    request = parse_generate_request(update, allowed_chat_id=123456789, max_input_bytes=20 * 1024 * 1024)

    assert request.prompt == "A cinematic drone shot"
    assert request.params.steps == 28
    assert request.params.guidance == 4.5
    assert request.file_ref.file_id == "large-photo"
    assert request.file_ref.file_name.endswith(".jpg")


def test_parse_generate_request_rejects_non_image_document() -> None:
    payload = telegram_update_payload(text='/generate "Bad doc"')
    payload["message"].pop("photo")
    payload["message"]["document"] = {
        "file_id": "doc",
        "file_unique_id": "doc-1",
        "file_name": "notes.pdf",
        "mime_type": "application/pdf",
        "file_size": 123,
    }
    update = TelegramUpdate.model_validate(payload)

    with pytest.raises(ValueError, match="Only image documents are supported"):
        parse_generate_request(update, allowed_chat_id=123456789, max_input_bytes=1024)

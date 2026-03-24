from __future__ import annotations

from pathlib import Path

import pytest

from ltx_async_azure.control_plane.service import ControlPlaneService
from ltx_async_azure.shared.config import ControlPlaneSettings

from tests.fakes import (
    FakeQueuePublisher,
    FakeTelegramBot,
    FakeVmController,
    InMemoryBlobStore,
    InMemoryStateStore,
    telegram_update_payload,
)


def make_settings(tmp_path: Path) -> ControlPlaneSettings:
    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text("{}", encoding="utf-8")
    return ControlPlaneSettings(
        telegram_bot_token="token",
        telegram_allowed_chat_id=123456789,
        telegram_webhook_secret="secret",
        azure_storage_connection_string="UseDevelopmentStorage=true",
        azure_service_bus_connection_string="Endpoint=sb://example/;SharedAccessKeyName=name;SharedAccessKey=value",
        azure_subscription_id="sub",
        azure_resource_group_name="rg",
        azure_worker_vm_name="vm",
        workflow_template_path=workflow_path,
    )


@pytest.mark.asyncio
async def test_control_plane_queues_once_and_deduplicates(tmp_path: Path) -> None:
    blob_store = InMemoryBlobStore()
    state_store = InMemoryStateStore()
    queue = FakeQueuePublisher()
    telegram = FakeTelegramBot()
    vm = FakeVmController()
    service = ControlPlaneService(
        settings=make_settings(tmp_path),
        blob_store=blob_store,
        state_store=state_store,
        queue_publisher=queue,
        vm_controller=vm,
        telegram_bot=telegram,
    )

    first_body, first_status = await service.handle_webhook(telegram_update_payload(update_id=55))
    second_body, second_status = await service.handle_webhook(telegram_update_payload(update_id=55))

    assert first_status == 202
    assert first_body["status"] == "queued"
    assert second_status == 200
    assert second_body["status"] == "duplicate"
    assert len(queue.sent) == 1
    assert vm.start_calls == 1
    assert state_store.updates[55]["status"] == "queued"
    assert len(telegram.sent_texts) == 1


@pytest.mark.asyncio
async def test_control_plane_rejects_wrong_chat(tmp_path: Path) -> None:
    service = ControlPlaneService(
        settings=make_settings(tmp_path),
        blob_store=InMemoryBlobStore(),
        state_store=InMemoryStateStore(),
        queue_publisher=FakeQueuePublisher(),
        vm_controller=FakeVmController(),
        telegram_bot=FakeTelegramBot(),
    )

    body, status_code = await service.handle_webhook(telegram_update_payload(chat_id=999, update_id=56))

    assert status_code == 403
    assert body["status"] == "rejected"

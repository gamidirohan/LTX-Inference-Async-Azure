from __future__ import annotations

from pathlib import Path

import pytest

from ltx_async_azure.control_plane.service import ControlPlaneService
from ltx_async_azure.shared.config import ControlPlaneSettings, WorkerSettings
from ltx_async_azure.shared.models import QueueEnvelope
from ltx_async_azure.worker.service import WorkerService

from tests.fakes import (
    FakeComfyClient,
    FakeQueuePublisher,
    FakeReceiver,
    FakeTelegramBot,
    FakeVmController,
    InMemoryBlobStore,
    InMemoryStateStore,
    telegram_update_payload,
)


def control_plane_settings(tmp_path: Path) -> ControlPlaneSettings:
    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"seed":"{{seed}}"}', encoding="utf-8")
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


def worker_settings(tmp_path: Path) -> WorkerSettings:
    workflow_path = tmp_path / "workflow.json"
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir(exist_ok=True)
    output_dir.mkdir(exist_ok=True)
    return WorkerSettings(
        telegram_bot_token="token",
        telegram_allowed_chat_id=123456789,
        azure_storage_connection_string="UseDevelopmentStorage=true",
        azure_service_bus_connection_string="Endpoint=sb://example/;SharedAccessKeyName=name;SharedAccessKey=value",
        azure_subscription_id="sub",
        azure_resource_group_name="rg",
        azure_worker_vm_name="vm",
        workflow_template_path=workflow_path,
        comfyui_input_dir=input_dir,
        comfyui_output_dir=output_dir,
    )


@pytest.mark.asyncio
async def test_integration_queue_to_worker_completion(tmp_path: Path) -> None:
    blob_store = InMemoryBlobStore()
    state_store = InMemoryStateStore()
    queue = FakeQueuePublisher()
    telegram = FakeTelegramBot()
    vm = FakeVmController()
    producer = ControlPlaneService(
        settings=control_plane_settings(tmp_path),
        blob_store=blob_store,
        state_store=state_store,
        queue_publisher=queue,
        vm_controller=vm,
        telegram_bot=telegram,
    )

    body, status_code = await producer.handle_webhook(telegram_update_payload(update_id=100))

    assert status_code == 202
    envelope = queue.sent[0]
    assert envelope.job_id == body["jobId"]

    output_path = worker_settings(tmp_path).comfyui_output_dir / "job-1.mp4"
    output_path.write_bytes(b"video-result")
    comfy = FakeComfyClient(output_path)
    consumer = WorkerService(
        settings=worker_settings(tmp_path),
        blob_store=blob_store,
        state_store=state_store,
        telegram_bot=telegram,
        vm_controller=vm,
        comfy_client=comfy,
    )
    receiver = FakeReceiver()
    message = type("Msg", (), {"body": QueueEnvelope(job_id=envelope.job_id, manifest_blob=envelope.manifest_blob).model_dump_json()})

    await consumer.process_service_bus_message(receiver, message)

    assert receiver.completed
    assert state_store.jobs[envelope.job_id].status.value == "succeeded"
    assert len(telegram.sent_documents) == 1

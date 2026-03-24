from __future__ import annotations

from pathlib import Path

import pytest

from ltx_async_azure.shared.config import WorkerSettings
from ltx_async_azure.shared.models import GenerationParams, JobManifest, QueueEnvelope
from ltx_async_azure.worker.service import WorkerService

from tests.fakes import (
    FakeComfyClient,
    FakeMessage,
    FakeReceiver,
    FakeTelegramBot,
    FakeVmController,
    InMemoryBlobStore,
    InMemoryStateStore,
)


def make_settings(tmp_path: Path) -> WorkerSettings:
    workflow_path = tmp_path / "workflow.json"
    workflow_path.write_text('{"seed":"{{seed}}"}', encoding="utf-8")
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    output_dir.mkdir()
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
        worker_idle_timeout_seconds=10,
    )


async def _seed_manifest(blob_store: InMemoryBlobStore, settings: WorkerSettings) -> tuple[JobManifest, FakeMessage]:
    input_blob = await blob_store.upload_input(
        job_id="job-1",
        filename="reference.jpg",
        content=b"image-bytes",
        content_type="image/jpeg",
    )
    manifest = JobManifest(
        job_id="job-1",
        chat_id=123456789,
        telegram_update_id=11,
        input_blob=input_blob,
        workflow_template=str(settings.workflow_template_path),
        prompt="hello world",
        params=GenerationParams(seed=7, steps=12, guidance=2.5, duration_seconds=4),
    )
    manifest_blob = await blob_store.write_manifest(manifest)
    return manifest, FakeMessage(QueueEnvelope(job_id="job-1", manifest_blob=manifest_blob).model_dump())


@pytest.mark.asyncio
async def test_worker_service_sends_small_video_directly(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    blob_store = InMemoryBlobStore()
    state_store = InMemoryStateStore()
    telegram = FakeTelegramBot()
    vm = FakeVmController()
    output_path = settings.comfyui_output_dir / "job-1.mp4"
    output_path.write_bytes(b"small-video")
    comfy = FakeComfyClient(output_path)
    _, message = await _seed_manifest(blob_store, settings)
    receiver = FakeReceiver()
    service = WorkerService(
        settings=settings,
        blob_store=blob_store,
        state_store=state_store,
        telegram_bot=telegram,
        vm_controller=vm,
        comfy_client=comfy,
    )

    await service.process_service_bus_message(receiver, message)

    assert receiver.completed
    assert len(telegram.sent_documents) == 1
    assert state_store.jobs["job-1"].status.value == "succeeded"


@pytest.mark.asyncio
async def test_worker_service_falls_back_to_link_for_large_video(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    settings.telegram_direct_send_max_bytes = 5
    blob_store = InMemoryBlobStore()
    state_store = InMemoryStateStore()
    telegram = FakeTelegramBot()
    output_path = settings.comfyui_output_dir / "job-1.mp4"
    output_path.write_bytes(b"this-is-larger-than-five-bytes")
    comfy = FakeComfyClient(output_path)
    _, message = await _seed_manifest(blob_store, settings)
    service = WorkerService(
        settings=settings,
        blob_store=blob_store,
        state_store=state_store,
        telegram_bot=telegram,
        vm_controller=FakeVmController(),
        comfy_client=comfy,
    )

    await service.process_service_bus_message(FakeReceiver(), message)

    assert not telegram.sent_documents
    assert telegram.sent_texts
    assert "Download:" in telegram.sent_texts[0]["text"]


@pytest.mark.asyncio
async def test_worker_service_abandons_message_on_failure(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    blob_store = InMemoryBlobStore()
    state_store = InMemoryStateStore()
    _, message = await _seed_manifest(blob_store, settings)
    service = WorkerService(
        settings=settings,
        blob_store=blob_store,
        state_store=state_store,
        telegram_bot=FakeTelegramBot(),
        vm_controller=FakeVmController(),
        comfy_client=FakeComfyClient(settings.comfyui_output_dir / "missing.mp4", fail=True),
    )
    receiver = FakeReceiver()

    with pytest.raises(RuntimeError, match="queue failed"):
        await service.process_service_bus_message(receiver, message)

    assert receiver.abandoned
    assert state_store.jobs["job-1"].status.value == "failed"


@pytest.mark.asyncio
async def test_worker_idle_timeout_deallocates(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    vm = FakeVmController()
    service = WorkerService(
        settings=settings,
        blob_store=InMemoryBlobStore(),
        state_store=InMemoryStateStore(),
        telegram_bot=FakeTelegramBot(),
        vm_controller=vm,
        comfy_client=FakeComfyClient(settings.comfyui_output_dir / "unused.mp4"),
        clock=lambda: 20.0,
    )

    should_stop = await service.handle_idle_tick(last_activity_at=0.0)

    assert should_stop is True
    assert vm.deallocate_calls == 1

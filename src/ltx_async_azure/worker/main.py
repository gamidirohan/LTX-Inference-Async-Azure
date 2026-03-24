from __future__ import annotations

import asyncio
import logging
import time

from azure.servicebus.aio import AutoLockRenewer

from ltx_async_azure.shared.config import get_worker_settings
from ltx_async_azure.shared.storage import (
    BlobJobStore,
    JobStateStore,
    VmController,
    build_async_credential,
    build_sync_credential,
    create_blob_service_client,
    create_compute_management_client,
    create_service_bus_client,
    create_table_service_client,
)
from ltx_async_azure.shared.telegram import TelegramBotClient

from .comfy import ComfyUiClient
from .service import WorkerService


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def _async_main() -> int:
    settings = get_worker_settings()
    async_credential = build_async_credential(settings.azure_managed_identity_client_id)
    sync_credential = build_sync_credential(settings.azure_managed_identity_client_id)

    blob_service = create_blob_service_client(settings, async_credential)
    table_service = create_table_service_client(settings, async_credential)
    service_bus = create_service_bus_client(settings, async_credential)
    compute_client = create_compute_management_client(settings, sync_credential)

    blob_store = BlobJobStore(blob_service, settings)
    state_store = JobStateStore(table_service, settings.azure_table_name)
    await blob_store.initialize()
    await state_store.initialize()

    telegram_bot = TelegramBotClient(
        bot_token=settings.telegram_bot_token,
        base_url=settings.telegram_api_base_url,
    )
    vm_controller = VmController(
        compute_client,
        resource_group_name=settings.azure_resource_group_name,
        vm_name=settings.azure_worker_vm_name,
    )
    comfy_client = ComfyUiClient(
        api_url=settings.comfyui_api_url,
        output_dir=settings.comfyui_output_dir,
    )
    worker = WorkerService(
        settings=settings,
        blob_store=blob_store,
        state_store=state_store,
        telegram_bot=telegram_bot,
        vm_controller=vm_controller,
        comfy_client=comfy_client,
    )

    idle_since = time.monotonic()
    lock_renewer = AutoLockRenewer(max_lock_renewal_duration=settings.service_bus_lock_renewal_seconds)
    try:
        async with service_bus:
            async with service_bus.get_queue_receiver(
                queue_name=settings.azure_service_bus_queue_name,
                max_wait_time=settings.service_bus_max_wait_seconds,
                prefetch_count=1,
            ) as receiver:
                while True:
                    messages = await receiver.receive_messages(
                        max_message_count=1,
                        max_wait_time=settings.service_bus_max_wait_seconds,
                    )
                    if not messages:
                        if await worker.handle_idle_tick(idle_since):
                            logger.info("Worker deallocated after idling out.")
                            return 0
                        continue

                    idle_since = time.monotonic()
                    for message in messages:
                        lock_renewer.register(
                            receiver,
                            message,
                            max_lock_renewal_duration=settings.service_bus_lock_renewal_seconds,
                        )
                        try:
                            await worker.process_service_bus_message(receiver, message)
                            idle_since = time.monotonic()
                        except Exception:
                            logger.exception("Queue message failed and was abandoned for retry.")
    finally:
        await lock_renewer.close()
        await telegram_bot.close()
        await comfy_client.close()
        await async_credential.close()
        sync_credential.close()


def main() -> None:
    raise SystemExit(asyncio.run(_async_main()))

from __future__ import annotations

import asyncio
import json
from typing import Any

import azure.functions as func

from ltx_async_azure.shared.config import get_control_plane_settings
from ltx_async_azure.shared.storage import (
    BlobJobStore,
    JobStateStore,
    QueuePublisher,
    VmController,
    build_async_credential,
    build_sync_credential,
    create_blob_service_client,
    create_compute_management_client,
    create_service_bus_client,
    create_table_service_client,
)
from ltx_async_azure.shared.telegram import TelegramBotClient

from .service import ControlPlaneService


class ControlPlaneRuntime:
    def __init__(self) -> None:
        self._initialize_lock = asyncio.Lock()
        self._initialized = False
        self.settings = None
        self.service: ControlPlaneService | None = None
        self._async_credential = None

    async def initialize(self) -> None:
        if self._initialized:
            return
        async with self._initialize_lock:
            if self._initialized:
                return

            self.settings = get_control_plane_settings()
            self._async_credential = build_async_credential(self.settings.azure_managed_identity_client_id)
            sync_credential = build_sync_credential(self.settings.azure_managed_identity_client_id)
            blob_service = create_blob_service_client(self.settings, self._async_credential)
            table_service = create_table_service_client(self.settings, self._async_credential)
            service_bus = create_service_bus_client(self.settings, self._async_credential)
            compute_client = create_compute_management_client(self.settings, sync_credential)

            blob_store = BlobJobStore(blob_service, self.settings)
            state_store = JobStateStore(table_service, self.settings.azure_table_name)
            await blob_store.initialize()
            await state_store.initialize()

            self.service = ControlPlaneService(
                settings=self.settings,
                blob_store=blob_store,
                state_store=state_store,
                queue_publisher=QueuePublisher(service_bus, self.settings.azure_service_bus_queue_name),
                vm_controller=VmController(
                    compute_client,
                    resource_group_name=self.settings.azure_resource_group_name,
                    vm_name=self.settings.azure_worker_vm_name,
                ),
                telegram_bot=TelegramBotClient(
                    bot_token=self.settings.telegram_bot_token,
                    base_url=self.settings.telegram_api_base_url,
                ),
            )
            self._initialized = True


runtime = ControlPlaneRuntime()
app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


def _json_response(payload: dict[str, Any], *, status_code: int) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(payload),
        status_code=status_code,
        mimetype="application/json",
    )


@app.function_name(name="TelegramWebhook")
@app.route(route="api/telegram/webhook", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
async def telegram_webhook(req: func.HttpRequest) -> func.HttpResponse:
    await runtime.initialize()
    assert runtime.service is not None

    secret = req.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if not runtime.service.webhook_secret_is_valid(secret):
        return _json_response({"status": "unauthorized"}, status_code=401)

    try:
        payload = req.get_json()
    except ValueError:
        return _json_response({"status": "bad-request", "reason": "invalid-json"}, status_code=400)

    body, status_code = await runtime.service.handle_webhook(payload)
    return _json_response(body, status_code=status_code)


@app.function_name(name="Health")
@app.route(route="api/health", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
async def health(_: func.HttpRequest) -> func.HttpResponse:
    await runtime.initialize()
    assert runtime.service is not None
    payload = await runtime.service.handle_health()
    return _json_response(payload, status_code=200)


@app.function_name(name="ManualRetry")
@app.route(route="api/admin/jobs/{job_id}/retry", methods=["POST"])
async def manual_retry(req: func.HttpRequest) -> func.HttpResponse:
    await runtime.initialize()
    assert runtime.service is not None
    job_id = req.route_params["job_id"]
    retry_token = req.headers.get("x-admin-retry-token")
    payload, status_code = await runtime.service.handle_manual_retry(job_id, retry_token)
    return _json_response(payload, status_code=status_code)

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

from azure.core.exceptions import ResourceNotFoundError

from ltx_async_azure.shared.config import ControlPlaneSettings
from ltx_async_azure.shared.models import JobManifest, JobStatus, QueueEnvelope, TelegramUpdate
from ltx_async_azure.shared.telegram import TelegramBotClient, parse_generate_request


logger = logging.getLogger(__name__)


class ControlPlaneService:
    def __init__(
        self,
        *,
        settings: ControlPlaneSettings,
        blob_store: Any,
        state_store: Any,
        queue_publisher: Any,
        vm_controller: Any,
        telegram_bot: TelegramBotClient,
    ) -> None:
        self._settings = settings
        self._blob_store = blob_store
        self._state_store = state_store
        self._queue_publisher = queue_publisher
        self._vm_controller = vm_controller
        self._telegram_bot = telegram_bot

    def webhook_secret_is_valid(self, provided_secret: str | None) -> bool:
        expected = self._settings.telegram_webhook_secret
        if not expected:
            return True
        return provided_secret == expected

    async def handle_health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "app": self._settings.app_name,
            "workerVmConfigured": bool(
                self._settings.azure_subscription_id
                and self._settings.azure_resource_group_name
                and self._settings.azure_worker_vm_name
            ),
            "workflowTemplate": str(self._settings.workflow_template_path).replace("\\", "/"),
            "queueName": self._settings.azure_service_bus_queue_name,
        }

    async def handle_manual_retry(self, job_id: str, provided_token: str | None) -> tuple[dict[str, Any], int]:
        expected_token = self._settings.admin_retry_token
        if expected_token and provided_token != expected_token:
            return {"status": "unauthorized"}, 401

        manifest_blob = self._blob_store.manifest_blob_name(job_id)
        try:
            manifest = await self._blob_store.read_manifest(manifest_blob)
        except ResourceNotFoundError:
            return {"status": "not-found", "jobId": job_id}, 404

        manifest.status = JobStatus.queued
        manifest.error = None
        await self._blob_store.write_manifest(manifest)
        await self._state_store.upsert_job(manifest)
        await self._queue_publisher.send(QueueEnvelope(job_id=manifest.job_id, manifest_blob=manifest_blob))
        vm_action = await self._vm_controller.start_if_needed()
        return {
            "status": "queued",
            "jobId": manifest.job_id,
            "vmAction": vm_action,
        }, 202

    async def handle_webhook(self, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
        update = TelegramUpdate.model_validate(payload)
        message = update.effective_message
        if message is None:
            return {"status": "ignored", "reason": "no-message"}, 202

        is_new = await self._state_store.register_update(update.update_id, message.chat.id)
        if not is_new:
            return {"status": "duplicate", "updateId": update.update_id}, 200

        try:
            request = parse_generate_request(
                update,
                allowed_chat_id=self._settings.telegram_allowed_chat_id,
                max_input_bytes=self._settings.telegram_max_input_bytes,
            )
        except PermissionError as exc:
            await self._state_store.mark_update(update.update_id, status="rejected", reason=str(exc))
            await self._safe_send_text(message.chat.id, str(exc), reply_to_message_id=message.message_id)
            return {"status": "rejected", "reason": str(exc)}, 403
        except ValueError as exc:
            await self._state_store.mark_update(update.update_id, status="rejected", reason=str(exc))
            await self._safe_send_text(message.chat.id, f"Request rejected: {exc}", reply_to_message_id=message.message_id)
            return {"status": "rejected", "reason": str(exc)}, 400

        try:
            file_metadata = await self._telegram_bot.get_file_metadata(request.file_ref.file_id)
            content = await self._telegram_bot.download_file(file_metadata.file_path)
            job_id = uuid4().hex
            input_blob = await self._blob_store.upload_input(
                job_id=job_id,
                filename=request.file_ref.file_name,
                content=content,
                content_type=request.file_ref.content_type,
            )
            manifest = JobManifest(
                job_id=job_id,
                chat_id=request.chat_id,
                telegram_update_id=request.update_id,
                input_blob=input_blob,
                workflow_template=str(self._settings.workflow_template_path).replace("\\", "/"),
                prompt=request.prompt,
                params=request.params,
            )
            manifest_blob = await self._blob_store.write_manifest(manifest)
            await self._state_store.upsert_job(manifest)
            await self._queue_publisher.send(QueueEnvelope(job_id=job_id, manifest_blob=manifest_blob))
            vm_action = await self._vm_controller.start_if_needed()
            await self._state_store.mark_update(update.update_id, status="queued", job_id=job_id)
            await self._telegram_bot.send_text(
                chat_id=request.chat_id,
                text=(
                    f"Queued job {job_id[:8]} for LTX-2.3.\n"
                    f"Seed: {request.params.seed if request.params.seed is not None else 'auto'} | "
                    f"Duration: {request.params.duration_seconds}s | Steps: {request.params.steps}\n"
                    f"Worker action: {vm_action}"
                ),
                reply_to_message_id=request.message_id,
            )
            return {"status": "queued", "jobId": job_id, "vmAction": vm_action}, 202
        except Exception as exc:
            logger.exception("Failed to process Telegram webhook update %s", update.update_id)
            await self._state_store.mark_update(update.update_id, status="failed", reason=str(exc))
            await self._safe_send_text(message.chat.id, f"Failed to queue job: {exc}", reply_to_message_id=message.message_id)
            return {"status": "failed", "reason": str(exc)}, 500

    async def _safe_send_text(self, chat_id: int, text: str, *, reply_to_message_id: int | None = None) -> None:
        try:
            await self._telegram_bot.send_text(
                chat_id=chat_id,
                text=text,
                reply_to_message_id=reply_to_message_id,
            )
        except Exception:
            logger.warning("Unable to send Telegram message to chat %s", chat_id, exc_info=True)

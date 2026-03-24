from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from ltx_async_azure.shared.config import WorkerSettings
from ltx_async_azure.shared.models import JobStatus, QueueEnvelope
from ltx_async_azure.shared.workflow import load_workflow_template, render_workflow_template, workflow_context


logger = logging.getLogger(__name__)


class WorkerService:
    def __init__(
        self,
        *,
        settings: WorkerSettings,
        blob_store: Any,
        state_store: Any,
        telegram_bot: Any,
        vm_controller: Any,
        comfy_client: Any,
        clock: Any = time.monotonic,
    ) -> None:
        self._settings = settings
        self._blob_store = blob_store
        self._state_store = state_store
        self._telegram_bot = telegram_bot
        self._vm_controller = vm_controller
        self._comfy_client = comfy_client
        self._clock = clock

    async def process_service_bus_message(self, receiver: Any, message: Any) -> None:
        manifest = None
        try:
            envelope = QueueEnvelope.model_validate_json(_message_body(message))
            manifest = await self._blob_store.read_manifest(envelope.manifest_blob)
            manifest.attempt += 1
            manifest.status = JobStatus.running
            manifest.error = None
            await self._blob_store.write_manifest(manifest)
            await self._state_store.upsert_job(manifest)

            input_bytes = await self._blob_store.download_input(manifest.input_blob)
            local_input_path = await self._write_input_file(manifest.job_id, manifest.input_blob, input_bytes)
            workflow_template = load_workflow_template(self._settings.workflow_template_path)
            workflow = render_workflow_template(
                workflow_template,
                workflow_context(manifest, local_input_path=str(local_input_path)),
            )

            prompt_id = await self._comfy_client.queue_prompt(workflow)
            history = await self._comfy_client.wait_for_completion(prompt_id)
            output_path = self._comfy_client.resolve_output_path(history)
            output_bytes = output_path.read_bytes()

            result_blob = await self._blob_store.upload_result(
                job_id=manifest.job_id,
                filename=output_path.name,
                content=output_bytes,
                content_type="video/mp4",
            )
            result_url = await self._blob_store.generate_download_url(result_blob)

            manifest.status = JobStatus.succeeded
            manifest.result_blob = result_blob
            manifest.result_url = result_url
            manifest.error = None
            await self._blob_store.write_manifest(manifest)
            await self._state_store.upsert_job(manifest)

            if len(output_bytes) <= self._settings.telegram_direct_send_max_bytes:
                await self._telegram_bot.send_document(
                    chat_id=manifest.chat_id,
                    filename=output_path.name,
                    content=output_bytes,
                    caption=f"Job {manifest.job_id[:8]} finished.\nBlob link: {result_url}",
                )
            else:
                await self._telegram_bot.send_text(
                    chat_id=manifest.chat_id,
                    text=(
                        f"Job {manifest.job_id[:8]} finished.\n"
                        f"Output exceeded the direct Telegram send threshold.\n"
                        f"Download: {result_url}"
                    ),
                )

            await receiver.complete_message(message)
        except Exception as exc:
            logger.exception("Worker failed processing queue message.")
            if manifest is not None:
                manifest.status = JobStatus.failed
                manifest.error = str(exc)
                await self._blob_store.write_manifest(manifest)
                await self._state_store.upsert_job(manifest)
            try:
                await receiver.abandon_message(message)
            except Exception:
                logger.warning("Unable to abandon Service Bus message cleanly.", exc_info=True)
            raise

    async def handle_idle_tick(self, last_activity_at: float) -> bool:
        idle_for = self._clock() - last_activity_at
        if idle_for < self._settings.worker_idle_timeout_seconds:
            return False
        await self._vm_controller.deallocate()
        return True

    async def _write_input_file(self, job_id: str, input_blob_name: str, content: bytes) -> Path:
        file_name = Path(input_blob_name).name
        local_path = self._settings.comfyui_input_dir / f"{job_id}-{file_name}"
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(content)
        return local_path


def _message_body(message: Any) -> str:
    if isinstance(message.body, bytes):
        return message.body.decode("utf-8")
    if isinstance(message.body, str):
        return message.body
    if hasattr(message.body, "__iter__"):
        chunks = []
        for item in message.body:
            chunks.append(item.decode("utf-8") if isinstance(item, bytes) else str(item))
        return "".join(chunks)
    return json.dumps(message.body)

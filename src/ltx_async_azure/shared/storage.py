from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.data.tables import UpdateMode
from azure.data.tables.aio import TableServiceClient
from azure.identity import DefaultAzureCredential as SyncDefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential
from azure.mgmt.compute import ComputeManagementClient
from azure.servicebus import ServiceBusMessage
from azure.servicebus.aio import ServiceBusClient
from azure.storage.blob import BlobSasPermissions, ContentSettings, generate_blob_sas
from azure.storage.blob.aio import BlobServiceClient

from .config import BaseAppSettings
from .models import JobManifest, QueueEnvelope


def build_async_credential(client_id: str | None) -> AsyncDefaultAzureCredential:
    return AsyncDefaultAzureCredential(managed_identity_client_id=client_id)


def build_sync_credential(client_id: str | None) -> SyncDefaultAzureCredential:
    return SyncDefaultAzureCredential(managed_identity_client_id=client_id)


def create_blob_service_client(
    settings: BaseAppSettings,
    credential: AsyncDefaultAzureCredential,
) -> BlobServiceClient:
    if settings.azure_storage_connection_string:
        return BlobServiceClient.from_connection_string(settings.azure_storage_connection_string)
    return BlobServiceClient(settings.azure_storage_account_url, credential=credential)


def create_table_service_client(
    settings: BaseAppSettings,
    credential: AsyncDefaultAzureCredential,
) -> TableServiceClient:
    if settings.azure_storage_connection_string:
        return TableServiceClient.from_connection_string(settings.azure_storage_connection_string)
    account_url = settings.azure_storage_account_url.rstrip("/")
    table_endpoint = f"{account_url.replace('.blob.', '.table.')}"
    return TableServiceClient(endpoint=table_endpoint, credential=credential)


def create_service_bus_client(
    settings: BaseAppSettings,
    credential: AsyncDefaultAzureCredential,
) -> ServiceBusClient:
    if settings.azure_service_bus_connection_string:
        return ServiceBusClient.from_connection_string(settings.azure_service_bus_connection_string)
    return ServiceBusClient(
        fully_qualified_namespace=settings.azure_service_bus_namespace,
        credential=credential,
    )


def create_compute_management_client(
    settings: BaseAppSettings,
    credential: SyncDefaultAzureCredential,
) -> ComputeManagementClient | None:
    if not settings.azure_subscription_id:
        return None
    return ComputeManagementClient(credential=credential, subscription_id=settings.azure_subscription_id)


class BlobJobStore:
    def __init__(self, client: BlobServiceClient, settings: BaseAppSettings) -> None:
        self._client = client
        self._settings = settings
        self._initialized = False

    async def initialize(self) -> None:
        if self._initialized:
            return
        for container_name in (
            self._settings.azure_jobs_container_name,
            self._settings.azure_results_container_name,
        ):
            container = self._client.get_container_client(container_name)
            try:
                await container.create_container()
            except ResourceExistsError:
                pass
        self._initialized = True

    async def upload_input(
        self,
        *,
        job_id: str,
        filename: str,
        content: bytes,
        content_type: str,
    ) -> str:
        blob_name = self.input_blob_name(job_id, filename)
        blob_client = self._client.get_blob_client(
            container=self._settings.azure_jobs_container_name,
            blob=blob_name,
        )
        await blob_client.upload_blob(
            content,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )
        return blob_name

    async def download_input(self, blob_name: str) -> bytes:
        blob_client = self._client.get_blob_client(
            container=self._settings.azure_jobs_container_name,
            blob=blob_name,
        )
        return await (await blob_client.download_blob()).readall()

    async def write_manifest(self, manifest: JobManifest) -> str:
        blob_name = self.manifest_blob_name(manifest.job_id)
        blob_client = self._client.get_blob_client(
            container=self._settings.azure_jobs_container_name,
            blob=blob_name,
        )
        payload = json.dumps(manifest.model_dump(mode="json"), indent=2).encode("utf-8")
        await blob_client.upload_blob(
            payload,
            overwrite=True,
            content_settings=ContentSettings(content_type="application/json"),
        )
        return blob_name

    async def read_manifest(self, blob_name: str) -> JobManifest:
        blob_client = self._client.get_blob_client(
            container=self._settings.azure_jobs_container_name,
            blob=blob_name,
        )
        payload = await (await blob_client.download_blob()).readall()
        return JobManifest.model_validate_json(payload)

    async def upload_result(
        self,
        *,
        job_id: str,
        filename: str,
        content: bytes,
        content_type: str,
    ) -> str:
        blob_name = self.result_blob_name(job_id, filename)
        blob_client = self._client.get_blob_client(
            container=self._settings.azure_results_container_name,
            blob=blob_name,
        )
        await blob_client.upload_blob(
            content,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )
        return blob_name

    async def generate_download_url(self, blob_name: str, *, expiry_hours: int = 24) -> str:
        blob_client = self._client.get_blob_client(
            container=self._settings.azure_results_container_name,
            blob=blob_name,
        )
        blob_url = blob_client.url
        try:
            now = datetime.now(UTC)
            delegation_key = await self._client.get_user_delegation_key(
                key_start_time=now - timedelta(minutes=5),
                key_expiry_time=now + timedelta(hours=expiry_hours),
            )
            sas = generate_blob_sas(
                account_name=self._client.account_name,
                container_name=self._settings.azure_results_container_name,
                blob_name=blob_name,
                user_delegation_key=delegation_key,
                permission=BlobSasPermissions(read=True),
                expiry=now + timedelta(hours=expiry_hours),
                start=now - timedelta(minutes=5),
            )
            return f"{blob_url}?{sas}"
        except Exception:
            return blob_url

    @staticmethod
    def input_blob_name(job_id: str, filename: str) -> str:
        return f"inputs/{job_id}/{_safe_blob_name(filename)}"

    @staticmethod
    def manifest_blob_name(job_id: str) -> str:
        return f"manifests/{job_id}.json"

    @staticmethod
    def result_blob_name(job_id: str, filename: str) -> str:
        return f"results/{job_id}/{_safe_blob_name(filename)}"


class JobStateStore:
    def __init__(self, table_service: TableServiceClient, table_name: str) -> None:
        self._table_service = table_service
        self._table_name = table_name
        self._table_client = None
        self._initialized = False

    async def initialize(self) -> None:
        if self._initialized:
            return
        await self._table_service.create_table_if_not_exists(self._table_name)
        self._table_client = self._table_service.get_table_client(self._table_name)
        self._initialized = True

    async def register_update(self, update_id: int, chat_id: int) -> bool:
        entity = {
            "PartitionKey": "telegram_update",
            "RowKey": str(update_id),
            "chatId": chat_id,
            "status": "received",
            "updatedAt": datetime.now(UTC).isoformat(),
        }
        try:
            await self._table_client.create_entity(entity=entity)
            return True
        except ResourceExistsError:
            return False

    async def mark_update(
        self,
        update_id: int,
        *,
        status: str,
        job_id: str | None = None,
        reason: str | None = None,
    ) -> None:
        entity = {
            "PartitionKey": "telegram_update",
            "RowKey": str(update_id),
            "status": status,
            "updatedAt": datetime.now(UTC).isoformat(),
        }
        if job_id:
            entity["jobId"] = job_id
        if reason:
            entity["reason"] = reason
        await self._table_client.upsert_entity(entity=entity, mode=UpdateMode.MERGE)

    async def upsert_job(self, manifest: JobManifest) -> None:
        entity = {
            "PartitionKey": "job",
            "RowKey": manifest.job_id,
            "chatId": manifest.chat_id,
            "telegramUpdateId": manifest.telegram_update_id,
            "status": manifest.status.value,
            "inputBlob": manifest.input_blob,
            "workflowTemplate": manifest.workflow_template,
            "attempt": manifest.attempt,
            "createdAt": manifest.created_at.isoformat(),
            "updatedAt": datetime.now(UTC).isoformat(),
            "resultBlob": manifest.result_blob or "",
            "resultUrl": manifest.result_url or "",
            "error": manifest.error or "",
        }
        await self._table_client.upsert_entity(entity=entity, mode=UpdateMode.REPLACE)

    async def get_job_entity(self, job_id: str) -> dict[str, Any] | None:
        try:
            return await self._table_client.get_entity(partition_key="job", row_key=job_id)
        except ResourceNotFoundError:
            return None


class QueuePublisher:
    def __init__(self, service_bus_client: ServiceBusClient, queue_name: str) -> None:
        self._service_bus_client = service_bus_client
        self._queue_name = queue_name

    async def send(self, envelope: QueueEnvelope) -> None:
        async with self._service_bus_client.get_queue_sender(self._queue_name) as sender:
            payload = json.dumps(envelope.model_dump(mode="json"))
            await sender.send_messages(ServiceBusMessage(payload, content_type="application/json"))


class VmController:
    def __init__(
        self,
        compute_client: ComputeManagementClient | None,
        *,
        resource_group_name: str | None,
        vm_name: str | None,
    ) -> None:
        self._compute_client = compute_client
        self._resource_group_name = resource_group_name
        self._vm_name = vm_name

    async def start_if_needed(self) -> str:
        if not self._is_configured:
            return "unconfigured"
        power_state = await self.power_state()
        if power_state in {"PowerState/running", "PowerState/starting"}:
            return "already-running"
        await asyncio.to_thread(self._start_blocking)
        return "started"

    async def deallocate(self) -> str:
        if not self._is_configured:
            return "unconfigured"
        await asyncio.to_thread(self._deallocate_blocking)
        return "deallocated"

    async def power_state(self) -> str:
        if not self._is_configured:
            return "unconfigured"

        def read_instance_view() -> str:
            instance_view = self._compute_client.virtual_machines.instance_view(
                self._resource_group_name,
                self._vm_name,
            )
            for status in instance_view.statuses or []:
                if status.code and status.code.startswith("PowerState/"):
                    return status.code
            return "unknown"

        return await asyncio.to_thread(read_instance_view)

    @property
    def _is_configured(self) -> bool:
        return bool(self._compute_client and self._resource_group_name and self._vm_name)

    def _start_blocking(self) -> None:
        poller = self._compute_client.virtual_machines.begin_start(
            self._resource_group_name,
            self._vm_name,
        )
        poller.result()

    def _deallocate_blocking(self) -> None:
        poller = self._compute_client.virtual_machines.begin_deallocate(
            self._resource_group_name,
            self._vm_name,
        )
        poller.result()


def _safe_blob_name(value: str) -> str:
    return value.replace("\\", "-").replace("/", "-")

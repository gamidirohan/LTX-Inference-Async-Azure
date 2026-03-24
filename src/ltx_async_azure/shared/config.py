from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseAppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "ltx-async-azure"
    telemetry_enabled: bool = Field(default=True, alias="TELEMETRY_ENABLED")

    telegram_bot_token: str = Field(alias="TELEGRAM_BOT_TOKEN")
    telegram_allowed_chat_id: int = Field(alias="TELEGRAM_ALLOWED_CHAT_ID")
    telegram_webhook_secret: str | None = Field(default=None, alias="TELEGRAM_WEBHOOK_SECRET")
    telegram_api_base_url: str = Field(default="https://api.telegram.org", alias="TELEGRAM_API_BASE_URL")
    telegram_direct_send_max_bytes: int = Field(default=50 * 1024 * 1024, alias="TELEGRAM_DIRECT_SEND_MAX_BYTES")
    telegram_max_input_bytes: int = Field(default=20 * 1024 * 1024, alias="TELEGRAM_MAX_INPUT_BYTES")

    azure_storage_connection_string: str | None = Field(default=None, alias="AZURE_STORAGE_CONNECTION_STRING")
    azure_storage_account_url: str | None = Field(default=None, alias="AZURE_STORAGE_ACCOUNT_URL")
    azure_jobs_container_name: str = Field(default="jobs", alias="AZURE_JOBS_CONTAINER_NAME")
    azure_results_container_name: str = Field(default="results", alias="AZURE_RESULTS_CONTAINER_NAME")
    azure_table_name: str = Field(default="jobstate", alias="AZURE_TABLE_NAME")

    azure_service_bus_connection_string: str | None = Field(default=None, alias="AZURE_SERVICE_BUS_CONNECTION_STRING")
    azure_service_bus_namespace: str | None = Field(default=None, alias="AZURE_SERVICE_BUS_NAMESPACE")
    azure_service_bus_queue_name: str = Field(default="ltx-jobs", alias="AZURE_SERVICE_BUS_QUEUE_NAME")

    azure_subscription_id: str | None = Field(default=None, alias="AZURE_SUBSCRIPTION_ID")
    azure_resource_group_name: str | None = Field(default=None, alias="AZURE_RESOURCE_GROUP_NAME")
    azure_worker_vm_name: str | None = Field(default=None, alias="AZURE_WORKER_VM_NAME")
    azure_managed_identity_client_id: str | None = Field(default=None, alias="AZURE_MANAGED_IDENTITY_CLIENT_ID")

    workflow_template_path: Path = Field(
        default=Path("workflows/ltx-2.3-image-to-video.json"),
        alias="WORKFLOW_TEMPLATE_PATH",
    )

    @model_validator(mode="after")
    def validate_azure_connectivity(self) -> "BaseAppSettings":
        if not (self.azure_storage_connection_string or self.azure_storage_account_url):
            raise ValueError(
                "Either AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT_URL must be set."
            )
        if not (
            self.azure_service_bus_connection_string or self.azure_service_bus_namespace
        ):
            raise ValueError(
                "Either AZURE_SERVICE_BUS_CONNECTION_STRING or AZURE_SERVICE_BUS_NAMESPACE must be set."
            )
        return self


class ControlPlaneSettings(BaseAppSettings):
    admin_retry_token: str | None = Field(default=None, alias="ADMIN_RETRY_TOKEN")


class WorkerSettings(BaseAppSettings):
    comfyui_api_url: str = Field(default="http://127.0.0.1:8188", alias="COMFYUI_API_URL")
    comfyui_output_dir: Path = Field(default=Path("/opt/ComfyUI/output"), alias="COMFYUI_OUTPUT_DIR")
    comfyui_input_dir: Path = Field(default=Path("/opt/ComfyUI/input"), alias="COMFYUI_INPUT_DIR")
    worker_idle_timeout_seconds: int = Field(default=600, alias="WORKER_IDLE_TIMEOUT_SECONDS")
    service_bus_max_wait_seconds: int = Field(default=15, alias="SERVICE_BUS_MAX_WAIT_SECONDS")
    service_bus_lock_renewal_seconds: int = Field(default=3600, alias="SERVICE_BUS_LOCK_RENEWAL_SECONDS")


@lru_cache(maxsize=1)
def get_control_plane_settings() -> ControlPlaneSettings:
    return ControlPlaneSettings()


@lru_cache(maxsize=1)
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()

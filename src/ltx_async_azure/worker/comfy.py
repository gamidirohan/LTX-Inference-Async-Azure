from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from ltx_async_azure.shared.models import ComfyHistoryRecord, ComfyPromptResponse


class ComfyUiClient:
    def __init__(
        self,
        *,
        api_url: str,
        output_dir: Path,
        poll_interval_seconds: float = 5.0,
        timeout_seconds: float = 7200.0,
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._output_dir = output_dir
        self._poll_interval_seconds = poll_interval_seconds
        self._timeout_seconds = timeout_seconds
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(120.0))

    async def close(self) -> None:
        await self._client.aclose()

    async def queue_prompt(self, workflow: dict[str, Any]) -> str:
        response = await self._client.post(
            f"{self._api_url}/prompt",
            json={"prompt": workflow},
        )
        response.raise_for_status()
        payload = ComfyPromptResponse.model_validate(response.json())
        return payload.prompt_id

    async def wait_for_completion(self, prompt_id: str) -> ComfyHistoryRecord:
        deadline = asyncio.get_running_loop().time() + self._timeout_seconds
        while True:
            record = await self.get_history(prompt_id)
            if record and record.outputs:
                return record
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(f"Timed out waiting for ComfyUI prompt {prompt_id}.")
            await asyncio.sleep(self._poll_interval_seconds)

    async def get_history(self, prompt_id: str) -> ComfyHistoryRecord | None:
        response = await self._client.get(f"{self._api_url}/history/{prompt_id}")
        response.raise_for_status()
        payload = response.json()
        if prompt_id not in payload:
            return None
        return ComfyHistoryRecord.model_validate(payload[prompt_id])

    def resolve_output_path(self, history: ComfyHistoryRecord) -> Path:
        for node_output in history.outputs.values():
            for output in [*node_output.gifs, *node_output.images]:
                if output.filename.endswith(".mp4"):
                    return self._output_dir / output.subfolder / output.filename
        raise FileNotFoundError("ComfyUI history did not contain an .mp4 output.")

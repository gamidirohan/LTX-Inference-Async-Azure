# Runbook

## Job Flow

1. Telegram sends a webhook update to Azure Functions.
2. The control plane validates secret header, chat id, and `/generate` payload.
3. The reference image goes to Blob Storage, the manifest goes to Blob Storage, update and job state go to Table Storage, and a tiny envelope goes to Service Bus.
4. The control plane starts the worker VM if needed.
5. The worker receives the queue message, renews the lock during inference, renders through ComfyUI, uploads the result to Blob Storage, and replies in Telegram.
6. If idle for the configured timeout, the worker deallocates itself.

## Operational Rules

- Spot interruption means the next attempt starts from the beginning.
- Do not move the source of truth into Telegram.
- Do not push large workflow JSON into Service Bus.
- Keep result delivery under Telegram's direct-send threshold when possible; otherwise send only the Blob link.

## Validation Path

- `uv run pytest`
- `az bicep build --file infra/bicep/main.bicep`
- Send a test Telegram image while the worker VM is deallocated.
- Confirm one queue message, one manifest blob, worker boot, result upload, and Telegram reply.

# Troubleshooting

## Worker Does Not Start

- Run `ops/preflight_azure.ps1` and confirm the chosen region and zone still support both `Standard_NC24ads_A100_v4` and `PremiumV2_LRS`.
- Check whether the Function App identity has VM action rights on the resource group.
- If the region is saturated, switch the worker region before changing the control plane region.

## Queue or State Drift

- If a job exists in Telegram but not in Blob or Table, the webhook ingestion path failed before persistence.
- If a manifest exists but no queue message exists, inspect Service Bus sender permissions and Function logs.
- If a queue message exists but the worker never updates the manifest, inspect VM identity, worker service health, and ComfyUI reachability.

## Telegram Problems

- A `401` on the webhook usually means the secret header does not match `TELEGRAM_WEBHOOK_SECRET`.
- A rejected request from the allowed user usually means the message did not include a photo or image document, or the `/generate` prompt was malformed.
- If direct file upload fails, check output size and fall back to Blob link delivery.

## ComfyUI Problems

- Verify the real workflow template has replaced the scaffold.
- Verify the weights are mounted on the Premium SSD v2 data disk and visible to ComfyUI.
- Verify `comfyui.service` is healthy before blaming the worker loop.

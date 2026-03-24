# LTX Inference Async Azure - Agent Context

This repo builds a Telegram-first asynchronous inference pipeline for LTX-2.3 on Azure Spot.

## Core Rules

1. Always use the repo `.venv` created by `uv`. Do not use the global Python or a second virtualenv.
2. Treat Azure Service Bus + Blob Storage + Table Storage as the authoritative job state. Telegram is only UX and notification transport.
3. Keep the worker target on `NC24ads_A100_v4` or another `32GB+ VRAM` Azure GPU. Do not optimize the production path around `24GB` A10 assumptions for LTX-2.3 22B.
4. Keep the worker region decoupled from the control plane region. Current defaults should prefer `eastus`, then `centralus`, then `northeurope` for the Spot worker unless the user asks for a different tradeoff.
5. Use Azure Functions webhook ingestion for Telegram. Do not add long polling or a Telegram listener on the worker.
6. Spot interruption behavior in v1 is retry-from-start. Do not imply true mid-generation checkpoint resume unless the implementation changes.
7. Keep Service Bus payloads tiny. Queue only a job envelope and store the full manifest/workflow state in Blob Storage.
8. Preserve the separate zonal `PremiumV2_LRS` data disk design for model weights and cache. Do not convert that disk into the OS disk path.
9. Prefer managed identity for Azure access. Fall back to connection strings only for local development or explicit bootstrapping.
10. Any Azure infra change should keep the single-user, single-worker v1 contract intact unless the user explicitly asks for VMSS scale-out.
11. If you update the repo-level workflow or runbook, also update `skills/ltx-async-azure/`.

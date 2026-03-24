---
name: ltx-async-azure
description: Deploy, operate, and troubleshoot this repository's Telegram-driven asynchronous LTX-2.3 on Azure stack. Use when working on the Azure Functions control plane, Service Bus or Blob or Table job flow, Spot GPU worker lifecycle, region selection for NC24ads_A100_v4, Bicep deployment, worker image bootstrap, or repo runbooks for this project.
---

# LTX Async Azure

## Overview

Use this skill when changing or operating the Telegram-first async inference system in this repo. Keep the architecture fixed unless the user asks otherwise: Telegram is UX, Azure Functions is the always-on control plane, Azure Service Bus plus Blob plus Table are the authoritative state layer, and the Spot worker retries from the start after interruption.

## Workflow

1. Confirm whether the change affects the control plane, the worker, or infra. Keep Service Bus payloads small and push full manifests to Blob Storage.
2. For region or SKU changes, read `references/deploy.md` first and prefer the region-agile worker model. As of March 24, 2026, the repo defaults should favor East US, then Central US, then North Europe for `NC24ads_A100_v4 Spot` unless the user has a stronger constraint.
3. For control-plane work, preserve the Telegram webhook pattern. Do not reintroduce long polling or treat Telegram update history as the durable queue.
4. For worker changes, preserve the single-worker v1 contract, `retry-from-start` semantics, the separate Premium SSD v2 data disk, and the `uv`-managed app environment.
5. When modifying operations or infra, update the matching reference file in this skill if the deploy path, runbook, or failure handling changed.

## Quick Checks

- Run `uv sync --group dev` before local verification.
- Run `uv run pytest` after Python changes.
- Run `az bicep build --file infra/bicep/main.bicep` after Bicep edits.
- Use `ops/preflight_azure.ps1` before changing worker region, zone, or SKU defaults.
- Use `ops/grant_rbac.ps1` after provisioning identities and data-plane resources.

## References

- Read `references/deploy.md` for deployment order, region checks, and image/bootstrap steps.
- Read `references/runbook.md` for job lifecycle, service responsibilities, and validation flow.
- Read `references/troubleshooting.md` for Spot, Telegram, ComfyUI, and Azure data-plane failure patterns.

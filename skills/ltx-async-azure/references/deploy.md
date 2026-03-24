# Deploy

## Region Defaults

- Keep the control plane and storage in the chosen home region, but treat the worker region as independent.
- Prefer `eastus` for the Spot worker by default, with `centralus` and `northeurope` as the first fallback regions.
- Keep `controlPlaneLocation` and `workerLocation` separate in Bicep and in operational thinking.

## Normal Deployment Order

1. Run `ops/preflight_azure.ps1` to check the worker SKU, zone, Premium SSD v2 support, and current spot pricing.
2. Build the gold image with `ops/build_managed_image.sh` or update the managed image reference if one already exists.
3. Deploy `infra/bicep/main.bicep` with an explicit worker region and managed image id.
4. Run `ops/grant_rbac.ps1` so the Function App and VM identities can access Storage, Service Bus, and VM actions.
5. Copy the repo to the worker, then run `ops/deploy_worker_app.sh`.
6. Deploy the Function App package from repo root so `function_app.py`, `host.json`, `requirements.txt`, and `src/` ship together.

## Important Defaults

- Keep `requirements.txt` as `-e .` so the Function App installs the local package from `pyproject.toml`.
- Keep `function_app.py` at repo root and the actual logic under `src/ltx_async_azure/control_plane/`.
- Keep `WORKFLOW_TEMPLATE_PATH` pointing at the scaffolded workflow unless the repo adds a real exported ComfyUI workflow.

# Muse-Studio Integration Plan

## Overview

This document defines the recommended integration between `Muse Studio` and this repository's Azure-based asynchronous LTX rendering stack.

Default architecture:

- `Muse Studio` = planning, scene authoring, storyboarding, and user-facing creative workflow
- `LTX-inference-async-azure` = authoritative remote execution backend for heavy LTX-2.3 jobs

The goal is to let Muse remain the creative workspace while this repo handles the expensive and failure-prone parts of long-running GPU inference: durable queueing, Spot worker lifecycle, retry-after-eviction, and result delivery.

This plan is written as an implementation handoff for an engineer or agent. It is intentionally detailed enough to build from directly, while staying structured and operational.

Related docs:

- `docs/env-setup.md`

## Goals

- Allow Muse Studio to submit LTX-heavy jobs to this Azure async backend instead of relying on direct/local ComfyUI execution for those jobs.
- Preserve durable state in Azure Blob Storage, Table Storage, and Service Bus.
- Keep Spot GPU failures transparent to the Muse user experience through retry-safe job handling.
- Avoid coupling Muse directly to ComfyUI internals for long-running cloud renders.
- Establish a clean interface boundary so Muse can later support multiple render providers, with Azure async as one provider.

## Current State

### What Muse Studio appears to provide

Based on the previously discussed repository description, Muse Studio is a creative application with:

- a user-facing frontend for project or scene planning
- a backend layer for orchestration
- ComfyUI-oriented image or video generation flows

For this plan, assume Muse is local-first or at least currently optimized for direct generation workflows rather than durable remote queue orchestration.

### What this repo already provides

This repository already contains the core primitives needed for a durable remote render backend:

- Azure Functions control plane HTTP endpoints in `src/ltx_async_azure/control_plane/function_app.py`
- manifest and queue contracts in `src/ltx_async_azure/shared/models.py`
- Blob, Table, Service Bus, and VM lifecycle wiring in `src/ltx_async_azure/shared/storage.py`
- Spot worker orchestration and ComfyUI execution in `src/ltx_async_azure/worker/`

Current job model highlights:

- `JobManifest` stores `job_id`, `input_blob`, `workflow_template`, `prompt`, `params`, `status`, `attempt`, `result_blob`, `result_url`, and `error`
- `QueueEnvelope` keeps the queue payload small by containing only `job_id` and `manifest_blob`
- current job statuses are `queued`, `rejected`, `running`, `succeeded`, and `failed`

## Recommended Integration Mode

### Default: Muse as UI, Azure as execution backend

Muse should become the planning and request-submission layer for LTX jobs. This repo should remain the source of truth for remote job state and execution.

That means:

- Muse builds the job request
- Muse sends it to an Azure ingress endpoint in this repo
- Azure persists assets and state
- Azure queues and runs the remote render
- Muse polls or receives completion updates and displays the result

### Not the default: hybrid local plus remote

A hybrid model is possible later:

- local ComfyUI for short or cheap jobs
- remote Azure async for heavy LTX-2.3 jobs

But this should not be the v1 integration default because it complicates routing, status semantics, testing, and user expectations.

## Why Not Direct ComfyUI for LTX Jobs

Direct ComfyUI execution is not the best default for LTX-heavy jobs when the system depends on Azure Spot GPUs.

Reasons:

- long-running generations need durable state outside the GPU host
- Spot eviction can happen at any point
- queue state must survive worker restarts
- user-facing UX should not depend on a single live ComfyUI instance
- Muse should not have to manage VM start, deallocation, or Azure retry behavior

This repo already solves those problems with:

- Blob-backed manifests
- Service Bus queue envelopes
- Table-backed dedupe and state
- worker auto-start and auto-deallocate behavior

Muse should rely on those guarantees rather than trying to own them itself.

## Target Architecture

### Request flow

1. User creates or edits a scene in Muse Studio.
2. User clicks a remote render action for an LTX-capable scene or shot.
3. Muse backend resolves the scene into a provider-neutral remote render request.
4. Muse backend submits the request to a new Azure ingress endpoint in this repo.
5. Azure control plane validates the request, stores input assets in Blob Storage, writes a `JobManifest`, writes dedupe or state rows in Table Storage, and publishes a `QueueEnvelope` to Service Bus.
6. Azure starts the Spot worker if needed.
7. Worker reads the manifest, prepares the ComfyUI workflow, runs the render, uploads the result to Blob Storage, and updates job state.
8. Muse backend polls job status or receives a completion callback.
9. Muse attaches the result URL and metadata to the scene artifact and shows final status in the UI.

### Logical components

- Muse frontend
- Muse backend adapter layer
- Azure ingress endpoint in this repo
- Blob Storage for inputs, manifests, and results
- Table Storage for dedupe and job state
- Service Bus for queueing
- Spot GPU worker running ComfyUI and LTX workflow

## Integration Boundary

The integration should happen at the backend-to-backend API layer.

Muse should not call the worker directly.
Muse should not write directly to Service Bus, Blob Storage, or Table Storage.
Muse should call a stable HTTP API exposed by the Azure control plane in this repo.

## Proposed Public Interfaces

### 1. Submit remote render job

Proposed endpoint:

- `POST /api/render-jobs`

Purpose:

- Accept a Muse-originated remote render request and convert it into this repo's existing manifest plus queue model.

Minimum request payload:

```json
{
  "source": "muse-studio",
  "source_request_id": "uuid-or-scene-render-id",
  "project_id": "project-123",
  "scene_id": "scene-456",
  "shot_id": "shot-01",
  "prompt": "Cinematic dolly shot through a rainy neon street",
  "workflow_template": "ltx-2.3-image-to-video",
  "input_assets": [
    {
      "type": "image",
      "url": "https://example.invalid/reference.png"
    }
  ],
  "params": {
    "seed": 42,
    "duration_seconds": 5,
    "steps": 30,
    "guidance": 3.5
  },
  "callback": {
    "mode": "poll"
  }
}
```

Minimum response payload:

```json
{
  "job_id": "f6aa1d56f1c9494a8c1b3a2d8ab5b7aa",
  "status": "queued",
  "status_url": "/api/render-jobs/f6aa1d56f1c9494a8c1b3a2d8ab5b7aa",
  "result_url": null
}
```

Notes:

- `source_request_id` should be idempotency-safe from Muse's side.
- `workflow_template` should reference a known remote workflow profile rather than raw arbitrary ComfyUI JSON in v1.
- `input_assets` should support URL-based fetch or upload handoff; direct inline binary is optional, not required for v1.

### 2. Get job status

Proposed endpoint:

- `GET /api/render-jobs/{job_id}`

Purpose:

- Return the current status, mapped result metadata, and failure details if available.

Minimum response payload:

```json
{
  "job_id": "f6aa1d56f1c9494a8c1b3a2d8ab5b7aa",
  "status": "running",
  "attempt": 1,
  "project_id": "project-123",
  "scene_id": "scene-456",
  "result_url": null,
  "error": null
}
```

### 3. Optional callback contract

Proposed later endpoint behavior:

- Azure calls a Muse backend callback when status reaches terminal state

Example callback event:

```json
{
  "job_id": "f6aa1d56f1c9494a8c1b3a2d8ab5b7aa",
  "status": "succeeded",
  "result_url": "https://storage.example.invalid/results/clip.mp4",
  "scene_id": "scene-456",
  "shot_id": "shot-01"
}
```

For v1, polling is simpler and should be the default.

## Mapping Muse Concepts to Current Repo Contracts

This section aligns Muse terminology with the current data model already present in this repo.

### Muse to Azure manifest mapping

- Muse `project_id` -> new metadata field attached to the remote job or stored in an auxiliary manifest extension
- Muse `scene_id` -> remote job metadata for traceability and UI reconciliation
- Muse `shot_id` -> optional remote job metadata if Muse distinguishes shots within scenes
- Muse workflow selection -> `workflow_template`
- Muse prompt -> `prompt`
- Muse render params -> `params`
- Muse source asset or reference image -> `input_blob` after Azure ingestion
- Muse output scene artifact -> `result_blob` plus `result_url`

### Current gap

`JobManifest` currently stores Telegram-specific fields:

- `chat_id`
- `telegram_update_id`

For Muse integration, the manifest model will need one of these two approaches:

1. extend `JobManifest` with generic source metadata such as `source`, `source_request_id`, `project_id`, `scene_id`, and `shot_id`
2. keep `JobManifest` minimal and add a separate metadata structure keyed by `job_id`

Recommended default:

- extend `JobManifest` to support generic source metadata while keeping Telegram fields optional or source-specific

This keeps the source of truth in one place and avoids unnecessary joins in the control plane.

## Backend Integration Point in Muse

Muse should add a remote render provider abstraction in its backend.

### Proposed provider behavior

Muse backend should expose a provider interface conceptually like:

- `submit_render_job(...)`
- `get_render_job_status(job_id)`
- `handle_render_completion(...)`

Azure async becomes one provider implementation under that abstraction.

### Why a provider abstraction

- keeps Muse from being hardcoded to this Azure backend forever
- makes future local, cloud, or third-party render providers easier to add
- isolates request mapping and status translation in one place

### Recommended v1 behavior inside Muse

- when the user selects remote LTX rendering, Muse routes to the Azure async provider
- Muse stores `job_id` against the scene or shot record
- Muse polls until terminal state
- Muse updates the scene artifact with `result_url` and terminal metadata

## Status Vocabulary

Muse should display a provider-normalized status model:

- `queued`
- `starting`
- `running`
- `succeeded`
- `failed`

### Mapping from current repo statuses

Current repo statuses:

- `queued`
- `rejected`
- `running`
- `succeeded`
- `failed`

Recommended Muse mapping:

- repo `queued` -> Muse `queued`
- worker VM boot in progress or VM start requested -> Muse `starting`
- repo `running` -> Muse `running`
- repo `succeeded` -> Muse `succeeded`
- repo `failed` -> Muse `failed`
- repo `rejected` -> Muse `failed` with validation-specific error messaging

### Adapter requirement

Because `starting` does not currently exist as a persisted status in this repo, the Muse adapter layer should infer it from submission-time behavior until the backend adds an explicit persisted transitional state.

## Failure and Retry Semantics

### Azure-side behavior

The current system assumption remains:

- Spot interruption retries from the start
- no true mid-generation checkpoint resume in v1

### Muse-side requirements

Muse must treat remote submission as idempotent.

That means:

- repeated clicks or retries from the Muse backend should not create duplicate remote jobs when the same source request is retried
- Muse should preserve and reuse `source_request_id` across retried submissions
- Muse UI should show “retrying” or equivalent internal behavior without implying partial resume

### Failure modes to account for

- Azure ingress validation failure
- asset download or upload failure
- queue publish failure
- worker boot delay
- Spot eviction during render
- ComfyUI workflow failure
- result upload failure
- callback or polling failure on the Muse side

## Phased Rollout

### Phase 1: backend submission plus polling

Deliver:

- Muse backend can submit a scene render to Azure
- Azure accepts the request and produces a `job_id`
- Muse stores that `job_id`
- Muse polls status
- Muse shows result URL when complete

Constraints:

- no callback delivery yet
- only one remote workflow profile is required
- metadata can be minimal as long as `project_id` and `scene_id` survive end to end

Success criteria:

- one Muse scene can launch an Azure async job and display the resulting clip reliably

### Phase 2: richer metadata and completion callbacks

Deliver:

- richer scene and shot metadata in job manifests
- optional callback from Azure to Muse backend
- more expressive progress handling
- clearer failure surfacing in the Muse UI

Success criteria:

- Muse no longer needs aggressive polling and can reconcile scene results more cleanly

### Phase 3: export and scene-pipeline integration

Deliver:

- scene-level outputs become input to larger export or stitching workflows
- Muse can assemble completed remote renders into broader project exports

Success criteria:

- async rendered clips become first-class building blocks in the Muse pipeline

### Explicitly deferred

Not default in this plan:

- hybrid local plus remote job routing
- arbitrary raw ComfyUI graph upload from Muse
- true checkpoint resume across Spot eviction

## Risks and Unknowns

- Muse may currently assume direct access to a local ComfyUI instance.
- Muse auth and this repo's ingress auth are not yet defined.
- Workflow compatibility may require a translation layer between Muse-side workflow concepts and remote `workflow_template` identifiers.
- The current manifest model is still Telegram-first and will need source-generalization for a clean multi-source design.
- Polling intervals, status freshness, and callback signing are not yet defined.

## Authentication and Trust Model

Auth is currently an open design point and must be chosen before implementation.

Recommended v1 default:

- Muse backend authenticates to Azure ingress with a shared bearer token or signed internal API key
- public users never call Azure ingress directly

Do not use the Telegram webhook secret for Muse integration.
Do not expose internal queue or storage credentials to Muse frontend clients.

## Acceptance Criteria for This Integration

The integration is considered well-specified when an implementer can answer all of the following without making product decisions:

- which system owns authoritative remote job state
- which API Muse calls to submit a remote render
- which API Muse calls to retrieve status
- how Muse concepts map to remote manifest fields
- which statuses users see in Muse
- how Spot retry behavior is presented
- what happens in v1 versus later phases

## Test and Validation Scenarios

The eventual implementation should be verified with at least these scenarios:

1. Muse submits a valid scene render and receives a `job_id`.
2. Azure ingress persists the manifest and queue envelope correctly.
3. Muse polls the remote status endpoint until completion.
4. Completed result URL is attached back to the originating Muse scene.
5. Duplicate submit with the same source request is handled idempotently.
6. Validation failure is surfaced in Muse as a clean failed state.
7. Spot interruption leads to retry-from-start semantics without corrupting Muse state.
8. Result upload succeeds and terminal state is visible to Muse.

## Recommended Next Implementation Tasks

### Muse-side

- add a remote render provider abstraction
- add Azure async as a provider implementation
- persist `job_id` against scene or shot records
- add polling-based status refresh
- add result attachment to scene artifacts

### This repo

- add non-Telegram submission endpoints for remote render jobs
- generalize `JobManifest` for multi-source requests
- add status lookup endpoint
- add idempotency handling keyed by `source_request_id`
- preserve current Blob plus Table plus Service Bus execution path

### Integration testing

- create one end-to-end test scene from Muse into Azure async
- verify result reconciliation into Muse UI
- test retry and duplicate-submission behavior

## Recommendation

Integrate Muse Studio with this repo by treating Muse as the creative control surface and this Azure stack as the remote execution engine for heavy LTX jobs.

That gives:

- cleaner separation of concerns
- better durability under Spot conditions
- a more scalable long-running render path
- less operational logic inside Muse itself

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .models import JobManifest


PLACEHOLDER_PATTERN = re.compile(r"\{\{([a-zA-Z0-9_]+)\}\}")


def load_workflow_template(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def render_workflow_template(template: Any, context: dict[str, Any]) -> Any:
    if isinstance(template, dict):
        return {key: render_workflow_template(value, context) for key, value in template.items()}
    if isinstance(template, list):
        return [render_workflow_template(value, context) for value in template]
    if isinstance(template, str):
        exact_match = PLACEHOLDER_PATTERN.fullmatch(template)
        if exact_match:
            return context.get(exact_match.group(1), template)

        def replace(match: re.Match[str]) -> str:
            return str(context.get(match.group(1), match.group(0)))

        return PLACEHOLDER_PATTERN.sub(replace, template)
    return template


def workflow_context(manifest: JobManifest, *, local_input_path: str) -> dict[str, Any]:
    return {
        "job_id": manifest.job_id,
        "prompt": manifest.prompt,
        "seed": manifest.params.seed if manifest.params.seed is not None else 0,
        "duration_seconds": manifest.params.duration_seconds,
        "steps": manifest.params.steps,
        "guidance": manifest.params.guidance,
        "input_image": local_input_path,
    }

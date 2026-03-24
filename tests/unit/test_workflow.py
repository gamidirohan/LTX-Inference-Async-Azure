from __future__ import annotations

from ltx_async_azure.shared.workflow import render_workflow_template


def test_render_workflow_template_preserves_exact_placeholder_types() -> None:
    template = {"seed": "{{seed}}", "text": "Prompt: {{prompt}}"}

    rendered = render_workflow_template(template, {"seed": 42, "prompt": "hello"})

    assert rendered["seed"] == 42
    assert isinstance(rendered["seed"], int)
    assert rendered["text"] == "Prompt: hello"

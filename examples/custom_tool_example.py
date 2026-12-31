"""Example: Extending CodingAgent programmatically with a custom developer tool.

Run from the repository root:
    PYTHONPATH=src python3 examples/custom_tool_example.py
"""

from __future__ import annotations

import json
from pathlib import Path

from codingagent.config import AgentConfig
from codingagent.core import CodingAgent
from codingagent.providers import MockProvider
from codingagent.tools import tool
from codingagent.types import LLMResponse, TokenUsage, ToolCall, ToolRiskLevel


@tool(
    name="count_todo_comments",
    description="Scan Python files in the repository and count TODO / FIXME markers.",
    parameters={
        "type": "object",
        "properties": {
            "directory": {
                "type": "string",
                "description": "Relative directory to scan (default: 'src').",
            }
        },
    },
    risk_level=ToolRiskLevel.READ,
)
def count_todo_comments(directory: str = "src") -> str:
    root = Path.cwd() / directory
    hits = []
    if root.exists():
        for py_file in root.rglob("*.py"):
            for lineno, line in enumerate(py_file.read_text(encoding="utf-8").splitlines(), 1):
                if "TODO" in line or "FIXME" in line:
                    hits.append(f"{py_file.relative_to(Path.cwd())}:{lineno}: {line.strip()}")
    return json.dumps({"count": len(hits), "matches": hits[:20]}, ensure_ascii=False, indent=2)


def main() -> None:
    config = AgentConfig.from_env(provider="mock", approval_mode="auto")

    # Script a deterministic 2-step turn showing the custom tool in action
    provider = MockProvider(
        scripted_responses=[
            LLMResponse(
                content="Let me scan the repository for TODO/FIXME markers using the custom tool.",
                tool_calls=[
                    ToolCall(
                        id="custom_1",
                        name="count_todo_comments",
                        arguments={"directory": "src"},
                    )
                ],
                usage=TokenUsage(prompt_tokens=100, completion_tokens=30, total_tokens=130),
            ),
            LLMResponse(
                content="Scan completed via custom `count_todo_comments` tool! No unresolved TODOs found.",
                usage=TokenUsage(prompt_tokens=150, completion_tokens=20, total_tokens=170),
            ),
        ]
    )

    agent = CodingAgent(config=config, provider=provider)
    agent.registry.register(count_todo_comments)

    result = agent.run("Check if there are any TODO comments in src/")
    print(f"Answer: {result.final_answer}")
    print(f"Steps: {result.steps_taken}, Tools called: {result.tool_calls_count}")


if __name__ == "__main__":
    main()

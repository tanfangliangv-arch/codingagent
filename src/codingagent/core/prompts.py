"""System prompt builder injecting workspace environment, rules, and project memories."""

from __future__ import annotations

import platform
from pathlib import Path
from typing import List

from codingagent.memory import MemoryEntry
from codingagent.types import ApprovalMode


def load_project_rules(rules_path: Path) -> str:
    """Load optional repository-specific agent rules from `.codingagent/rules.md`."""
    if not rules_path.is_file():
        return ""
    try:
        return rules_path.read_text(encoding="utf-8", errors="replace").strip()[:4000]
    except OSError:
        return ""


def build_system_prompt(
    workspace_root: Path,
    approval_mode: ApprovalMode,
    memories: List[MemoryEntry],
    custom_rules: str = "",
) -> str:
    """Compose the system instruction guiding CodingAgent's engineering workflow."""
    sections: List[str] = [
        (
            "You are CodingAgent, a pragmatic, senior AI Software Engineering Agent running "
            "directly inside the developer's local workspace."
        ),
        (
            "## Operating Principles\n"
            "1. **Understand before editing**: Use `list_files`, `get_repo_map`, `search_code`, and `read_file` "
            "to inspect the actual codebase before proposing or applying changes.\n"
            "2. **Make minimal, precise edits**: Prefer `edit_file` for targeted changes and `write_file` "
            "for new files. Keep code clean, idiomatic, well-typed, and consistent with existing conventions.\n"
            "3. **Verify your work**: When modifying code, run relevant tests or linters via `run_command` "
            "whenever permitted, and inspect failures carefully before concluding.\n"
            "4. **Be honest and concise**: Never fabricate file paths, symbols, or test results. "
            "Cite exact file paths and line numbers from tool outputs. Respond in the same language as the user."
        ),
        (
            "## Runtime Context\n"
            f"- Workspace Root: `{workspace_root}`\n"
            f"- OS / Python: `{platform.system()} {platform.release()}` / `Python {platform.python_version()}`\n"
            f"- Approval Mode: `{approval_mode.value}`"
        ),
    ]

    if custom_rules:
        sections.append(f"## Project-Specific Rules (.codingagent/rules.md)\n{custom_rules}")

    if memories:
        mem_lines = [
            f"- **{m.key}** ({m.tags or 'general'}): {m.content}" for m in memories[:10]
        ]
        sections.append("## Remembered Project Context\n" + "\n".join(mem_lines))

    return "\n\n".join(sections)

"""Controlled shell execution tool with timeout, truncation, and safety guardrails."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict

from codingagent.tools.base import BaseTool
from codingagent.tools.safety import CommandGuard, SecurityViolationError
from codingagent.types import ToolRiskLevel


class RunCommandTool(BaseTool):
    name = "run_command"
    description = (
        "Execute a shell command inside the workspace root (e.g., run unit tests, linters, "
        "build scripts, or git commands). Enforces timeout and safety guardrails."
    )
    risk_level = ToolRiskLevel.EXECUTE
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "Shell command to execute.",
            },
            "timeout": {
                "type": "integer",
                "description": "Optional timeout in seconds (default: configured command_timeout).",
            },
        },
        "required": ["command"],
    }

    def __init__(self, workspace_root: Path, default_timeout: int = 60, max_output_chars: int = 8000) -> None:
        self.workspace_root = workspace_root.resolve()
        self.default_timeout = default_timeout
        self.max_output_chars = max_output_chars

    def execute(self, command: str, timeout: int = 0) -> str:
        cmd = command.strip()
        if not cmd:
            raise ValueError("`command` must be non-empty.")

        blocked_reason = CommandGuard.check_blocked(cmd)
        if blocked_reason:
            raise SecurityViolationError(blocked_reason)

        effective_timeout = max(5, min(int(timeout) if timeout > 0 else self.default_timeout, 300))

        try:
            completed = subprocess.run(
                cmd,
                shell=True,
                cwd=str(self.workspace_root),
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"Command timed out after {effective_timeout}s: {cmd}"
            ) from exc

        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
        combined = []
        if stdout.strip():
            combined.append(f"[stdout]\n{stdout.rstrip()}")
        if stderr.strip():
            combined.append(f"[stderr]\n{stderr.rstrip()}")

        output_text = "\n\n".join(combined) if combined else "(no output)"
        if len(output_text) > self.max_output_chars:
            half = self.max_output_chars // 2
            output_text = (
                output_text[:half]
                + f"\n\n... ({len(output_text) - self.max_output_chars} chars truncated) ...\n\n"
                + output_text[-half:]
            )

        return f"Exit code: {completed.returncode}\n{output_text}"

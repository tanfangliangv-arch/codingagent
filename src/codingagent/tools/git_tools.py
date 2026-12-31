"""Built-in read-only Git inspection tools for code review, debugging, and commit generation."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, List

from codingagent.tools.base import BaseTool
from codingagent.types import ToolRiskLevel


def _run_git(workspace_root: Path, args: List[str], max_chars: int = 12000) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=20,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("`git` executable not found in PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git {' '.join(args)} timed out.") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {err}")

    output = proc.stdout.rstrip()
    if not output:
        return "(clean / empty git output)"
    if len(output) > max_chars:
        return output[:max_chars] + f"\n... (truncated, total {len(output)} chars)"
    return output


class GitStatusTool(BaseTool):
    name = "git_status"
    description = "Show current git branch and working tree status (modified, staged, untracked files)."
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {"type": "object", "properties": {}}

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()

    def execute(self) -> str:
        return _run_git(self.workspace_root, ["status", "--short", "--branch"])


class GitDiffTool(BaseTool):
    name = "git_diff"
    description = (
        "Inspect git diff of working tree changes, staged changes, or a commit/branch target."
    )
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "staged": {
                "type": "boolean",
                "description": "If true, inspect staged (`--cached`) diff (default: false).",
            },
            "target": {
                "type": "string",
                "description": "Optional git ref/range (e.g. 'HEAD~1..HEAD' or 'main...HEAD').",
            },
            "path": {
                "type": "string",
                "description": "Optional file path filter.",
            },
        },
    }

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()

    def execute(self, staged: bool = False, target: str = "", path: str = "") -> str:
        args = ["diff"]
        if staged:
            args.append("--cached")
        if target.strip():
            args.append(target.strip())
        if path.strip():
            args.extend(["--", path.strip()])
        return _run_git(self.workspace_root, args)


class GitLogTool(BaseTool):
    name = "git_log"
    description = "Inspect recent git commit history (hash, author, date, subject)."
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "Number of recent commits to show (default: 10, max: 50).",
            },
        },
    }

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()

    def execute(self, limit: int = 10) -> str:
        n = max(1, min(int(limit), 50))
        return _run_git(
            self.workspace_root,
            ["log", f"-n{n}", "--pretty=format:%h | %ad | %an | %s", "--date=short"],
        )

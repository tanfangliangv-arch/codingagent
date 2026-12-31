"""Default developer toolset registration."""

from __future__ import annotations

from pathlib import Path

from codingagent.memory import StateStore
from codingagent.tools.base import BaseTool, FunctionTool, ToolRegistry, tool
from codingagent.tools.filesystem import (
    EditFileTool,
    ListFilesTool,
    ReadFileTool,
    SearchCodeTool,
    WriteFileTool,
)
from codingagent.tools.git_tools import GitDiffTool, GitLogTool, GitStatusTool
from codingagent.tools.memory_tools import SaveMemoryTool, SearchMemoryTool
from codingagent.tools.repo_map import RepoMapTool, generate_repo_map
from codingagent.tools.safety import (
    ApprovalCallback,
    ApprovalPolicy,
    CommandGuard,
    PathGuard,
    SecurityViolationError,
)
from codingagent.tools.shell import RunCommandTool
from codingagent.tools.undo import FileSnapshotJournal


def build_default_registry(
    workspace_root: Path,
    journal: FileSnapshotJournal,
    store: StateStore,
    command_timeout: int = 60,
) -> ToolRegistry:
    """Create a ToolRegistry populated with all built-in developer productivity tools."""
    path_guard = PathGuard(workspace_root)
    registry = ToolRegistry()

    # Filesystem & code intelligence
    registry.register(ListFilesTool(path_guard))
    registry.register(ReadFileTool(path_guard))
    registry.register(SearchCodeTool(path_guard))
    registry.register(RepoMapTool(path_guard))
    registry.register(WriteFileTool(path_guard, journal))
    registry.register(EditFileTool(path_guard, journal))

    # Execution & Git
    registry.register(RunCommandTool(workspace_root, default_timeout=command_timeout))
    registry.register(GitStatusTool(workspace_root))
    registry.register(GitDiffTool(workspace_root))
    registry.register(GitLogTool(workspace_root))

    # Persistent project memory
    registry.register(SaveMemoryTool(store))
    registry.register(SearchMemoryTool(store))

    return registry


__all__ = [
    "ApprovalCallback",
    "ApprovalPolicy",
    "BaseTool",
    "CommandGuard",
    "FileSnapshotJournal",
    "FunctionTool",
    "PathGuard",
    "SecurityViolationError",
    "ToolRegistry",
    "build_default_registry",
    "generate_repo_map",
    "tool",
]

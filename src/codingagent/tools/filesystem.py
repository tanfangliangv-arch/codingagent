"""Core filesystem tools: list_files, read_file, write_file, edit_file, search_code."""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Set

from codingagent.tools.base import BaseTool
from codingagent.tools.safety import PathGuard
from codingagent.tools.undo import FileSnapshotJournal
from codingagent.types import ToolRiskLevel

DEFAULT_IGNORE_DIRS: Set[str] = {
    ".git",
    ".codingagent",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".idea",
    ".vscode",
}

BINARY_EXTENSIONS: Set[str] = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".whl",
    ".pyc", ".pyo", ".so", ".dylib", ".dll", ".exe", ".bin", ".db", ".sqlite",
}


def is_probably_binary(path: Path) -> bool:
    if path.suffix.lower() in BINARY_EXTENSIONS:
        return True
    try:
        with path.open("rb") as fh:
            chunk = fh.read(1024)
        return b"\x00" in chunk
    except OSError:
        return True


class ListFilesTool(BaseTool):
    name = "list_files"
    description = (
        "List files and directories inside the workspace as a compact tree, "
        "automatically skipping noisy folders like .git, node_modules, and __pycache__."
    )
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative directory path inside workspace (default: '.').",
            },
            "max_depth": {
                "type": "integer",
                "description": "Maximum directory traversal depth (default: 3, max: 6).",
            },
            "max_entries": {
                "type": "integer",
                "description": "Maximum entries to display (default: 150).",
            },
        },
    }

    def __init__(self, path_guard: PathGuard) -> None:
        self.path_guard = path_guard

    def execute(
        self, path: str = ".", max_depth: int = 3, max_entries: int = 150
    ) -> str:
        target = self.path_guard.resolve_safe_path(path)
        if not target.exists():
            raise ValueError(f"Directory does not exist: {path}")
        if not target.is_dir():
            raise ValueError(f"Path is not a directory: {path}")

        depth_limit = max(1, min(int(max_depth), 6))
        entry_limit = max(10, min(int(max_entries), 500))

        lines: List[str] = [f"{self.path_guard.relative_display(target)}/"]
        count = 0
        truncated = False

        def walk(current: Path, depth: int, prefix: str) -> None:
            nonlocal count, truncated
            if depth > depth_limit or truncated:
                return
            try:
                entries = sorted(
                    current.iterdir(),
                    key=lambda p: (not p.is_dir(), p.name.lower()),
                )
            except PermissionError:
                return

            filtered = [
                e for e in entries
                if not (e.is_dir() and e.name in DEFAULT_IGNORE_DIRS)
            ]

            for idx, entry in enumerate(filtered):
                if count >= entry_limit:
                    truncated = True
                    return
                is_last = idx == len(filtered) - 1
                connector = "└── " if is_last else "├── "
                suffix = "/" if entry.is_dir() else ""
                lines.append(f"{prefix}{connector}{entry.name}{suffix}")
                count += 1
                if entry.is_dir():
                    next_prefix = prefix + ("    " if is_last else "│   ")
                    walk(entry, depth + 1, next_prefix)

        walk(target, 1, "")
        if truncated:
            lines.append(f"... (output truncated at {entry_limit} entries)")
        return "\n".join(lines)


class ReadFileTool(BaseTool):
    name = "read_file"
    description = (
        "Read the contents of a text file inside the workspace with 1-indexed line numbers. "
        "Supports optional start_line and end_line slicing for large files."
    )
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the file inside workspace.",
            },
            "start_line": {
                "type": "integer",
                "description": "1-indexed start line (inclusive, default: 1).",
            },
            "end_line": {
                "type": "integer",
                "description": "1-indexed end line (inclusive, default: start_line + 199).",
            },
        },
        "required": ["path"],
    }

    def __init__(self, path_guard: PathGuard) -> None:
        self.path_guard = path_guard

    def execute(
        self, path: str, start_line: int = 1, end_line: int = 0
    ) -> str:
        target = self.path_guard.resolve_safe_path(path)
        if not target.exists():
            raise ValueError(f"File not found: {path}")
        if not target.is_file():
            raise ValueError(f"Path is not a file: {path}")
        if is_probably_binary(target):
            raise ValueError(f"Refusing to read binary file: {path}")

        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        total_lines = len(lines)
        start = max(1, int(start_line))
        end = total_lines if end_line <= 0 else min(total_lines, int(end_line))

        # Cap single read to 250 lines to protect context window
        if end - start + 1 > 250:
            end = start + 249

        header = f"File: {self.path_guard.relative_display(target)} (lines {start}-{end} of {total_lines})"
        numbered = [f"{idx:4d} | {lines[idx - 1]}" for idx in range(start, end + 1)]
        footer = ""
        if end < total_lines:
            footer = f"\n... ({total_lines - end} more lines; call read_file with start_line={end + 1} to continue)"
        return header + "\n" + "\n".join(numbered) + footer


class WriteFileTool(BaseTool):
    name = "write_file"
    description = (
        "Create a new file or completely overwrite an existing file inside the workspace. "
        "Records a rollback snapshot and returns a unified diff."
    )
    risk_level = ToolRiskLevel.WRITE
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path of the file to write.",
            },
            "content": {
                "type": "string",
                "description": "Full text content to write into the file.",
            },
        },
        "required": ["path", "content"],
    }

    def __init__(self, path_guard: PathGuard, journal: FileSnapshotJournal) -> None:
        self.path_guard = path_guard
        self.journal = journal

    def execute(self, path: str, content: str) -> str:
        target = self.path_guard.resolve_safe_path(path)
        rel = self.path_guard.relative_display(target)
        existed = target.exists()
        before = target.read_text(encoding="utf-8", errors="replace") if existed else None

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

        rec = self.journal.record_change(
            path=target,
            rel_path=rel,
            existed_before=existed,
            before_content=before,
            after_content=content,
        )
        action = "Updated" if existed else "Created"
        return f"{action} {rel} ({len(content.splitlines())} lines).\n\n{rec.diff}"


class EditFileTool(BaseTool):
    name = "edit_file"
    description = (
        "Perform a precise search-and-replace edit on an existing workspace file. "
        "Prefer this over write_file for targeted code changes. Records a rollback snapshot."
    )
    risk_level = ToolRiskLevel.WRITE
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the existing file.",
            },
            "old_text": {
                "type": "string",
                "description": "Exact existing text snippet to replace (must match uniquely unless replace_all=true).",
            },
            "new_text": {
                "type": "string",
                "description": "Replacement text snippet.",
            },
            "replace_all": {
                "type": "boolean",
                "description": "Whether to replace all occurrences of old_text (default: false).",
            },
        },
        "required": ["path", "old_text", "new_text"],
    }

    def __init__(self, path_guard: PathGuard, journal: FileSnapshotJournal) -> None:
        self.path_guard = path_guard
        self.journal = journal

    def execute(
        self, path: str, old_text: str, new_text: str, replace_all: bool = False
    ) -> str:
        target = self.path_guard.resolve_safe_path(path)
        rel = self.path_guard.relative_display(target)
        if not target.is_file():
            raise ValueError(f"File does not exist: {path}")
        if not old_text:
            raise ValueError("`old_text` must be non-empty.")

        before = target.read_text(encoding="utf-8", errors="replace")
        occurrences = before.count(old_text)
        if occurrences == 0:
            raise ValueError(
                f"Could not find `old_text` in {rel}. Read the file first to verify exact whitespace and content."
            )
        if occurrences > 1 and not replace_all:
            raise ValueError(
                f"`old_text` matched {occurrences} times in {rel}. "
                "Provide more surrounding context lines to make it unique, or set replace_all=true."
            )

        after = before.replace(old_text, new_text) if replace_all else before.replace(old_text, new_text, 1)
        target.write_text(after, encoding="utf-8")

        rec = self.journal.record_change(
            path=target,
            rel_path=rel,
            existed_before=True,
            before_content=before,
            after_content=after,
        )
        return f"Edited {rel} ({occurrences if replace_all else 1} replacement(s)).\n\n{rec.diff}"


class SearchCodeTool(BaseTool):
    name = "search_code"
    description = (
        "Search workspace source files using a plain substring or regular expression. "
        "Returns matching file paths, line numbers, and line content."
    )
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query (regex supported).",
            },
            "file_glob": {
                "type": "string",
                "description": "Optional filename glob filter, e.g. '*.py' or '*.ts'.",
            },
            "case_sensitive": {
                "type": "boolean",
                "description": "Case-sensitive search (default: false).",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of matches to return (default: 40).",
            },
        },
        "required": ["query"],
    }

    def __init__(self, path_guard: PathGuard) -> None:
        self.path_guard = path_guard

    def execute(
        self,
        query: str,
        file_glob: str = "*",
        case_sensitive: bool = False,
        max_results: int = 40,
    ) -> str:
        if not query.strip():
            raise ValueError("`query` must be non-empty.")

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(query, flags)
        except re.error:
            pattern = re.compile(re.escape(query), flags)

        limit = max(1, min(int(max_results), 200))
        matches: List[str] = []
        root = self.path_guard.workspace_root

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in DEFAULT_IGNORE_DIRS)
            for fname in sorted(filenames):
                if file_glob and file_glob != "*" and not fnmatch.fnmatch(fname, file_glob):
                    continue
                fpath = Path(dirpath) / fname
                if is_probably_binary(fpath):
                    continue
                try:
                    text = fpath.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue

                rel = self.path_guard.relative_display(fpath)
                for line_no, line in enumerate(text.splitlines(), start=1):
                    if pattern.search(line):
                        matches.append(f"{rel}:{line_no}: {line.strip()[:180]}")
                        if len(matches) >= limit:
                            matches.append(f"... (truncated at {limit} matches)")
                            return "\n".join(matches)

        if not matches:
            return f"No matches found for '{query}' (glob='{file_glob}')."
        return "\n".join(matches)

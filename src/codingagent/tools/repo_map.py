"""AST & multi-language Codebase Skeleton Mapper (RepoMap).

Extracts high-signal symbols (classes, methods, functions, interfaces) so the LLM
understands project architecture in a fraction of the token budget.
"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from typing import Any, Dict, List

from codingagent.tools.base import BaseTool
from codingagent.tools.filesystem import DEFAULT_IGNORE_DIRS
from codingagent.tools.safety import PathGuard
from codingagent.types import ToolRiskLevel

# Lightweight regex extractors for non-Python source files
GENERIC_SYMBOL_PATTERNS: Dict[str, List[re.Pattern[str]]] = {
    ".js": [
        re.compile(r"^\s*(?:export\s+)?(?:default\s+)?class\s+([A-Za-z0-9_]+)"),
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z0-9_]+\s*\([^)]*\))"),
    ],
    ".ts": [
        re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z0-9_]+)"),
        re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z0-9_]+)"),
        re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z0-9_]+)\s*="),
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z0-9_]+\s*\([^)]*\))"),
    ],
    ".tsx": [
        re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z0-9_]+)"),
        re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z0-9_]+)"),
        re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z0-9_]+\s*\([^)]*\))"),
    ],
    ".go": [
        re.compile(r"^\s*type\s+([A-Za-z0-9_]+\s+(?:struct|interface))"),
        re.compile(r"^\s*func\s+(\([^)]+\)\s+)?([A-Za-z0-9_]+\s*\([^)]*\))"),
    ],
    ".rs": [
        re.compile(r"^\s*(?:pub\s+)?(?:struct|enum|trait)\s+([A-Za-z0-9_]+)"),
        re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z0-9_]+\s*\([^)]*\))"),
    ],
    ".java": [
        re.compile(r"^\s*(?:public|protected|private)?\s*(?:abstract\s+)?(?:class|interface|enum|record)\s+([A-Za-z0-9_]+)"),
    ],
}


def _extract_python_symbols(path: Path) -> List[str]:
    """Use Python's built-in AST to accurately list classes, methods, and functions."""
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(path))
    except (OSError, SyntaxError):
        return []

    symbols: List[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(f"class {node.name} (L{node.lineno})")
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in item.args.args if a.arg != "self"]
                    prefix = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
                    symbols.append(f"  {prefix} {item.name}({', '.join(args[:5])}) (L{item.lineno})")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            symbols.append(f"{prefix} {node.name}({', '.join(args[:6])}) (L{node.lineno})")
    return symbols


def _extract_generic_symbols(path: Path) -> List[str]:
    patterns = GENERIC_SYMBOL_PATTERNS.get(path.suffix.lower())
    if not patterns:
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    symbols: List[str] = []
    for idx, line in enumerate(lines, start=1):
        for pat in patterns:
            m = pat.match(line)
            if m:
                matched = " ".join(g for g in m.groups() if g).strip()
                if matched:
                    symbols.append(f"{matched} (L{idx})")
                break
    return symbols


def generate_repo_map(workspace_root: Path, sub_path: str = ".", max_files: int = 40) -> str:
    """Build a compact architectural symbol map of the repository."""
    guard = PathGuard(workspace_root)
    target = guard.resolve_safe_path(sub_path)
    if not target.exists():
        raise ValueError(f"Path not found: {sub_path}")

    supported_exts = {".py"} | set(GENERIC_SYMBOL_PATTERNS.keys())
    sections: List[str] = []
    file_count = 0

    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = sorted(d for d in dirnames if d not in DEFAULT_IGNORE_DIRS)
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in supported_exts:
                continue
            symbols = (
                _extract_python_symbols(fpath)
                if fpath.suffix.lower() == ".py"
                else _extract_generic_symbols(fpath)
            )
            if not symbols:
                continue
            rel = guard.relative_display(fpath)
            sections.append(f"## {rel}\n" + "\n".join(f"  {s}" for s in symbols[:40]))
            file_count += 1
            if file_count >= max_files:
                sections.append(f"... (repo map capped at {max_files} source files)")
                return "\n\n".join(sections)

    if not sections:
        return "No indexed source symbols found in workspace."
    return "\n\n".join(sections)


class RepoMapTool(BaseTool):
    name = "get_repo_map"
    description = (
        "Generate a high-level AST/symbol skeleton map of the codebase (classes, functions, "
        "interfaces, and line numbers) to rapidly understand project architecture."
    )
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Optional subdirectory to map (default: '.').",
            },
            "max_files": {
                "type": "integer",
                "description": "Maximum number of source files to include (default: 40).",
            },
        },
    }

    def __init__(self, path_guard: PathGuard) -> None:
        self.path_guard = path_guard

    def execute(self, path: str = ".", max_files: int = 40) -> str:
        return generate_repo_map(
            self.path_guard.workspace_root,
            sub_path=path,
            max_files=max(1, min(int(max_files), 100)),
        )

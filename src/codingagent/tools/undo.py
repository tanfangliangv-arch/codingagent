"""Transactional file snapshot journal supporting `/undo` and unified diff inspection."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional


@dataclass
class FileChangeRecord:
    """Snapshot recorded before a file is created or modified by the agent."""

    path: Path
    rel_path: str
    existed_before: bool
    before_content: Optional[str]
    after_content: str
    diff: str
    timestamp: str


def build_unified_diff(rel_path: str, before: str, after: str, max_lines: int = 120) -> str:
    """Generate a clean unified diff string between `before` and `after`."""
    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            lineterm="",
        )
    )
    if not diff_lines:
        return "(no textual changes)"
    if len(diff_lines) > max_lines:
        omitted = len(diff_lines) - max_lines
        diff_lines = diff_lines[:max_lines] + [f"... ({omitted} diff lines truncated)"]
    return "\n".join(line.rstrip("\n") for line in diff_lines)


class FileSnapshotJournal:
    """In-session stack of file edits allowing safe rollback via `undo_last`."""

    def __init__(self) -> None:
        self._records: List[FileChangeRecord] = []

    @property
    def records(self) -> List[FileChangeRecord]:
        return list(self._records)

    def record_change(
        self,
        path: Path,
        rel_path: str,
        existed_before: bool,
        before_content: Optional[str],
        after_content: str,
    ) -> FileChangeRecord:
        diff = build_unified_diff(rel_path, before_content or "", after_content)
        rec = FileChangeRecord(
            path=path,
            rel_path=rel_path,
            existed_before=existed_before,
            before_content=before_content,
            after_content=after_content,
            diff=diff,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self._records.append(rec)
        return rec

    def undo_last(self) -> Optional[FileChangeRecord]:
        """Revert the most recent agent file mutation and return the reverted record."""
        if not self._records:
            return None

        rec = self._records.pop()
        if rec.existed_before:
            rec.path.parent.mkdir(parents=True, exist_ok=True)
            rec.path.write_text(rec.before_content or "", encoding="utf-8")
        else:
            if rec.path.exists():
                rec.path.unlink()
        return rec

    def combined_diff(self) -> str:
        """Return all recorded diffs in this session."""
        if not self._records:
            return "No file edits recorded by CodingAgent in this session."
        sections = [f"# {rec.rel_path}\n{rec.diff}" for rec in self._records]
        return "\n\n".join(sections)

"""Workspace path sandboxing, shell command guardrails, and approval policies."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from codingagent.types import ApprovalMode, ToolRiskLevel


class SecurityViolationError(PermissionError):
    """Raised when a tool call violates workspace or command safety guardrails."""


class PathGuard:
    """Ensures all file reads and writes remain strictly inside the workspace boundary."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()

    def resolve_safe_path(self, raw_path: str) -> Path:
        """Resolve `raw_path` relative to workspace and reject any traversal outside it."""
        if not raw_path or not raw_path.strip():
            return self.workspace_root

        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = self.workspace_root / candidate
        resolved = candidate.resolve()

        try:
            resolved.relative_to(self.workspace_root)
        except ValueError as exc:
            raise SecurityViolationError(
                f"Access denied: path '{raw_path}' escapes workspace root '{self.workspace_root}'."
            ) from exc

        return resolved

    def relative_display(self, path: Path) -> str:
        try:
            rel = path.resolve().relative_to(self.workspace_root)
            return "." if str(rel) == "" else rel.as_posix()
        except ValueError:
            return str(path)


class CommandGuard:
    """Static safety analyzer for shell commands before execution."""

    # Patterns that are unconditionally blocked in every mode.
    BLOCKED_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
        (re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$)"), "Recursive delete of root filesystem"),
        (re.compile(r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*\s+/(?:\s|$)"), "Recursive delete of root filesystem"),
        (re.compile(r"\bmkfs\b"), "Filesystem formatting command"),
        (re.compile(r"\bdd\s+if="), "Raw disk write via dd"),
        (re.compile(r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;\s*:"), "Fork bomb"),
        (re.compile(r"\bshutdown\b|\breboot\b|\bhalt\b"), "System power control command"),
    ]

    # Patterns that require explicit confirmation even in `auto` mode.
    HIGH_RISK_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
        (re.compile(r"\bsudo\b"), "Privilege escalation via sudo"),
        (re.compile(r"\brm\s+-[a-zA-Z]*r"), "Recursive file deletion"),
        (re.compile(r"\bgit\s+push\b.*--force|\bgit\s+push\s+-f\b"), "Force git push"),
        (re.compile(r"\bgit\s+reset\s+--hard\b"), "Hard git reset"),
        (re.compile(r"\bcurl\b.*\|\s*(sh|bash|zsh)\b|\bwget\b.*\|\s*(sh|bash|zsh)\b"), "Pipe remote script directly to shell"),
        (re.compile(r"\bchmod\s+777\b"), "Overly permissive chmod 777"),
    ]

    @classmethod
    def check_blocked(cls, command: str) -> Optional[str]:
        for pattern, reason in cls.BLOCKED_PATTERNS:
            if pattern.search(command):
                return f"Blocked dangerous command ({reason}): {command}"
        return None

    @classmethod
    def detect_high_risk(cls, command: str) -> Optional[str]:
        for pattern, reason in cls.HIGH_RISK_PATTERNS:
            if pattern.search(command):
                return reason
        return None


# Signature: (tool_name, summary, risk_note) -> approved (bool)
ApprovalCallback = Callable[[str, str, Optional[str]], bool]


class ApprovalPolicy:
    """Evaluates whether a tool call is allowed automatically, denied, or needs human confirmation."""

    def __init__(
        self,
        mode: ApprovalMode = ApprovalMode.SAFE,
        confirm_callback: Optional[ApprovalCallback] = None,
    ) -> None:
        self.mode = mode
        self.confirm_callback = confirm_callback

    def authorize(
        self,
        tool_name: str,
        risk_level: ToolRiskLevel,
        summary: str,
        risk_note: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Return `(allowed, reason)` for a pending tool execution."""
        if risk_level == ToolRiskLevel.READ:
            return True, "read-only"

        if self.mode == ApprovalMode.READONLY:
            return False, f"Tool '{tool_name}' is disabled in readonly mode."

        if self.mode == ApprovalMode.YOLO:
            return True, "yolo-auto-approved"

        if self.mode == ApprovalMode.AUTO:
            if risk_level == ToolRiskLevel.WRITE and not risk_note:
                return True, "auto-approved workspace edit"
            # Shell commands or high-risk operations still ask when interactive callback exists
            if risk_level == ToolRiskLevel.EXECUTE and not risk_note:
                return True, "auto-approved standard command"

        # SAFE mode or high-risk action in AUTO mode: ask the user if interactive callback is provided
        if self.confirm_callback is None:
            return False, (
                f"Tool '{tool_name}' requires user confirmation in '{self.mode.value}' mode, "
                "but no interactive confirmation handler is attached."
            )

        approved = self.confirm_callback(tool_name, summary, risk_note)
        if approved:
            return True, "user-approved"
        return False, f"User declined execution of '{tool_name}'."

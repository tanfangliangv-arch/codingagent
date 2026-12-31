"""Core domain data structures for CodingAgent."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ApprovalMode(str, Enum):
    """Execution permission policy for agent tool calls."""

    SAFE = "safe"          # Ask before mutating files or running shell commands
    AUTO = "auto"          # Auto-approve workspace file writes; ask before risky shell commands
    YOLO = "yolo"          # Auto-approve all non-blocked actions (ideal for CI/sandbox)
    READONLY = "readonly"  # Allow read-only inspection tools only


class ToolRiskLevel(str, Enum):
    """Risk classification for each registered tool."""

    READ = "read"      # Pure read/inspection (no side effects)
    WRITE = "write"    # Modifies workspace files or memory
    EXECUTE = "execute"  # Executes arbitrary shell commands


@dataclass
class ToolCall:
    """Represents a single structured tool invocation requested by an LLM."""

    id: str
    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "arguments": self.arguments,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ToolCall":
        return cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "")),
            arguments=dict(data.get("arguments") or {}),
        )


@dataclass
class ToolResult:
    """Structured outcome returned by executing a tool."""

    tool_call_id: str
    tool_name: str
    success: bool
    output: str
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def format_for_llm(self) -> str:
        """Render the result in a concise format suitable for model tool messages."""
        if self.success:
            return self.output if self.output else "(completed with empty output)"
        prefix = f"[ERROR] {self.error}" if self.error else "[ERROR] Tool execution failed."
        if self.output:
            return f"{prefix}\n{self.output}"
        return prefix


@dataclass
class Message:
    """Unified conversation message independent of any specific LLM vendor."""

    role: str  # "system" | "user" | "assistant" | "tool"
    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    tool_call_id: Optional[str] = None
    name: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "role": self.role,
            "content": self.content,
        }
        if self.tool_calls:
            data["tool_calls"] = [tc.to_dict() for tc in self.tool_calls]
        if self.tool_call_id is not None:
            data["tool_call_id"] = self.tool_call_id
        if self.name is not None:
            data["name"] = self.name
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Message":
        return cls(
            role=str(data["role"]),
            content=str(data.get("content") or ""),
            tool_calls=[ToolCall.from_dict(tc) for tc in data.get("tool_calls", [])],
            tool_call_id=data.get("tool_call_id"),
            name=data.get("name"),
        )


@dataclass
class TokenUsage:
    """Token consumption metrics for a single call or cumulative session."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, other: "TokenUsage") -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens


@dataclass
class LLMResponse:
    """Normalized response returned by any BaseLLMProvider implementation."""

    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = ""
    finish_reason: str = "stop"
    latency_ms: float = 0.0


@dataclass
class AgentTurnResult:
    """Final output and telemetry of one user-turn execution by CodingAgent."""

    final_answer: str
    steps_taken: int
    tool_calls_count: int
    usage: TokenUsage
    session_id: str
    stopped_reason: str = "completed"
    streamed: bool = False

"""Long-term project memory tools backed by SQLite StateStore."""

from __future__ import annotations

from typing import Any, Dict

from codingagent.memory import StateStore
from codingagent.tools.base import BaseTool
from codingagent.types import ToolRiskLevel


class SaveMemoryTool(BaseTool):
    name = "save_memory"
    description = (
        "Persist an important project convention, architectural decision, or debugging note "
        "into long-term project memory so future sessions remember it."
    )
    risk_level = ToolRiskLevel.WRITE
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Short unique identifier for this memory (e.g. 'test_command', 'code_style').",
            },
            "content": {
                "type": "string",
                "description": "Detailed note to persist.",
            },
            "tags": {
                "type": "string",
                "description": "Optional comma-separated tags (e.g. 'testing,architecture').",
            },
        },
        "required": ["key", "content"],
    }

    def __init__(self, store: StateStore) -> None:
        self.store = store

    def execute(self, key: str, content: str, tags: str = "") -> str:
        if not key.strip() or not content.strip():
            raise ValueError("Both `key` and `content` must be non-empty.")
        entry = self.store.upsert_memory(key=key, content=content, tags=tags)
        return f"Saved memory '{entry.key}' (tags='{entry.tags}')."


class SearchMemoryTool(BaseTool):
    name = "search_memory"
    description = (
        "Search long-term project memories previously saved across sessions. "
        "Pass an empty query to list recent memories."
    )
    risk_level = ToolRiskLevel.READ
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Keyword to match against memory keys, content, or tags.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum memories to return (default: 10).",
            },
        },
    }

    def __init__(self, store: StateStore) -> None:
        self.store = store

    def execute(self, query: str = "", limit: int = 10) -> str:
        entries = self.store.search_memories(query=query, limit=max(1, min(int(limit), 30)))
        if not entries:
            return "No matching project memories found."
        lines = [
            f"- [{e.key}] ({e.tags or 'general'}): {e.content}"
            for e in entries
        ]
        return "\n".join(lines)

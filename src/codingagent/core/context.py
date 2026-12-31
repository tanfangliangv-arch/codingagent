"""Context window budgeting, tool-output truncation, and atomic turn compaction."""

from __future__ import annotations

import json
from typing import List, Tuple

from codingagent.types import Message


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator handling both ASCII code and CJK text."""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii_chars = len(text) - ascii_chars
    # Roughly ~4 ASCII chars/token and ~1.5 CJK chars/token
    return max(1, int(ascii_chars / 4.0 + non_ascii_chars / 1.5))


def estimate_message_tokens(msg: Message) -> int:
    tokens = 6 + estimate_tokens(msg.content)
    for tc in msg.tool_calls:
        tokens += 8 + estimate_tokens(tc.name) + estimate_tokens(
            json.dumps(tc.arguments, ensure_ascii=False)
        )
    return tokens


def truncate_tool_output(output: str, max_chars: int = 10000) -> str:
    """Trim excessively long tool responses while preserving head and tail context."""
    if len(output) <= max_chars:
        return output
    head = int(max_chars * 0.6)
    tail = max_chars - head
    omitted = len(output) - max_chars
    return (
        output[:head]
        + f"\n\n... [{omitted} characters omitted to protect context budget] ...\n\n"
        + output[-tail:]
    )


class ContextManager:
    """Manages conversation history and compacts older turns without breaking tool-call pairs."""

    def __init__(self, max_context_tokens: int = 32000, keep_recent_groups: int = 6) -> None:
        self.max_context_tokens = max_context_tokens
        self.keep_recent_groups = max(2, keep_recent_groups)

    def total_tokens(self, messages: List[Message]) -> int:
        return sum(estimate_message_tokens(m) for m in messages)

    @staticmethod
    def _group_atomic_blocks(non_system: List[Message]) -> List[List[Message]]:
        """Group messages so an assistant tool_call and its tool outputs are never separated."""
        groups: List[List[Message]] = []
        idx = 0
        while idx < len(non_system):
            msg = non_system[idx]
            if msg.role == "assistant" and msg.tool_calls:
                block = [msg]
                idx += 1
                while idx < len(non_system) and non_system[idx].role == "tool":
                    block.append(non_system[idx])
                    idx += 1
                groups.append(block)
            else:
                groups.append([msg])
                idx += 1
        return groups

    def compact_if_needed(
        self, messages: List[Message], force: bool = False
    ) -> Tuple[List[Message], bool]:
        """Compact older history blocks into a concise digest if token budget is exceeded."""
        current_tokens = self.total_tokens(messages)
        if not force and current_tokens <= int(self.max_context_tokens * 0.85):
            return messages, False

        system_msgs = [m for m in messages if m.role == "system"]
        other_msgs = [m for m in messages if m.role != "system"]
        groups = self._group_atomic_blocks(other_msgs)

        if len(groups) <= self.keep_recent_groups:
            return messages, False

        old_groups = groups[:-self.keep_recent_groups]
        recent_groups = groups[-self.keep_recent_groups:]

        digest_lines: List[str] = [
            "[Compacted Conversation Summary — earlier turns condensed to save context tokens]"
        ]
        for block in old_groups:
            first = block[0]
            if first.role == "user":
                snippet = first.content.replace("\n", " ").strip()[:180]
                digest_lines.append(f"- User asked: {snippet}")
            elif first.role == "assistant":
                if first.tool_calls:
                    names = ", ".join(tc.name for tc in first.tool_calls)
                    digest_lines.append(f"- Assistant ran tools: {names}")
                if first.content:
                    snippet = first.content.replace("\n", " ").strip()[:180]
                    digest_lines.append(f"- Assistant replied: {snippet}")

        summary_msg = Message(role="user", content="\n".join(digest_lines))
        compacted = list(system_msgs) + [summary_msg]
        for block in recent_groups:
            compacted.extend(block)
        return compacted, True

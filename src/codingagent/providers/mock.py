"""Deterministic Mock LLM Provider for offline demo mode and automated tests."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from codingagent.providers.base import BaseLLMProvider, StreamCallback
from codingagent.types import LLMResponse, Message, TokenUsage, ToolCall


class MockProvider(BaseLLMProvider):
    """Plays scripted LLM responses or executes an offline workspace-inspection demo."""

    def __init__(
        self,
        model: str = "mock-coder-v1",
        scripted_responses: Optional[List[LLMResponse]] = None,
    ) -> None:
        super().__init__(model=model)
        self._script = list(scripted_responses) if scripted_responses is not None else None
        self._cursor = 0

    def chat(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        if self._script is not None:
            if self._cursor < len(self._script):
                resp = self._script[self._cursor]
                self._cursor += 1
                return resp
            return LLMResponse(
                content="(MockProvider script completed)",
                usage=TokenUsage(prompt_tokens=20, completion_tokens=8, total_tokens=28),
                model=self.model,
            )

        # Heuristic offline demo mode: inspect the workspace using real tools!
        tool_msgs_since_last_user: List[Message] = []
        last_user_text = ""
        for msg in reversed(messages):
            if msg.role == "user":
                last_user_text = msg.content
                break
            if msg.role == "tool":
                tool_msgs_since_last_user.append(msg)

        available_tool_names = {
            (t.get("function") or {}).get("name") for t in (tools or [])
        }

        if len(tool_msgs_since_last_user) == 0 and "list_files" in available_tool_names:
            return LLMResponse(
                content="我先扫描当前项目的目录结构和代码骨架，以便给出准确的工程分析。",
                tool_calls=[
                    ToolCall(id="mock_call_1", name="list_files", arguments={"max_depth": 3}),
                    ToolCall(id="mock_call_2", name="get_repo_map", arguments={"max_files": 20}),
                ],
                usage=TokenUsage(prompt_tokens=180, completion_tokens=45, total_tokens=225),
                model=self.model,
                finish_reason="tool_calls",
                latency_ms=12.0,
            )

        tool_outputs = "\n\n".join(
            f"### Tool `{m.name or 'unknown'}`\n{m.content[:1200]}"
            for m in reversed(tool_msgs_since_last_user)
        )
        summary = (
            "## CodingAgent 离线演示模式报告 (MockProvider)\n\n"
            f"- **你的请求**: {last_user_text[:200]}\n"
            f"- **已执行工具调用数**: {len(tool_msgs_since_last_user)}\n\n"
            "以下是 Agent 真实调用本地工作区工具后获取的实时结果摘要：\n\n"
            f"{tool_outputs}\n\n"
            "---\n"
            "提示：配置 `.env` 中的 `CODINGAGENT_PROVIDER` 和 `CODINGAGENT_API_KEY`"
            "（支持 OpenAI / DeepSeek / Qwen / Claude / Ollama）即可解锁完整 AI 编程与重构能力。"
        )
        return LLMResponse(
            content=summary,
            usage=TokenUsage(prompt_tokens=420, completion_tokens=160, total_tokens=580),
            model=self.model,
            finish_reason="stop",
            latency_ms=15.0,
        )

    def chat_stream(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        on_delta: Optional[StreamCallback] = None,
    ) -> LLMResponse:
        resp = self.chat(messages=messages, tools=tools, temperature=temperature)
        if resp.content and on_delta is not None:
            chunk_size = 24
            for i in range(0, len(resp.content), chunk_size):
                on_delta(resp.content[i : i + chunk_size])
        return resp

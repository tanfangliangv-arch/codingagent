"""Zero-dependency Anthropic Claude Messages API provider with native tool_use & SSE streaming."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, List, Optional, Tuple

from codingagent.providers.base import BaseLLMProvider, LLMProviderError, StreamCallback
from codingagent.providers.openai_compat import iter_sse_events
from codingagent.types import LLMResponse, Message, TokenUsage, ToolCall


class AnthropicProvider(BaseLLMProvider):
    """Native Anthropic Messages API adapter supporting Claude tool calling and SSE streaming."""

    API_VERSION = "2023-06-01"

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.anthropic.com",
        max_tokens: int = 4096,
        timeout: int = 120,
        max_retries: int = 2,
    ) -> None:
        super().__init__(model=model)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.max_retries = max_retries

    def _serialize_messages(
        self, messages: List[Message]
    ) -> Tuple[str, List[Dict[str, Any]]]:
        system_parts: List[str] = []
        api_messages: List[Dict[str, Any]] = []

        for msg in messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append(msg.content)
            elif msg.role == "assistant":
                blocks: List[Dict[str, Any]] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.arguments,
                        }
                    )
                if blocks:
                    api_messages.append({"role": "assistant", "content": blocks})
            elif msg.role == "tool":
                tool_block = {
                    "type": "tool_result",
                    "tool_use_id": msg.tool_call_id or "",
                    "content": msg.content,
                }
                if (
                    api_messages
                    and api_messages[-1]["role"] == "user"
                    and isinstance(api_messages[-1]["content"], list)
                    and api_messages[-1]["content"]
                    and api_messages[-1]["content"][0].get("type") == "tool_result"
                ):
                    api_messages[-1]["content"].append(tool_block)
                else:
                    api_messages.append({"role": "user", "content": [tool_block]})
            else:
                api_messages.append({"role": "user", "content": msg.content})

        return "\n\n".join(system_parts), api_messages

    def _convert_tools(self, tools: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        if not tools:
            return []
        converted: List[Dict[str, Any]] = []
        for item in tools:
            fn = item.get("function") or {}
            converted.append(
                {
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
                }
            )
        return converted

    def _parse_response(self, data: Dict[str, Any], latency_ms: float) -> LLMResponse:
        text_parts: List[str] = []
        tool_calls: List[ToolCall] = []

        for block in data.get("content") or []:
            block_type = block.get("type")
            if block_type == "text":
                text_parts.append(str(block.get("text") or ""))
            elif block_type == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=str(block.get("id") or ""),
                        name=str(block.get("name") or ""),
                        arguments=dict(block.get("input") or {}),
                    )
                )

        raw_usage = data.get("usage") or {}
        in_tok = int(raw_usage.get("input_tokens", 0))
        out_tok = int(raw_usage.get("output_tokens", 0))
        usage = TokenUsage(
            prompt_tokens=in_tok,
            completion_tokens=out_tok,
            total_tokens=in_tok + out_tok,
        )

        return LLMResponse(
            content="\n".join(part for part in text_parts if part).strip(),
            tool_calls=tool_calls,
            usage=usage,
            model=str(data.get("model") or self.model),
            finish_reason=str(data.get("stop_reason") or "end_turn"),
            latency_ms=latency_ms,
        )

    def _parse_sse_stream(
        self,
        raw_lines: Iterable[bytes],
        latency_start: float,
        on_delta: Optional[StreamCallback] = None,
    ) -> LLMResponse:
        text_parts: List[str] = []
        tool_blocks: Dict[int, Dict[str, Any]] = {}
        model_name = self.model
        stop_reason = "end_turn"
        in_tokens = 0
        out_tokens = 0

        for evt in iter_sse_events(raw_lines):
            data_str = evt["data"].strip()
            if not data_str:
                continue
            try:
                payload = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            ev_type = payload.get("type") or evt["event"]
            if ev_type == "message_start":
                msg_meta = payload.get("message") or {}
                if msg_meta.get("model"):
                    model_name = str(msg_meta["model"])
                raw_u = msg_meta.get("usage") or {}
                in_tokens = int(raw_u.get("input_tokens", in_tokens))
            elif ev_type == "content_block_start":
                idx = int(payload.get("index", 0))
                block = payload.get("content_block") or {}
                if block.get("type") == "tool_use":
                    tool_blocks[idx] = {
                        "id": str(block.get("id") or f"toolu_{idx}"),
                        "name": str(block.get("name") or ""),
                        "input_chunks": [],
                        "initial_input": block.get("input") if isinstance(block.get("input"), dict) else {},
                    }
                elif block.get("type") == "text" and block.get("text"):
                    text_chunk = str(block["text"])
                    text_parts.append(text_chunk)
                    if on_delta is not None:
                        on_delta(text_chunk)
            elif ev_type == "content_block_delta":
                idx = int(payload.get("index", 0))
                delta = payload.get("delta") or {}
                d_type = delta.get("type")
                if d_type == "text_delta" and delta.get("text"):
                    text_chunk = str(delta["text"])
                    text_parts.append(text_chunk)
                    if on_delta is not None:
                        on_delta(text_chunk)
                elif d_type == "input_json_delta" and delta.get("partial_json"):
                    slot = tool_blocks.get(idx)
                    if slot is not None:
                        slot["input_chunks"].append(str(delta["partial_json"]))
            elif ev_type == "message_delta":
                delta = payload.get("delta") or {}
                if delta.get("stop_reason"):
                    stop_reason = str(delta["stop_reason"])
                raw_u = payload.get("usage") or {}
                out_tokens = int(raw_u.get("output_tokens", out_tokens))

        tool_calls: List[ToolCall] = []
        for idx in sorted(tool_blocks.keys()):
            slot = tool_blocks[idx]
            raw_json = "".join(slot["input_chunks"]).strip()
            if raw_json:
                try:
                    parsed = json.loads(raw_json)
                    args = parsed if isinstance(parsed, dict) else {"value": parsed}
                except json.JSONDecodeError:
                    args = {"_raw_arguments": raw_json}
            else:
                args = dict(slot["initial_input"])
            tool_calls.append(ToolCall(id=slot["id"], name=slot["name"], arguments=args))

        latency_ms = (time.perf_counter() - latency_start) * 1000.0
        return LLMResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            usage=TokenUsage(
                prompt_tokens=in_tokens,
                completion_tokens=out_tokens,
                total_tokens=in_tokens + out_tokens,
            ),
            model=model_name,
            finish_reason=stop_reason,
            latency_ms=latency_ms,
        )

    def _build_payload(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]],
        temperature: float,
        stream: bool,
    ) -> Dict[str, Any]:
        system_prompt, api_messages = self._serialize_messages(messages)
        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": temperature,
            "messages": api_messages,
        }
        if stream:
            payload["stream"] = True
        if system_prompt:
            payload["system"] = system_prompt
        anthropic_tools = self._convert_tools(tools)
        if anthropic_tools:
            payload["tools"] = anthropic_tools
        return payload

    def chat(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        url = f"{self.base_url}/v1/messages"
        payload = self._build_payload(messages, tools, temperature, stream=False)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": self.API_VERSION,
        }

        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw_text = resp.read().decode("utf-8")
                latency_ms = (time.perf_counter() - start) * 1000.0
                return self._parse_response(json.loads(raw_text), latency_ms=latency_ms)
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                last_error = LLMProviderError(
                    f"Anthropic HTTP {exc.code}: {err_body[:500]}"
                )
                if exc.code in (429, 500, 502, 503, 529) and attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = LLMProviderError(f"Anthropic request failed: {exc}")
                if attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc

        raise last_error or LLMProviderError("Unknown Anthropic failure")

    def chat_stream(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        on_delta: Optional[StreamCallback] = None,
    ) -> LLMResponse:
        url = f"{self.base_url}/v1/messages"
        payload = self._build_payload(messages, tools, temperature, stream=True)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "x-api-key": self.api_key,
            "anthropic-version": self.API_VERSION,
        }

        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return self._parse_sse_stream(resp, latency_start=start, on_delta=on_delta)
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                last_error = LLMProviderError(
                    f"Anthropic streaming HTTP {exc.code}: {err_body[:500]}"
                )
                if exc.code in (429, 500, 502, 503, 529) and attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = LLMProviderError(f"Anthropic streaming request failed: {exc}")
                if attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc

        raise last_error or LLMProviderError("Unknown Anthropic streaming failure")

"""Zero-dependency OpenAI-compatible HTTP client with native tool calling, SSE streaming & retry."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, List, Optional

from codingagent.providers.base import BaseLLMProvider, LLMProviderError, StreamCallback
from codingagent.types import LLMResponse, Message, TokenUsage, ToolCall


def iter_sse_events(raw_lines: Iterable[bytes]) -> Iterable[Dict[str, str]]:
    """Parse a standard Server-Sent Events (SSE) byte stream into `{event, data}` dicts."""
    event_name = ""
    data_lines: List[str] = []

    for raw_line in raw_lines:
        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
        if line == "":
            if data_lines:
                yield {"event": event_name or "message", "data": "\n".join(data_lines)}
                event_name = ""
                data_lines = []
            continue
        if line.startswith(":"):
            # SSE comment / keep-alive heartbeat
            continue
        if line.startswith("event:"):
            event_name = line[len("event:"):].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].lstrip(" "))

    if data_lines:
        yield {"event": event_name or "message", "data": "\n".join(data_lines)}


class OpenAICompatibleProvider(BaseLLMProvider):
    """Supports OpenAI, DeepSeek, Qwen, OpenRouter, Ollama, vLLM, and any OpenAI-compatible endpoint."""

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: int = 120,
        max_retries: int = 2,
    ) -> None:
        super().__init__(model=model)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    def _serialize_messages(self, messages: List[Message]) -> List[Dict[str, Any]]:
        serialized: List[Dict[str, Any]] = []
        for msg in messages:
            if msg.role == "tool":
                serialized.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id or "",
                        "content": msg.content,
                    }
                )
            elif msg.role == "assistant" and msg.tool_calls:
                serialized.append(
                    {
                        "role": "assistant",
                        "content": msg.content or None,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                                },
                            }
                            for tc in msg.tool_calls
                        ],
                    }
                )
            else:
                serialized.append({"role": msg.role, "content": msg.content})
        return serialized

    @staticmethod
    def _parse_tool_arguments(raw_args: Any) -> Dict[str, Any]:
        if isinstance(raw_args, dict):
            return raw_args
        if isinstance(raw_args, str):
            text = raw_args.strip()
            if not text:
                return {}
            try:
                parsed = json.loads(text)
                return parsed if isinstance(parsed, dict) else {"value": parsed}
            except json.JSONDecodeError:
                return {"_raw_arguments": raw_args}
        return {}

    def _parse_response(self, data: Dict[str, Any], latency_ms: float) -> LLMResponse:
        choices = data.get("choices") or []
        if not choices:
            raise LLMProviderError(f"Empty choices returned by provider: {data}")

        choice = choices[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
        raw_tool_calls = message.get("tool_calls") or []

        tool_calls: List[ToolCall] = []
        for idx, raw_tc in enumerate(raw_tool_calls):
            fn = raw_tc.get("function") or {}
            tool_calls.append(
                ToolCall(
                    id=str(raw_tc.get("id") or f"call_{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=self._parse_tool_arguments(fn.get("arguments", "{}")),
                )
            )

        raw_usage = data.get("usage") or {}
        usage = TokenUsage(
            prompt_tokens=int(raw_usage.get("prompt_tokens", 0)),
            completion_tokens=int(raw_usage.get("completion_tokens", 0)),
            total_tokens=int(raw_usage.get("total_tokens", 0)),
        )

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            usage=usage,
            model=str(data.get("model") or self.model),
            finish_reason=str(choice.get("finish_reason") or "stop"),
            latency_ms=latency_ms,
        )

    def _parse_sse_stream(
        self,
        raw_lines: Iterable[bytes],
        latency_start: float,
        on_delta: Optional[StreamCallback] = None,
    ) -> LLMResponse:
        content_parts: List[str] = []
        tool_call_acc: Dict[int, Dict[str, Any]] = {}
        usage = TokenUsage()
        model_name = self.model
        finish_reason = "stop"

        for evt in iter_sse_events(raw_lines):
            data_str = evt["data"].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            if chunk.get("model"):
                model_name = str(chunk["model"])

            raw_usage = chunk.get("usage")
            if isinstance(raw_usage, dict) and raw_usage:
                usage = TokenUsage(
                    prompt_tokens=int(raw_usage.get("prompt_tokens", 0)),
                    completion_tokens=int(raw_usage.get("completion_tokens", 0)),
                    total_tokens=int(raw_usage.get("total_tokens", 0)),
                )

            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            if choice.get("finish_reason"):
                finish_reason = str(choice["finish_reason"])

            delta = choice.get("delta") or {}
            delta_text = delta.get("content")
            if delta_text:
                text_str = str(delta_text)
                content_parts.append(text_str)
                if on_delta is not None:
                    on_delta(text_str)

            for raw_tc in delta.get("tool_calls") or []:
                tc_idx = int(raw_tc.get("index", 0))
                slot = tool_call_acc.setdefault(
                    tc_idx, {"id": f"call_{tc_idx}", "name": "", "arguments": []}
                )
                if raw_tc.get("id"):
                    slot["id"] = str(raw_tc["id"])
                fn = raw_tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += str(fn["name"])
                if fn.get("arguments"):
                    slot["arguments"].append(str(fn["arguments"]))

        tool_calls: List[ToolCall] = []
        for idx in sorted(tool_call_acc.keys()):
            slot = tool_call_acc[idx]
            joined_args = "".join(slot["arguments"])
            tool_calls.append(
                ToolCall(
                    id=slot["id"],
                    name=slot["name"],
                    arguments=self._parse_tool_arguments(joined_args),
                )
            )

        latency_ms = (time.perf_counter() - latency_start) * 1000.0
        return LLMResponse(
            content="".join(content_parts),
            tool_calls=tool_calls,
            usage=usage,
            model=model_name,
            finish_reason=finish_reason,
            latency_ms=latency_ms,
        )

    def _build_headers(self, accept_sse: bool = False) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if accept_sse else "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def chat(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        url = f"{self.base_url}/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": self._serialize_messages(messages),
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = self._build_headers(accept_sse=False)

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
                    f"HTTP {exc.code} from {self.base_url}: {err_body[:500]}"
                )
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = LLMProviderError(f"Request failed ({url}): {exc}")
                if attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc

        raise last_error or LLMProviderError("Unknown provider failure")

    def chat_stream(
        self,
        messages: List[Message],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        on_delta: Optional[StreamCallback] = None,
    ) -> LLMResponse:
        url = f"{self.base_url}/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": self._serialize_messages(messages),
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = self._build_headers(accept_sse=True)
        last_error: Optional[Exception] = None
        include_stream_options = True

        for attempt in range(self.max_retries + 1):
            if not include_stream_options:
                payload.pop("stream_options", None)
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            start = time.perf_counter()
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    content_type = (resp.headers.get("Content-Type") or "").lower()
                    if "application/json" in content_type and "text/event-stream" not in content_type:
                        raw_text = resp.read().decode("utf-8")
                        latency_ms = (time.perf_counter() - start) * 1000.0
                        parsed = self._parse_response(json.loads(raw_text), latency_ms=latency_ms)
                        if parsed.content and on_delta is not None:
                            on_delta(parsed.content)
                        return parsed
                    return self._parse_sse_stream(resp, latency_start=start, on_delta=on_delta)
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                # Some compatible gateways reject `stream_options`; retry once without it
                if exc.code == 400 and include_stream_options and "stream_options" in err_body:
                    include_stream_options = False
                    continue
                last_error = LLMProviderError(
                    f"HTTP {exc.code} from {self.base_url}: {err_body[:500]}"
                )
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = LLMProviderError(f"Streaming request failed ({url}): {exc}")
                if attempt < self.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc

        raise last_error or LLMProviderError("Unknown streaming provider failure")

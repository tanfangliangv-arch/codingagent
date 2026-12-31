"""Tests for SSE streaming parsers (OpenAI & Anthropic) and CodingAgent streaming callbacks."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from typing import List

from codingagent.config import AgentConfig
from codingagent.core import AgentCallbacks, CodingAgent
from codingagent.providers import (
    AnthropicProvider,
    MockProvider,
    OpenAICompatibleProvider,
    iter_sse_events,
)
from codingagent.types import LLMResponse, TokenUsage


class TestSSEStreaming(unittest.TestCase):
    def test_iter_sse_events_handles_comments_and_multiline(self) -> None:
        raw = [
            b": keep-alive\n",
            b"event: custom\n",
            b"data: line1\n",
            b"data: line2\n",
            b"\n",
            b"data: [DONE]\n",
            b"\n",
        ]
        events = list(iter_sse_events(raw))
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["event"], "custom")
        self.assertEqual(events[0]["data"], "line1\nline2")
        self.assertEqual(events[1]["data"], "[DONE]")

    def test_openai_sse_stream_parses_text_tool_calls_and_usage(self) -> None:
        provider = OpenAICompatibleProvider(model="gpt-4o", api_key="test")
        raw_stream = [
            b'data: {"model":"gpt-4o","choices":[{"delta":{"content":"Checking "},"finish_reason":null}]}\n',
            b"\n",
            b'data: {"choices":[{"delta":{"content":"code..."},"finish_reason":null}]}\n',
            b"\n",
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_99","function":{"name":"read_file","arguments":"{\\"path\\":"}}]},"finish_reason":null}]}\n',
            b"\n",
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"app.py\\"}"}}]},"finish_reason":"tool_calls"}]}\n',
            b"\n",
            b'data: {"choices":[],"usage":{"prompt_tokens":110,"completion_tokens":25,"total_tokens":135}}\n',
            b"\n",
            b"data: [DONE]\n",
            b"\n",
        ]

        chunks: List[str] = []
        resp = provider._parse_sse_stream(raw_stream, latency_start=time.perf_counter(), on_delta=chunks.append)

        self.assertEqual("".join(chunks), "Checking code...")
        self.assertEqual(resp.content, "Checking code...")
        self.assertEqual(len(resp.tool_calls), 1)
        self.assertEqual(resp.tool_calls[0].id, "call_99")
        self.assertEqual(resp.tool_calls[0].name, "read_file")
        self.assertEqual(resp.tool_calls[0].arguments, {"path": "app.py"})
        self.assertEqual(resp.usage.total_tokens, 135)
        self.assertEqual(resp.finish_reason, "tool_calls")

    def test_anthropic_sse_stream_parses_text_and_tool_use(self) -> None:
        provider = AnthropicProvider(model="claude-sonnet-4-20250514", api_key="test")
        raw_stream = [
            b'event: message_start\n',
            b'data: {"type":"message_start","message":{"model":"claude-sonnet-4-20250514","usage":{"input_tokens":80}}}\n',
            b"\n",
            b'event: content_block_start\n',
            b'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n',
            b"\n",
            b'event: content_block_delta\n',
            b'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Let me "}}\n',
            b"\n",
            b'event: content_block_delta\n',
            b'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"inspect."}}\n',
            b"\n",
            b'event: content_block_start\n',
            b'data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"toolu_1","name":"git_status","input":{}}}\n',
            b"\n",
            b'event: content_block_delta\n',
            b'data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\\"staged\\": true}"}}\n',
            b"\n",
            b'event: message_delta\n',
            b'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":32}}\n',
            b"\n",
        ]

        chunks: List[str] = []
        resp = provider._parse_sse_stream(raw_stream, latency_start=time.perf_counter(), on_delta=chunks.append)

        self.assertEqual("".join(chunks), "Let me inspect.")
        self.assertEqual(resp.content, "Let me inspect.")
        self.assertEqual(len(resp.tool_calls), 1)
        self.assertEqual(resp.tool_calls[0].id, "toolu_1")
        self.assertEqual(resp.tool_calls[0].name, "git_status")
        self.assertEqual(resp.tool_calls[0].arguments, {"staged": True})
        self.assertEqual(resp.usage.prompt_tokens, 80)
        self.assertEqual(resp.usage.completion_tokens, 32)
        self.assertEqual(resp.usage.total_tokens, 112)

    def test_codingagent_emits_streaming_callbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cfg = AgentConfig.from_env(workspace=ws, provider="mock", stream=True)
            provider = MockProvider(
                scripted_responses=[
                    LLMResponse(
                        content="Streaming answer from CodingAgent!",
                        usage=TokenUsage(prompt_tokens=30, completion_tokens=10, total_tokens=40),
                    )
                ]
            )

            events: List[str] = []
            chunks: List[str] = []
            callbacks = AgentCallbacks(
                on_stream_start=lambda: events.append("start"),
                on_stream_delta=chunks.append,
                on_stream_end=lambda has_tc: events.append(f"end:{has_tc}"),
            )

            with CodingAgent(config=cfg, provider=provider, callbacks=callbacks, enable_mcp=False) as agent:
                result = agent.run("Say hello")

            self.assertTrue(result.streamed)
            self.assertEqual(events, ["start", "end:False"])
            self.assertEqual("".join(chunks), "Streaming answer from CodingAgent!")
            self.assertEqual(result.final_answer, "Streaming answer from CodingAgent!")


if __name__ == "__main__":
    unittest.main()

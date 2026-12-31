"""Integration tests for CodingAgent ReAct loop, context compaction, tracing, and CLI."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from codingagent.cli import main as cli_main
from codingagent.config import AgentConfig
from codingagent.core import ContextManager, CodingAgent
from codingagent.providers import MockProvider
from codingagent.types import LLMResponse, Message, TokenUsage, ToolCall


class TestAgentLoopAndCLI(unittest.TestCase):
    def test_end_to_end_react_bugfix_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target_file = ws / "math_utils.py"
            target_file.write_text("def multiply(a, b):\n    return a + b\n", encoding="utf-8")

            script = [
                LLMResponse(
                    content="Let me inspect `math_utils.py` first.",
                    tool_calls=[
                        ToolCall(id="c1", name="read_file", arguments={"path": "math_utils.py"})
                    ],
                    usage=TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
                ),
                LLMResponse(
                    content="Found a bug: `multiply` adds instead of multiplying. Fixing now.",
                    tool_calls=[
                        ToolCall(
                            id="c2",
                            name="edit_file",
                            arguments={
                                "path": "math_utils.py",
                                "old_text": "return a + b",
                                "new_text": "return a * b",
                            },
                        )
                    ],
                    usage=TokenUsage(prompt_tokens=150, completion_tokens=30, total_tokens=180),
                ),
                LLMResponse(
                    content="Fixed `multiply` in `math_utils.py` to return `a * b`.",
                    usage=TokenUsage(prompt_tokens=180, completion_tokens=25, total_tokens=205),
                ),
            ]

            cfg = AgentConfig.from_env(workspace=ws, provider="mock", approval_mode="auto")
            agent = CodingAgent(config=cfg, provider=MockProvider(scripted_responses=script))
            result = agent.run("Fix the bug in math_utils.py")

            self.assertEqual(result.stopped_reason, "completed")
            self.assertEqual(result.steps_taken, 3)
            self.assertEqual(result.tool_calls_count, 2)
            self.assertEqual(result.usage.total_tokens, 505)
            self.assertIn("return a * b", target_file.read_text(encoding="utf-8"))

            # Verify structured JSONL trace file was written
            trace_file = agent.tracer.trace_file
            self.assertIsNotNone(trace_file)
            assert trace_file is not None
            self.assertTrue(trace_file.is_file())
            events = [json.loads(line)["event"] for line in trace_file.read_text(encoding="utf-8").splitlines()]
            self.assertIn("user_turn_start", events)
            self.assertIn("tool_execution", events)
            self.assertIn("user_turn_end", events)

            # Verify rollback via agent journal
            agent.journal.undo_last()
            self.assertIn("return a + b", target_file.read_text(encoding="utf-8"))

    def test_loop_detection_prevents_infinite_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            repeated_call = LLMResponse(
                content="Trying again",
                tool_calls=[ToolCall(id="dup", name="read_file", arguments={"path": "missing.py"})],
                usage=TokenUsage(prompt_tokens=50, completion_tokens=10, total_tokens=60),
            )
            cfg = AgentConfig.from_env(workspace=ws, provider="mock", approval_mode="auto", max_steps=10)
            agent = CodingAgent(
                config=cfg,
                provider=MockProvider(scripted_responses=[repeated_call] * 6),
            )
            result = agent.run("Read missing.py")
            self.assertEqual(result.stopped_reason, "loop_detected")
            self.assertEqual(result.steps_taken, 3)

    def test_context_compaction_preserves_tool_call_pairs(self) -> None:
        cm = ContextManager(max_context_tokens=500, keep_recent_groups=2)
        messages = [Message(role="system", content="System prompt")]
        for i in range(6):
            messages.append(Message(role="user", content=f"Task {i} " + ("x" * 200)))
            messages.append(
                Message(
                    role="assistant",
                    content="",
                    tool_calls=[ToolCall(id=f"tc_{i}", name="list_files", arguments={})],
                )
            )
            messages.append(Message(role="tool", content="file.py " * 40, tool_call_id=f"tc_{i}", name="list_files"))
            messages.append(Message(role="assistant", content=f"Done {i}"))

        compacted, did_compact = cm.compact_if_needed(messages)
        self.assertTrue(did_compact)
        self.assertEqual(compacted[0].role, "system")
        self.assertIn("Compacted Conversation Summary", compacted[1].content)

        # Ensure every `tool` message immediately follows an assistant tool_call (or another tool)
        for idx, msg in enumerate(compacted):
            if msg.role == "tool":
                prev = compacted[idx - 1]
                self.assertTrue(
                    (prev.role == "assistant" and bool(prev.tool_calls)) or prev.role == "tool",
                    f"Orphaned tool message at index {idx}",
                )

    def test_cli_map_and_demo_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "hello.py").write_text("def greet(name):\n    return f'hi {name}'\n", encoding="utf-8")

            rc_map = cli_main(["--workspace", str(ws), "map"])
            self.assertEqual(rc_map, 0)

            rc_demo = cli_main(["--workspace", str(ws), "demo"])
            self.assertEqual(rc_demo, 0)


if __name__ == "__main__":
    unittest.main()

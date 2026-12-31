"""Tests for CodingAgent Web Studio (WebSessionManager, ApprovalGate, SSE stream, config, diff/undo)."""

from __future__ import annotations

import queue
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List

from codingagent.config import AgentConfig
from codingagent.providers import MockProvider
from codingagent.tools.safety import SecurityViolationError
from codingagent.types import LLMResponse, TokenUsage, ToolCall
from codingagent.web import WebSessionManager
from codingagent.web.server import STATIC_DIR


class TestWebStudio(unittest.TestCase):
    def test_static_assets_present(self) -> None:
        for fname in ("index.html", "styles.css", "app.js"):
            p = STATIC_DIR / fname
            self.assertTrue(p.is_file(), f"Missing static asset: {p}")
            self.assertGreater(p.stat().st_size, 100)

    def test_beginner_fallback_to_mock_and_no_secret_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # Launch with openai but no API key -> should smoothly fall back to offline mock mode
            cfg = AgentConfig.from_env(workspace=ws, provider="openai", api_key="")
            mgr = WebSessionManager(cfg)
            try:
                state = mgr.get_state()
                self.assertEqual(state["provider"], "mock")
                self.assertIsNotNone(state["fallback_notice"])
                self.assertNotIn("api_key", state)

                # Update config to save a dummy key to .env -> key must never be echoed back in state
                updated = mgr.update_config(
                    {
                        "provider": "deepseek",
                        "model": "deepseek-chat",
                        "api_key": "dummy-local-placeholder-val",
                        "approval_mode": "safe",
                        "stream": True,
                        "save_to_env": True,
                    }
                )
                self.assertEqual(updated["provider"], "deepseek")
                self.assertTrue(updated["has_api_key"])
                self.assertNotIn("api_key", updated)
                self.assertIsNone(updated["fallback_notice"])
                self.assertTrue((ws / ".env").is_file())
            finally:
                mgr.close()

    def test_file_browser_and_path_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "demo.py").write_text("def hi():\n    return 42\n", encoding="utf-8")

            cfg = AgentConfig.from_env(workspace=ws, provider="mock")
            mgr = WebSessionManager(cfg)
            try:
                items = mgr.list_workspace_files(".")
                names = [i["name"] for i in items]
                self.assertIn("demo.py", names)

                preview = mgr.read_workspace_file("demo.py")
                self.assertEqual(preview["total_lines"], 2)
                self.assertIn("return 42", preview["content"])

                repo_map = mgr.get_repo_map(".")
                self.assertIn("def hi()", repo_map)

                with self.assertRaises(SecurityViolationError):
                    mgr.read_workspace_file("../outside.txt")
            finally:
                mgr.close()

    def test_streaming_turn_with_interactive_browser_approval_and_undo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target = ws / "calc.py"
            target.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

            cfg = AgentConfig.from_env(workspace=ws, provider="mock", approval_mode="safe", stream=True)
            mgr = WebSessionManager(cfg)
            try:
                mgr.agent.provider = MockProvider(
                    scripted_responses=[
                        LLMResponse(
                            content="Fixing calc.py now.",
                            tool_calls=[
                                ToolCall(
                                    id="web_tc_1",
                                    name="edit_file",
                                    arguments={
                                        "path": "calc.py",
                                        "old_text": "return a - b",
                                        "new_text": "return a + b",
                                    },
                                )
                            ],
                            usage=TokenUsage(prompt_tokens=60, completion_tokens=20, total_tokens=80),
                        ),
                        LLMResponse(
                            content="Fixed `add` in `calc.py`!",
                            usage=TokenUsage(prompt_tokens=90, completion_tokens=15, total_tokens=105),
                        ),
                    ]
                )

                ev_q = mgr.start_turn_stream("Fix add bug in calc.py")
                events: List[Dict[str, Any]] = []

                while True:
                    ev = ev_q.get(timeout=5.0)
                    if ev is None:
                        break
                    events.append(ev)
                    # Simulate user clicking "Allow" in the browser modal!
                    if ev["event"] == "approval_required":
                        aid = ev["data"]["approval_id"]
                        ok = mgr.approval_gate.resolve(aid, approved=True)
                        self.assertTrue(ok)

                event_names = [e["event"] for e in events]
                self.assertIn("approval_required", event_names)
                self.assertIn("delta", event_names)
                self.assertIn("tool_end", event_names)
                self.assertIn("done", event_names)

                # Confirm edit was applied and recorded in diff journal
                self.assertIn("return a + b", target.read_text(encoding="utf-8"))
                diff = mgr.get_diff_summary()
                self.assertEqual(diff["count"], 1)
                self.assertIn("+    return a + b", diff["combined_diff"])

                # Undo via Web API restores original content
                undo_res = mgr.undo_last_edit()
                self.assertTrue(undo_res["undone"])
                self.assertIn("return a - b", target.read_text(encoding="utf-8"))
            finally:
                mgr.close()


if __name__ == "__main__":
    unittest.main()

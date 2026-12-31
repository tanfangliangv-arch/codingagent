"""Tests for configuration loading, .env parsing, and SQLite StateStore."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from codingagent.config import AgentConfig, load_dotenv
from codingagent.memory import StateStore
from codingagent.types import ApprovalMode, Message, ToolCall


class TestConfigAndMemory(unittest.TestCase):
    def test_load_dotenv_and_env_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            env_file = ws / ".env"
            env_file.write_text(
                "# Comment line\n"
                "CODINGAGENT_PROVIDER=deepseek\n"
                "CODINGAGENT_API_KEY='dummy-api-key-placeholder'\n"
                "CODINGAGENT_APPROVAL_MODE=auto # inline comment\n"
                "CODINGAGENT_MAX_STEPS=15\n",
                encoding="utf-8",
            )

            parsed = load_dotenv(env_file)
            self.assertEqual(parsed["CODINGAGENT_PROVIDER"], "deepseek")
            self.assertEqual(parsed["CODINGAGENT_API_KEY"], "dummy-api-key-placeholder")
            self.assertEqual(parsed["CODINGAGENT_APPROVAL_MODE"], "auto")

            # Verify OS env overrides .env
            old_val = os.environ.get("CODINGAGENT_MODEL")
            os.environ["CODINGAGENT_MODEL"] = "deepseek-reasoner"
            try:
                cfg = AgentConfig.from_env(workspace=ws)
                self.assertEqual(cfg.provider, "deepseek")
                self.assertEqual(cfg.model, "deepseek-reasoner")
                self.assertEqual(cfg.base_url, "https://api.deepseek.com/v1")
                self.assertEqual(cfg.api_key, "dummy-api-key-placeholder")
                self.assertEqual(cfg.approval_mode, ApprovalMode.AUTO)
                self.assertEqual(cfg.max_steps, 15)
                self.assertIsNone(cfg.validate())
            finally:
                if old_val is None:
                    os.environ.pop("CODINGAGENT_MODEL", None)
                else:
                    os.environ["CODINGAGENT_MODEL"] = old_val

    def test_state_store_sessions_and_memories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / ".codingagent" / "state.db"
            store = StateStore(db_path)

            sid = store.create_session(title="Fix auth bug")
            msgs = [
                Message(role="system", content="You are CodingAgent."),
                Message(role="user", content="Check login.py"),
                Message(
                    role="assistant",
                    content="Reading file.",
                    tool_calls=[ToolCall(id="tc_1", name="read_file", arguments={"path": "login.py"})],
                ),
                Message(role="tool", content="def login(): pass", tool_call_id="tc_1", name="read_file"),
            ]
            store.save_messages(sid, msgs, title="Fix auth bug")

            loaded = store.load_messages(sid)
            self.assertEqual(len(loaded), 4)
            self.assertEqual(loaded[2].tool_calls[0].name, "read_file")
            self.assertEqual(loaded[3].tool_call_id, "tc_1")

            sessions = store.list_sessions()
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].session_id, sid)
            self.assertEqual(sessions[0].message_count, 4)

            # Long-term memory upsert and search
            store.upsert_memory("test_cmd", "Use pytest -q", tags="testing,ci")
            store.upsert_memory("test_cmd", "Use python -m unittest", tags="testing")
            found = store.search_memories("unittest")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0].key, "test_cmd")
            self.assertIn("unittest", found[0].content)


if __name__ == "__main__":
    unittest.main()

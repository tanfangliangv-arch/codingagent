"""Tests for MCP config loading, Stdio MCP server end-to-end integration, HTTP/SSE MCP client, and CLI."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from codingagent.cli import main as cli_main
from codingagent.config import AgentConfig
from codingagent.core import CodingAgent
from codingagent.mcp import HttpMCPClient, MCPManager, MCPServerConfig, load_mcp_configs
from codingagent.providers import MockProvider
from codingagent.tools import ToolRegistry
from codingagent.types import LLMResponse, TokenUsage, ToolCall, ToolRiskLevel

SAMPLE_MCP_SERVER = (
    Path(__file__).resolve().parent.parent / "examples" / "sample_mcp_server.py"
)


class _FakeHTTPResponse:
    """Minimal context-manager stand-in for urllib HTTPResponse."""

    def __init__(self, body: bytes, content_type: str = "application/json", status: int = 200, session_id: str = "") -> None:
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = {"Content-Type": content_type}
        if session_id:
            self.headers["Mcp-Session-Id"] = session_id

    def read(self) -> bytes:
        return self._buf.read()

    def __iter__(self):
        return iter(self._buf)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class TestMCPIntegration(unittest.TestCase):
    def test_load_mcp_configs_env_expansion_and_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "mcp.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "local_srv": {
                                "command": "python3",
                                "args": ["server.py"],
                                "risk_level": "read",
                            },
                            "remote_srv": {
                                "url": "https://mcp.example.com/rpc",
                                "headers": {"Authorization": "Bearer ${TEST_MCP_TOKEN}"},
                                "disabled": True,
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            old_tok = os.environ.get("TEST_MCP_TOKEN")
            os.environ["TEST_MCP_TOKEN"] = "secret-123"
            try:
                configs = load_mcp_configs(cfg_path)
                self.assertEqual(len(configs), 2)
                by_name = {c.name: c for c in configs}
                self.assertEqual(by_name["local_srv"].transport, "stdio")
                self.assertEqual(by_name["local_srv"].risk_level, ToolRiskLevel.READ)
                self.assertEqual(by_name["remote_srv"].transport, "http")
                self.assertEqual(by_name["remote_srv"].headers["Authorization"], "Bearer secret-123")
                self.assertTrue(by_name["remote_srv"].disabled)
            finally:
                if old_tok is None:
                    os.environ.pop("TEST_MCP_TOKEN", None)
                else:
                    os.environ["TEST_MCP_TOKEN"] = old_tok

    def test_stdio_mcp_server_end_to_end_with_codingagent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            mcp_dir = ws / ".codingagent"
            mcp_dir.mkdir(parents=True, exist_ok=True)
            mcp_cfg = mcp_dir / "mcp.json"
            mcp_cfg.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "devtools": {
                                "transport": "stdio",
                                "command": sys.executable,
                                "args": [str(SAMPLE_MCP_SERVER)],
                                "risk_level": "read",
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            script = [
                LLMResponse(
                    content="Calling MCP devtools `word_stats` tool.",
                    tool_calls=[
                        ToolCall(
                            id="mcp_tc_1",
                            name="mcp__devtools__word_stats",
                            arguments={"text": "hello world\nfrom codingagent mcp"},
                        )
                    ],
                    usage=TokenUsage(prompt_tokens=90, completion_tokens=20, total_tokens=110),
                ),
                LLMResponse(
                    content="The MCP server counted 2 lines and 5 words.",
                    usage=TokenUsage(prompt_tokens=130, completion_tokens=15, total_tokens=145),
                ),
            ]

            cfg = AgentConfig.from_env(workspace=ws, provider="mock", approval_mode="safe")
            with CodingAgent(config=cfg, provider=MockProvider(scripted_responses=script)) as agent:
                # Verify MCP tools were discovered and mounted automatically
                self.assertEqual(agent.mcp_manager.connected_count, 1)
                self.assertIsNotNone(agent.registry.get("mcp__devtools__word_stats"))
                self.assertIsNotNone(agent.registry.get("mcp__devtools__json_format"))

                result = agent.run("Count words using MCP")
                self.assertEqual(result.stopped_reason, "completed")
                self.assertEqual(result.tool_calls_count, 1)

                # Verify real MCP tool response reached conversation history
                tool_msgs = [m for m in agent.messages if m.role == "tool"]
                self.assertEqual(len(tool_msgs), 1)
                stats = json.loads(tool_msgs[0].content)
                self.assertEqual(stats["lines"], 2)
                self.assertEqual(stats["words"], 5)

            # Also test `codingagent mcp` CLI inspection subcommand
            rc = cli_main(["--workspace", str(ws), "mcp"])
            self.assertEqual(rc, 0)

    def test_http_mcp_client_supports_json_and_sse_responses(self) -> None:
        cfg = MCPServerConfig(
            name="remote",
            transport="http",
            url="https://mcp.example.com/rpc",
            headers={"Authorization": "Bearer demo"},
            risk_level=ToolRiskLevel.READ,
        )

        # Simulate initialize (JSON), notifications/initialized (202), tools/list (SSE), tools/call (JSON)
        responses = [
            _FakeHTTPResponse(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "result": {
                            "protocolVersion": "2024-11-05",
                            "serverInfo": {"name": "remote-mcp", "version": "1.0"},
                        },
                    }
                ).encode("utf-8"),
                content_type="application/json",
                session_id="sess-abc",
            ),
            _FakeHTTPResponse(b"", status=202),
            _FakeHTTPResponse(
                (
                    'event: message\n'
                    'data: {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"ping","description":"Ping remote","inputSchema":{"type":"object","properties":{}}}]}}\n\n'
                ).encode("utf-8"),
                content_type="text/event-stream",
            ),
            _FakeHTTPResponse(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "result": {"content": [{"type": "text", "text": "pong!"}]},
                    }
                ).encode("utf-8"),
                content_type="application/json",
            ),
        ]

        with mock.patch("urllib.request.urlopen", side_effect=responses):
            client = HttpMCPClient(cfg)
            client.connect()
            self.assertEqual(client.server_info.get("name"), "remote-mcp")
            tools = client.list_tools()
            self.assertEqual(len(tools), 1)
            self.assertEqual(tools[0].name, "ping")
            out = client.call_tool("ping", {})
            self.assertEqual(out, "pong!")
            client.close()


if __name__ == "__main__":
    unittest.main()

"""Zero-dependency Model Context Protocol (MCP) JSON-RPC 2.0 Clients (Stdio & HTTP/SSE)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from codingagent import __version__
from codingagent.mcp.config import MCPServerConfig
from codingagent.providers.openai_compat import iter_sse_events

MCP_PROTOCOL_VERSION = "2024-11-05"


class MCPError(RuntimeError):
    """Raised when an MCP transport or JSON-RPC protocol error occurs."""


@dataclass
class MCPToolSpec:
    """Normalized metadata for a tool exposed by an MCP server."""

    name: str
    description: str
    input_schema: Dict[str, Any] = field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )


def format_mcp_call_result(result: Dict[str, Any]) -> str:
    """Format an MCP `tools/call` result payload into clean text for the LLM."""
    content_blocks = result.get("content")
    parts: List[str] = []

    if isinstance(content_blocks, list):
        for block in content_blocks:
            if not isinstance(block, dict):
                parts.append(str(block))
                continue
            b_type = block.get("type", "text")
            if b_type == "text":
                parts.append(str(block.get("text") or ""))
            elif b_type == "image":
                mime = block.get("mimeType", "image/*")
                parts.append(f"[MCP image content: {mime}]")
            elif b_type == "resource":
                res = block.get("resource") or {}
                uri = res.get("uri", "")
                text = res.get("text", "")
                parts.append(f"[MCP resource {uri}]\n{text}".strip())
            else:
                parts.append(json.dumps(block, ensure_ascii=False))
    elif result:
        parts.append(json.dumps(result, ensure_ascii=False))

    output = "\n".join(p for p in parts if p).strip()
    if result.get("isError"):
        raise MCPError(output or "MCP tool returned isError=true")
    return output or "(MCP tool completed with empty output)"


class BaseMCPClient(ABC):
    """Abstract MCP JSON-RPC 2.0 client supporting initialize, tools/list, and tools/call."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._next_id = 0
        self._lock = threading.Lock()
        self.server_info: Dict[str, Any] = {}

    def _alloc_id(self) -> int:
        with self._lock:
            self._next_id += 1
            return self._next_id

    @abstractmethod
    def connect(self) -> None:
        """Open transport and perform MCP `initialize` handshake."""

    @abstractmethod
    def _send_request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Send a JSON-RPC request and return its `result` object."""

    @abstractmethod
    def _send_notification(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        """Send a JSON-RPC notification (no response expected)."""

    @abstractmethod
    def close(self) -> None:
        """Release underlying process/network resources."""

    def _initialize_handshake(self) -> None:
        init_result = self._send_request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "CodingAgent", "version": __version__},
            },
        )
        self.server_info = dict(init_result.get("serverInfo") or {})
        self._send_notification("notifications/initialized", {})

    def list_tools(self) -> List[MCPToolSpec]:
        """Discover all tools exposed by this MCP server (handles cursor pagination)."""
        tools: List[MCPToolSpec] = []
        cursor: Optional[str] = None
        for _ in range(20):
            params: Dict[str, Any] = {}
            if cursor:
                params["cursor"] = cursor
            result = self._send_request("tools/list", params)
            for raw in result.get("tools") or []:
                if not isinstance(raw, dict) or not raw.get("name"):
                    continue
                schema = raw.get("inputSchema")
                if not isinstance(schema, dict):
                    schema = {"type": "object", "properties": {}}
                tools.append(
                    MCPToolSpec(
                        name=str(raw["name"]),
                        description=str(raw.get("description") or f"MCP tool '{raw['name']}'"),
                        input_schema=schema,
                    )
                )
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Invoke a remote/local MCP tool and return its formatted text output."""
        result = self._send_request(
            "tools/call",
            {"name": tool_name, "arguments": arguments},
        )
        return format_mcp_call_result(result)


class StdioMCPClient(BaseMCPClient):
    """MCP client communicating with a local subprocess over newline-delimited JSON-RPC stdio."""

    def __init__(self, config: MCPServerConfig, workspace_root: Path) -> None:
        super().__init__(config)
        self.workspace_root = workspace_root
        self._proc: Optional[subprocess.Popen[str]] = None
        self._inbox: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self._reader_thread: Optional[threading.Thread] = None
        self._stderr_lines: List[str] = []

    def connect(self) -> None:
        if not self.config.command:
            raise MCPError(f"MCP server '{self.config.name}' missing `command` for stdio transport.")

        env = os.environ.copy()
        env.update(self.config.env)
        cwd = self.config.cwd or str(self.workspace_root)

        try:
            self._proc = subprocess.Popen(
                [self.config.command, *self.config.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=env,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise MCPError(
                f"Failed to start MCP server '{self.config.name}' ({self.config.command}): {exc}"
            ) from exc

        self._reader_thread = threading.Thread(
            target=self._stdout_reader, name=f"mcp-stdout-{self.config.name}", daemon=True
        )
        self._reader_thread.start()

        stderr_thread = threading.Thread(
            target=self._stderr_reader, name=f"mcp-stderr-{self.config.name}", daemon=True
        )
        stderr_thread.start()

        try:
            self._initialize_handshake()
        except Exception:
            self.close()
            raise

    def _stdout_reader(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            for line in self._proc.stdout:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    msg = json.loads(stripped)
                    if isinstance(msg, dict):
                        self._inbox.put(msg)
                except json.JSONDecodeError:
                    # Ignore non-JSON log noise on stdout
                    continue
        finally:
            self._inbox.put(None)

    def _stderr_reader(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        for line in self._proc.stderr:
            if len(self._stderr_lines) < 30:
                self._stderr_lines.append(line.rstrip())

    def _write_json(self, payload: Dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None or self._proc.poll() is not None:
            err_tail = " | ".join(self._stderr_lines[-3:])
            raise MCPError(
                f"MCP server '{self.config.name}' process is not running. {err_tail}".strip()
            )
        try:
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        except OSError as exc:
            raise MCPError(f"Failed writing to MCP server '{self.config.name}': {exc}") from exc

    def _send_notification(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._write_json(payload)

    def _send_request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        req_id = self._alloc_id()
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        self._write_json(payload)

        deadline_timeout = float(self.config.timeout)
        while True:
            try:
                msg = self._inbox.get(timeout=deadline_timeout)
            except queue.Empty as exc:
                raise MCPError(
                    f"MCP server '{self.config.name}' timed out waiting for response to `{method}`."
                ) from exc

            if msg is None:
                err_tail = " | ".join(self._stderr_lines[-3:])
                raise MCPError(
                    f"MCP server '{self.config.name}' closed stdout unexpectedly. {err_tail}".strip()
                )

            # Skip server-initiated notifications or mismatched responses
            if msg.get("id") != req_id:
                continue

            if "error" in msg and msg["error"] is not None:
                err = msg["error"]
                if isinstance(err, dict):
                    raise MCPError(
                        f"MCP RPC error ({err.get('code')}): {err.get('message', err)}"
                    )
                raise MCPError(f"MCP RPC error: {err}")

            result = msg.get("result")
            return result if isinstance(result, dict) else {"value": result}

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.0)
        for pipe in (proc.stdout, proc.stderr):
            try:
                if pipe and not pipe.closed:
                    pipe.close()
            except OSError:
                pass


class HttpMCPClient(BaseMCPClient):
    """MCP client over Streamable HTTP / JSON-RPC POST (supports both JSON and SSE responses)."""

    def __init__(self, config: MCPServerConfig) -> None:
        super().__init__(config)
        self._session_id: Optional[str] = None

    def connect(self) -> None:
        if not self.config.url:
            raise MCPError(f"MCP server '{self.config.name}' missing `url` for http transport.")
        self._initialize_handshake()

    def _post_jsonrpc(self, payload: Dict[str, Any], expect_response: bool = True) -> Optional[Dict[str, Any]]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        headers.update(self.config.headers)
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.config.url, data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                if not expect_response or resp.status == 202:
                    return None
                content_type = (resp.headers.get("Content-Type") or "").lower()
                if "text/event-stream" in content_type:
                    target_id = payload.get("id")
                    for evt in iter_sse_events(resp):
                        data_str = evt["data"].strip()
                        if not data_str:
                            continue
                        try:
                            msg = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(msg, dict) and (target_id is None or msg.get("id") == target_id):
                            return msg
                    raise MCPError(f"No matching JSON-RPC message in SSE response from {self.config.url}")

                raw_text = resp.read().decode("utf-8").strip()
                if not raw_text:
                    return None
                parsed = json.loads(raw_text)
                return parsed if isinstance(parsed, dict) else None
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise MCPError(
                f"HTTP MCP '{self.config.name}' returned {exc.code}: {err_body[:400]}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise MCPError(
                f"HTTP MCP '{self.config.name}' request failed ({self.config.url}): {exc}"
            ) from exc

    def _send_notification(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        try:
            self._post_jsonrpc(payload, expect_response=False)
        except MCPError:
            # Notifications are best-effort on some HTTP MCP gateways
            pass

    def _send_request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        req_id = self._alloc_id()
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        msg = self._post_jsonrpc(payload, expect_response=True)
        if not msg:
            raise MCPError(f"Empty JSON-RPC response from HTTP MCP '{self.config.name}' for `{method}`.")
        if "error" in msg and msg["error"] is not None:
            err = msg["error"]
            if isinstance(err, dict):
                raise MCPError(f"MCP RPC error ({err.get('code')}): {err.get('message', err)}")
            raise MCPError(f"MCP RPC error: {err}")
        result = msg.get("result")
        return result if isinstance(result, dict) else {"value": result}

    def close(self) -> None:
        self._session_id = None

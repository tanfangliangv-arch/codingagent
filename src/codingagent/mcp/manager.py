"""MCP Server lifecycle manager and ToolRegistry adapter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from codingagent.mcp.client import BaseMCPClient, HttpMCPClient, MCPError, MCPToolSpec, StdioMCPClient
from codingagent.mcp.config import MCPServerConfig, load_mcp_configs
from codingagent.tools.base import BaseTool, ToolRegistry
from codingagent.types import ToolRiskLevel

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _sanitize_tool_segment(segment: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", segment).strip("_")
    return cleaned or "unnamed"


class MCPToolAdapter(BaseTool):
    """Bridges an external MCP server tool into CodingAgent's ToolRegistry & ApprovalPolicy."""

    def __init__(
        self,
        server_name: str,
        spec: MCPToolSpec,
        client: BaseMCPClient,
        risk_level: ToolRiskLevel = ToolRiskLevel.WRITE,
    ) -> None:
        self.server_name = server_name
        self.remote_name = spec.name
        self._client = client
        self.name = f"mcp__{_sanitize_tool_segment(server_name)}__{_sanitize_tool_segment(spec.name)}"
        self.description = f"[MCP:{server_name}] {spec.description}"
        self.parameters = spec.input_schema
        self.risk_level = risk_level

    def execute(self, **kwargs: Any) -> str:
        return self._client.call_tool(self.remote_name, kwargs)


@dataclass
class MCPServerStatus:
    """Runtime connection report for one configured MCP server."""

    name: str
    transport: str
    connected: bool
    tools: List[str] = field(default_factory=list)
    error: Optional[str] = None
    disabled: bool = False


class MCPManager:
    """Manages connections to all configured MCP servers and mounts their tools."""

    def __init__(self, workspace_root: Path, config_path: Optional[Path] = None) -> None:
        self.workspace_root = workspace_root.resolve()
        self.config_path = config_path or (self.workspace_root / ".codingagent" / "mcp.json")
        self._clients: Dict[str, BaseMCPClient] = {}
        self._statuses: List[MCPServerStatus] = []

    @property
    def statuses(self) -> List[MCPServerStatus]:
        return list(self._statuses)

    @property
    def connected_count(self) -> int:
        return sum(1 for s in self._statuses if s.connected)

    def load_and_mount(self, registry: ToolRegistry) -> List[MCPServerStatus]:
        """Load `.codingagent/mcp.json`, connect enabled servers, and register tools."""
        self._statuses = []
        if not self.config_path.is_file():
            return self._statuses

        try:
            configs = load_mcp_configs(self.config_path)
        except Exception as exc:  # noqa: BLE001
            self._statuses.append(
                MCPServerStatus(
                    name="(config)",
                    transport="file",
                    connected=False,
                    error=f"Failed to parse {self.config_path}: {exc}",
                )
            )
            return self._statuses

        for cfg in configs:
            if cfg.disabled:
                self._statuses.append(
                    MCPServerStatus(
                        name=cfg.name,
                        transport=cfg.transport,
                        connected=False,
                        disabled=True,
                    )
                )
                continue
            status = self.attach_server(cfg, registry)
            self._statuses.append(status)

        return self._statuses

    def attach_server(self, cfg: MCPServerConfig, registry: ToolRegistry) -> MCPServerStatus:
        """Connect a single MCP server and mount all of its tools into `registry`."""
        client: BaseMCPClient
        if cfg.transport == "http":
            client = HttpMCPClient(cfg)
        else:
            client = StdioMCPClient(cfg, workspace_root=self.workspace_root)

        try:
            client.connect()
            specs = client.list_tools()
            mounted_names: List[str] = []
            for spec in specs:
                adapter = MCPToolAdapter(
                    server_name=cfg.name,
                    spec=spec,
                    client=client,
                    risk_level=cfg.risk_level,
                )
                registry.register(adapter)
                mounted_names.append(adapter.name)

            self._clients[cfg.name] = client
            return MCPServerStatus(
                name=cfg.name,
                transport=cfg.transport,
                connected=True,
                tools=mounted_names,
            )
        except (MCPError, Exception) as exc:  # noqa: BLE001
            client.close()
            return MCPServerStatus(
                name=cfg.name,
                transport=cfg.transport,
                connected=False,
                error=str(exc),
            )

    def close_all(self) -> None:
        """Gracefully close all active MCP client connections and subprocesses."""
        for client in self._clients.values():
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        self._clients.clear()

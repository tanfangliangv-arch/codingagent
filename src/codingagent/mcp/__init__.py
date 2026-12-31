"""Model Context Protocol (MCP) client and registry integration."""

from __future__ import annotations

from codingagent.mcp.client import (
    MCP_PROTOCOL_VERSION,
    BaseMCPClient,
    HttpMCPClient,
    MCPError,
    MCPToolSpec,
    StdioMCPClient,
)
from codingagent.mcp.config import MCPServerConfig, load_mcp_configs
from codingagent.mcp.manager import MCPManager, MCPServerStatus, MCPToolAdapter

__all__ = [
    "BaseMCPClient",
    "HttpMCPClient",
    "MCPManager",
    "MCPServerConfig",
    "MCPServerStatus",
    "MCPToolAdapter",
    "MCPToolSpec",
    "MCPError",
    "MCP_PROTOCOL_VERSION",
    "StdioMCPClient",
    "load_mcp_configs",
]

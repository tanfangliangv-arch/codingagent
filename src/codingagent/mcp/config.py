"""MCP server configuration schema and `.codingagent/mcp.json` loader."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from codingagent.types import ToolRiskLevel

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env(value: str) -> str:
    """Expand `${VAR}` placeholders using current OS environment variables."""
    return _ENV_VAR_RE.sub(lambda m: os.environ.get(m.group(1), m.group(0)), value)


def _expand_mapping(mapping: Dict[str, Any]) -> Dict[str, str]:
    return {str(k): _expand_env(str(v)) for k, v in mapping.items()}


@dataclass
class MCPServerConfig:
    """Configuration for a single MCP server (either `stdio` or `http`)."""

    name: str
    transport: str = "stdio"  # "stdio" | "http"
    # Stdio transport options
    command: str = ""
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    cwd: Optional[str] = None
    # HTTP / Streamable-HTTP transport options
    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    # Execution & security options
    timeout: int = 30
    risk_level: ToolRiskLevel = ToolRiskLevel.WRITE
    disabled: bool = False


def load_mcp_configs(config_path: Path) -> List[MCPServerConfig]:
    """Parse standard `{"mcpServers": {...}}` JSON config file."""
    if not config_path.is_file():
        return []

    raw = json.loads(config_path.read_text(encoding="utf-8"))
    servers_obj = raw.get("mcpServers") if isinstance(raw, dict) else None
    if not isinstance(servers_obj, dict):
        return []

    configs: List[MCPServerConfig] = []
    for name, entry in servers_obj.items():
        if not isinstance(entry, dict):
            continue
        url = _expand_env(str(entry.get("url") or "")).strip()
        command = _expand_env(str(entry.get("command") or "")).strip()

        raw_transport = str(entry.get("transport") or "").strip().lower()
        if raw_transport in ("stdio", "http", "sse"):
            transport = "http" if raw_transport in ("http", "sse") else "stdio"
        else:
            transport = "http" if url and not command else "stdio"

        raw_risk = str(entry.get("risk_level") or "write").strip().lower()
        try:
            risk_level = ToolRiskLevel(raw_risk)
        except ValueError:
            risk_level = ToolRiskLevel.WRITE

        raw_args = entry.get("args") or []
        args = [_expand_env(str(a)) for a in raw_args] if isinstance(raw_args, list) else []
        raw_env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
        raw_headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
        raw_cwd = entry.get("cwd")

        configs.append(
            MCPServerConfig(
                name=str(name).strip(),
                transport=transport,
                command=command,
                args=args,
                env=_expand_mapping(raw_env),
                cwd=_expand_env(str(raw_cwd)) if raw_cwd else None,
                url=url,
                headers=_expand_mapping(raw_headers),
                timeout=max(5, int(entry.get("timeout", 30))),
                risk_level=risk_level,
                disabled=bool(entry.get("disabled", False)),
            )
        )
    return configs

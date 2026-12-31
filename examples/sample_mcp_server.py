"""Zero-dependency sample MCP Server over stdio (JSON-RPC 2.0, MCP 2024-11-05).

Exposes two developer utility tools:
  - `word_stats`: count lines, words, and characters in text
  - `json_format`: validate and pretty-print a JSON string

Configure in `.codingagent/mcp.json`:
{
  "mcpServers": {
    "devtools": {
      "command": "python3",
      "args": ["examples/sample_mcp_server.py"],
      "risk_level": "read"
    }
  }
}
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict

TOOLS = [
    {
        "name": "word_stats",
        "description": "Count lines, words, and characters in the provided text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to analyze."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "json_format",
        "description": "Validate and pretty-print a JSON string.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "raw_json": {"type": "string", "description": "Raw JSON string."},
                "indent": {"type": "integer", "description": "Indentation spaces (default: 2)."},
            },
            "required": ["raw_json"],
        },
    },
]


def _reply(req_id: Any, result: Dict[str, Any]) -> None:
    msg = {"jsonrpc": "2.0", "id": req_id, "result": result}
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _error(req_id: Any, code: int, message: str) -> None:
    msg = {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _handle_tool_call(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if name == "word_stats":
        text = str(arguments.get("text") or "")
        stats = {
            "lines": len(text.splitlines()) if text else 0,
            "words": len(text.split()),
            "chars": len(text),
        }
        return {"content": [{"type": "text", "text": json.dumps(stats)}]}

    if name == "json_format":
        raw_json = str(arguments.get("raw_json") or "")
        indent = int(arguments.get("indent", 2))
        try:
            parsed = json.loads(raw_json)
            formatted = json.dumps(parsed, ensure_ascii=False, indent=indent, sort_keys=True)
            return {"content": [{"type": "text", "text": formatted}]}
        except json.JSONDecodeError as exc:
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"Invalid JSON: {exc}"}],
            }

    return {
        "isError": True,
        "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
    }


def main() -> None:
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            req = json.loads(stripped)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            _reply(
                req_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "codingagent-sample-mcp", "version": "0.1.0"},
                },
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _reply(req_id, {"tools": TOOLS})
        elif method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            _reply(req_id, _handle_tool_call(tool_name, tool_args))
        elif req_id is not None:
            _error(req_id, -32601, f"Method not found: {method}")


if __name__ == "__main__":
    main()

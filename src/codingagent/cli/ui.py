"""Zero-dependency ANSI terminal UI renderer for CodingAgent CLI."""

from __future__ import annotations

import json
import os
import sys
from typing import List, Optional

from codingagent import __version__
from codingagent.config import AgentConfig
from codingagent.mcp import MCPServerStatus
from codingagent.types import AgentTurnResult, ToolCall, ToolResult


class TerminalUI:
    """Clean, color-aware terminal presenter with graceful fallback for non-TTY pipes."""

    def __init__(self, use_color: Optional[bool] = None) -> None:
        if use_color is None:
            no_color = bool(os.environ.get("NO_COLOR"))
            self.use_color = sys.stdout.isatty() and not no_color
        else:
            self.use_color = use_color

    def _c(self, code: str, text: str) -> str:
        if not self.use_color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self._c("1", text)

    def dim(self, text: str) -> str:
        return self._c("2", text)

    def cyan(self, text: str) -> str:
        return self._c("36", text)

    def green(self, text: str) -> str:
        return self._c("32", text)

    def yellow(self, text: str) -> str:
        return self._c("33", text)

    def red(self, text: str) -> str:
        return self._c("31", text)

    def magenta(self, text: str) -> str:
        return self._c("35", text)

    def print_banner(
        self, config: AgentConfig, session_id: str, mcp_statuses: Optional[List[MCPServerStatus]] = None
    ) -> None:
        title = self.bold(self.cyan(f"CodingAgent v{__version__}"))
        connected_mcp = sum(1 for s in (mcp_statuses or []) if s.connected)
        mcp_tools = sum(len(s.tools) for s in (mcp_statuses or []) if s.connected)
        mcp_note = (
            f"{connected_mcp} server(s), {mcp_tools} tool(s)"
            if connected_mcp
            else "none"
        )
        print(f"\n{title} — Developer Productivity AI Agent")
        print(
            self.dim(
                f"Workspace : {config.workspace}\n"
                f"Provider  : {config.provider} ({config.model})  |  Stream: {'on' if config.stream else 'off'}\n"
                f"Mode      : {config.approval_mode.value}  |  MCP: {mcp_note}  |  Session: {session_id}\n"
                "Type `/help` for slash commands, `/exit` to quit."
            )
        )
        print(self.dim("-" * 64))
        for st in (mcp_statuses or []):
            if st.error:
                self.print_notice(f"MCP server '{st.name}' failed to connect: {st.error}")

    def print_thought(self, thought: str) -> None:
        print(f"\n{self.magenta('▸ Thinking:')} {thought}")

    def stream_start(self) -> None:
        print(f"\n{self.bold(self.green('Assistant:'))}\n", end="", flush=True)

    def stream_delta(self, chunk: str) -> None:
        sys.stdout.write(chunk)
        sys.stdout.flush()

    def stream_end(self, has_tool_calls: bool) -> None:
        sys.stdout.write("\n" if not has_tool_calls else "\n\n")
        sys.stdout.flush()

    def print_tool_start(self, tc: ToolCall) -> None:
        args_str = json.dumps(tc.arguments, ensure_ascii=False)
        if len(args_str) > 120:
            args_str = args_str[:120] + "..."
        print(f"  {self.cyan('⚙ Tool')} {self.bold(tc.name)} {self.dim(args_str)}")

    def print_tool_end(self, result: ToolResult, elapsed_ms: float) -> None:
        badge = self.green("✓ OK") if result.success else self.red("✗ ERR")
        detail = ""
        if not result.success and result.error:
            detail = f" — {self.red(result.error[:140])}"
        else:
            line_count = len(result.output.splitlines()) if result.output else 0
            detail = self.dim(f" ({line_count} lines, {elapsed_ms:.0f}ms)")
        print(f"    {badge}{detail}")

    def print_notice(self, message: str) -> None:
        print(f"  {self.yellow('!')} {self.yellow(message)}")

    def print_error(self, message: str) -> None:
        print(f"{self.red('Error:')} {message}", file=sys.stderr)

    def print_answer(self, result: AgentTurnResult) -> None:
        if not result.streamed:
            print(f"\n{self.bold(self.green('Assistant:'))}\n")
            print(result.final_answer or "(empty response)")
        stats = (
            f"\n[steps={result.steps_taken} | tools={result.tool_calls_count} "
            f"| tokens={result.usage.total_tokens} | session={result.session_id}]"
        )
        print(self.dim(stats))

    def print_mcp_statuses(self, statuses: List[MCPServerStatus], config_path: str) -> None:
        if not statuses:
            print(
                f"No MCP servers configured. Create `{config_path}` with an `mcpServers` block "
                "to attach external MCP tools."
            )
            return
        print(self.bold(f"MCP Servers ({config_path}):"))
        for st in statuses:
            if st.disabled:
                badge = self.dim("DISABLED")
                detail = ""
            elif st.connected:
                badge = self.green("CONNECTED")
                detail = f" ({len(st.tools)} tools)"
            else:
                badge = self.red("FAILED")
                detail = f" — {st.error or 'unknown error'}"
            print(f"  - {self.bold(st.name)} [{st.transport}] {badge}{detail}")
            for tname in st.tools:
                print(f"      • {self.cyan(tname)}")

    def print_diff(self, diff_text: str) -> None:
        for line in diff_text.splitlines():
            if line.startswith("+++") or line.startswith("---"):
                print(self.bold(line))
            elif line.startswith("+"):
                print(self.green(line))
            elif line.startswith("-"):
                print(self.red(line))
            elif line.startswith("@@"):
                print(self.cyan(line))
            else:
                print(line)

    def prompt_approval(
        self, tool_name: str, summary: str, risk_note: Optional[str]
    ) -> bool:
        print(f"\n{self.yellow('⚠ Approval Required')} for {self.bold(tool_name)}:")
        print(f"  Action: {summary}")
        if risk_note:
            print(f"  {self.red('High-Risk Warning:')} {risk_note}")
        try:
            answer = input(self.bold("  Allow execution? [y/N]: ")).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        return answer in ("y", "yes")

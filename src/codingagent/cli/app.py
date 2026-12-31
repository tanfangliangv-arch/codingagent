"""Command-line interface and interactive REPL for CodingAgent."""

from __future__ import annotations

import argparse
import platform
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from codingagent import __version__
from codingagent.cli.ui import TerminalUI
from codingagent.config import PROVIDER_PRESETS, AgentConfig
from codingagent.core import (
    AgentCallbacks,
    CodingAgent,
    run_architecture_explain,
    run_code_review,
    run_commit_generator,
)
from codingagent.mcp import MCPManager
from codingagent.memory import StateStore
from codingagent.providers import LLMProviderError
from codingagent.tools import ToolRegistry, generate_repo_map
from codingagent.types import ApprovalMode

REPL_HELP = """
Available Slash Commands:
  /help                  Show this help message
  /map [path]            Display instant AST/symbol codebase skeleton (no LLM tokens used)
  /diff                  Show unified diff of all file edits made in this session
  /undo                  Roll back the most recent file edit made by CodingAgent
  /mode <mode>           Switch approval mode: safe | auto | yolo | readonly
  /stream [on|off]       Toggle SSE streaming output
  /mcp                   Show connected MCP servers and mounted external tools
  /compact               Force-compact older conversation history to save context tokens
  /clear                 Clear conversation history (keeps project memories)
  /status                Show active provider, model, token usage, and trace file path
  /sessions              List recent persisted sessions in this workspace
  /exit (or /quit)       Exit interactive chat
""".strip()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codingagent",
        description="CodingAgent — Lightweight, Extensible AI Coding & Developer Productivity Agent",
    )
    parser.add_argument("--version", action="version", version=f"CodingAgent {__version__}")
    parser.add_argument("-w", "--workspace", type=Path, default=None, help="Target workspace directory (default: cwd)")
    parser.add_argument("-p", "--provider", type=str, default=None, help="LLM provider: openai|deepseek|qwen|anthropic|ollama|openrouter|mock")
    parser.add_argument("-m", "--model", type=str, default=None, help="Override LLM model name")
    parser.add_argument("--base-url", type=str, default=None, help="Override provider API base URL")
    parser.add_argument("--mode", type=str, choices=["safe", "auto", "yolo", "readonly"], default=None, help="Approval policy mode")
    parser.add_argument("--max-steps", type=int, default=None, help="Max ReAct steps per turn")
    parser.add_argument("--no-stream", action="store_true", help="Disable SSE streaming output")
    parser.add_argument("--mcp-config", type=Path, default=None, help="Path to MCP servers JSON config (default: .codingagent/mcp.json)")
    parser.add_argument("--resume", type=str, default=None, help="Resume an existing session ID")

    subparsers = parser.add_subparsers(dest="command")

    # chat
    subparsers.add_parser("chat", help="Start an interactive coding assistant REPL (default)")

    # ui (Visual Web Studio)
    ui_p = subparsers.add_parser("ui", help="Launch visual Web Studio in your browser (beginner-friendly)")
    ui_p.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    ui_p.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    ui_p.add_argument("--no-browser", action="store_true", help="Do not auto-open browser window")

    # run
    run_p = subparsers.add_parser("run", help="Execute a single task and exit")
    run_p.add_argument("prompt", nargs="+", help="Task instruction for CodingAgent")

    # review
    review_p = subparsers.add_parser("review", help="Run automated senior-engineer Code Review on git diff")
    review_p.add_argument("--staged", action="store_true", help="Review staged changes (`git diff --cached`)")
    review_p.add_argument("--target", type=str, default="", help="Git ref/range to review, e.g. 'main...HEAD'")

    # commit
    subparsers.add_parser("commit", help="Generate a Conventional Commits message from staged git changes")

    # explain
    subparsers.add_parser("explain", help="Analyze and explain the repository architecture")

    # map (pure local AST tool — zero tokens)
    map_p = subparsers.add_parser("map", help="Print AST/symbol RepoMap of the workspace locally (no LLM call)")
    map_p.add_argument("path", nargs="?", default=".", help="Subdirectory to map (default: '.')")
    map_p.add_argument("--max-files", type=int, default=40, help="Max source files to index")

    # sessions
    subparsers.add_parser("sessions", help="List saved conversation sessions in this workspace")

    # mcp
    subparsers.add_parser("mcp", help="Connect configured MCP servers and list discovered external tools")

    # doctor
    subparsers.add_parser("doctor", help="Check environment, Git, and LLM provider configuration")

    # demo
    subparsers.add_parser("demo", help="Run an offline end-to-end ReAct + Tool-Calling demo (no API key needed)")

    return parser


def _make_agent(config: AgentConfig, ui: TerminalUI, session_id: Optional[str] = None) -> CodingAgent:
    callbacks = AgentCallbacks(
        on_assistant_thought=ui.print_thought,
        on_stream_start=ui.stream_start,
        on_stream_delta=ui.stream_delta,
        on_stream_end=ui.stream_end,
        on_tool_start=ui.print_tool_start,
        on_tool_end=ui.print_tool_end,
        on_notice=ui.print_notice,
    )
    return CodingAgent(
        config=config,
        confirm_callback=ui.prompt_approval,
        callbacks=callbacks,
        session_id=session_id,
    )


def _handle_slash_command(line: str, agent: CodingAgent, ui: TerminalUI) -> bool:
    """Handle REPL slash commands. Returns False if user requested exit."""
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/exit", "/quit", "/q"):
        print("Goodbye!")
        return False

    if cmd == "/help":
        print(REPL_HELP)
        return True

    if cmd == "/map":
        try:
            print(generate_repo_map(agent.config.workspace, sub_path=arg or "."))
        except Exception as exc:  # noqa: BLE001
            ui.print_error(str(exc))
        return True

    if cmd == "/diff":
        ui.print_diff(agent.journal.combined_diff())
        return True

    if cmd == "/undo":
        reverted = agent.journal.undo_last()
        if reverted is None:
            ui.print_notice("No agent file edits to undo in this session.")
        else:
            action = "Restored" if reverted.existed_before else "Removed newly created file"
            print(ui.green(f"✓ {action}: {reverted.rel_path}"))
        return True

    if cmd == "/mode":
        if not arg:
            print(f"Current approval mode: {agent.approval_policy.mode.value}")
            return True
        try:
            new_mode = ApprovalMode(arg.lower())
            agent.set_approval_mode(new_mode)
            print(ui.green(f"✓ Approval mode switched to '{new_mode.value}'."))
        except ValueError:
            ui.print_error("Invalid mode. Choose from: safe, auto, yolo, readonly.")
        return True

    if cmd == "/stream":
        if not arg:
            print(f"SSE streaming is currently: {'on' if agent.config.stream else 'off'}")
            return True
        low = arg.lower()
        if low in ("on", "true", "1"):
            agent.config.stream = True
            print(ui.green("✓ SSE streaming enabled."))
        elif low in ("off", "false", "0"):
            agent.config.stream = False
            print(ui.green("✓ SSE streaming disabled."))
        else:
            ui.print_error("Usage: /stream [on|off]")
        return True

    if cmd == "/mcp":
        ui.print_mcp_statuses(
            agent.mcp_manager.statuses,
            str(agent.mcp_manager.config_path),
        )
        return True

    if cmd == "/compact":
        if agent.compact_history():
            print(ui.green("✓ Conversation history compacted."))
        else:
            ui.print_notice("Conversation history is already compact.")
        return True

    if cmd == "/clear":
        agent.clear_history()
        print(ui.green("✓ Conversation history cleared."))
        return True

    if cmd == "/status":
        est_tokens = agent.context_manager.total_tokens(agent.messages)
        print(
            f"Session ID     : {agent.session_id}\n"
            f"Provider/Model : {agent.config.provider} / {agent.config.model}\n"
            f"SSE Streaming  : {'on' if agent.config.stream else 'off'}\n"
            f"Approval Mode  : {agent.approval_policy.mode.value}\n"
            f"MCP Servers    : {agent.mcp_manager.connected_count} connected\n"
            f"Messages       : {len(agent.messages)} (~{est_tokens} est. context tokens)\n"
            f"Session Tokens : {agent.session_usage.total_tokens} "
            f"(in={agent.session_usage.prompt_tokens}, out={agent.session_usage.completion_tokens})\n"
            f"Edits Journal  : {len(agent.journal.records)} recorded change(s)\n"
            f"Trace File     : {agent.tracer.trace_file or 'disabled'}"
        )
        return True

    if cmd == "/sessions":
        sessions = agent.store.list_sessions(limit=15)
        if not sessions:
            print("No saved sessions yet.")
        else:
            for s in sessions:
                marker = "*" if s.session_id == agent.session_id else " "
                print(f"{marker} {s.session_id}  ({s.message_count:2d} msgs)  {s.updated_at[:19]}  {s.title}")
        return True

    ui.print_error(f"Unknown command '{cmd}'. Type `/help` to list available commands.")
    return True


def _run_repl(agent: CodingAgent, ui: TerminalUI) -> int:
    ui.print_banner(agent.config, agent.session_id, mcp_statuses=agent.mcp_manager.statuses)
    while True:
        try:
            user_line = input(f"\n{ui.bold(ui.cyan('You > '))}").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            return 0

        if not user_line:
            continue
        if user_line.startswith("/"):
            if not _handle_slash_command(user_line, agent, ui):
                return 0
            continue

        try:
            result = agent.run(user_line)
            ui.print_answer(result)
        except LLMProviderError as exc:
            ui.print_error(str(exc))
        except KeyboardInterrupt:
            ui.print_notice("Interrupted current turn.")
    return 0


def _run_doctor(config: AgentConfig, ui: TerminalUI) -> int:
    print(ui.bold("CodingAgent Environment Diagnostics"))
    print("-" * 50)
    print(f"CodingAgent Version : {__version__}")
    print(f"Python Version     : {platform.python_version()} ({sys.executable})")
    print(f"OS                 : {platform.system()} {platform.release()}")
    print(f"Git Installed      : {'yes (' + str(shutil.which('git')) + ')' if shutil.which('git') else 'NO'}")
    print(f"Workspace          : {config.workspace}")
    print(f"Provider           : {config.provider}")
    print(f"Model              : {config.model}")
    print(f"Base URL           : {config.base_url}")
    print(f"Approval Mode      : {config.approval_mode.value}")
    print(f"SSE Streaming      : {'enabled' if config.stream else 'disabled'}")
    print(f"API Key Detected   : {'yes' if config.api_key else 'no'}")
    print(f"Project Rules File : {'found' if config.rules_path.is_file() else 'not set (.codingagent/rules.md)'}")
    print(
        f"MCP Config File    : {'found (' + str(config.resolved_mcp_config_path) + ')' if config.resolved_mcp_config_path.is_file() else 'not set (.codingagent/mcp.json)'}"
    )

    err = config.validate()
    if err:
        print(f"\n{ui.yellow('Status: Needs Configuration')} — {err}")
        print(f"Supported providers: {', '.join(PROVIDER_PRESETS.keys())}")
        return 1

    print(f"\n{ui.green('Status: Ready!')}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    ui = TerminalUI()

    command = args.command or "chat"

    # Special handling for offline commands
    provider_override = "mock" if command == "demo" else args.provider
    mode_override = args.mode
    if command in ("review", "commit", "explain") and mode_override is None:
        mode_override = "readonly"

    config = AgentConfig.from_env(
        workspace=args.workspace,
        provider=provider_override,
        model=args.model,
        base_url=args.base_url,
        approval_mode=mode_override,
        max_steps=args.max_steps,
        stream=(False if args.no_stream else None),
        mcp_config_path=args.mcp_config,
    )

    if command == "map":
        try:
            print(generate_repo_map(config.workspace, sub_path=args.path, max_files=args.max_files))
            return 0
        except Exception as exc:  # noqa: BLE001
            ui.print_error(str(exc))
            return 1

    if command == "sessions":
        store = StateStore(config.db_path)
        sessions = store.list_sessions(limit=25)
        if not sessions:
            print("No saved sessions in this workspace.")
            return 0
        for s in sessions:
            print(f"{s.session_id}  ({s.message_count:2d} msgs)  {s.updated_at[:19]}  {s.title}")
        return 0

    if command == "mcp":
        manager = MCPManager(config.workspace, config_path=config.resolved_mcp_config_path)
        try:
            statuses = manager.load_and_mount(ToolRegistry())
            ui.print_mcp_statuses(statuses, str(manager.config_path))
            return 0
        finally:
            manager.close_all()

    if command == "doctor":
        return _run_doctor(config, ui)

    if command == "ui":
        from codingagent.web import run_web_server

        return run_web_server(
            config=config,
            host=args.host,
            port=args.port,
            open_browser=not args.no_browser,
        )

    err = config.validate()
    if err:
        ui.print_error(err)
        return 1

    with _make_agent(config, ui, session_id=args.resume) as agent:
        try:
            if command == "chat":
                return _run_repl(agent, ui)

            if command == "demo":
                ui.print_banner(config, agent.session_id, mcp_statuses=agent.mcp_manager.statuses)
                result = agent.run("请帮我快速分析当前项目的目录结构与核心代码模块。")
                ui.print_answer(result)
                return 0

            if command == "run":
                prompt = " ".join(args.prompt)
                result = agent.run(prompt)
                ui.print_answer(result)
                return 0

            if command == "review":
                result = run_code_review(agent, staged=args.staged, target=args.target)
                ui.print_answer(result)
                return 0

            if command == "commit":
                result = run_commit_generator(agent)
                ui.print_answer(result)
                return 0

            if command == "explain":
                result = run_architecture_explain(agent)
                ui.print_answer(result)
                return 0

        except LLMProviderError as exc:
            ui.print_error(str(exc))
            return 1

    return 0
